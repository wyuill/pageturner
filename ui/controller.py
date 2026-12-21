"""Glue between the background engine / OCR and the Qt widgets.

Owns the Engine, OcrService and Results; keeps one dict per saved page; drains the engine's event queue on
a timer (so all widget updates happen on the GUI thread) and works out the single "next step" for the
big primary button and the banner.
"""
import csv, os, queue, re, threading, time
from collections import Counter
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

import deep_read
import export_pdf
import file_list
import ocr
import phone_banner
import results
import wordlist
from engine import Engine, advice_for, page_level
from pages import load_meta, next_rotation, page_path, update_meta
from phone import PhoneError
from settings import safe_prefix, save_cfg


class Controller(QObject):
    live = Signal(QImage, dict)          # picture + overlay info (quad, cut, covered, confident)
    motion = Signal(float)
    bar = Signal(str, str)               # engine state key, text
    step = Signal(dict)                  # next step: key, level, banner, primary label, page
    pages_reset = Signal()               # piece changed / pages reloaded
    page_updated = Signal(int)           # one page added or changed
    page_removed = Signal(int)
    selected = Signal(int)               # page shown in the "last page" / review viewer (0 = none)
    log = Signal(str, str)               # text, level
    phone = Signal(dict)                 # connected, camera, battery, temp, free_gb
    book_changed = Signal(str)
    ocr_queue = Signal(int, int)         # pending, word-list terms
    busy = Signal(str, int, int)         # task text, done, total (total 0 = finished)
    toast = Signal(str, object)          # message, undo callback or None
    files_loaded = Signal(list)          # file-list entries
    live_text = Signal(dict)             # text test on the live picture: lines, readable, unread, match (or error)
    deep_queue = Signal(int, str)        # deep read: areas waiting, state ("" = fine, else why it is not running)
    deep_found = Signal(str, int, list)  # prefix, page, word-list terms the deep read found that the fast reader missed

    def __init__(self, cfg, phone, demo=False):
        super().__init__()
        self.cfg, self.demo = cfg, demo
        self.ev = queue.Queue()
        self.eng = Engine(cfg, phone, self.ev)
        # the banner on the phone too (shown by Tasker over the camera app); not in the demo
        self.phone_banner = None if demo else phone_banner.PhoneBanner(
            phone, cfg, on_error=lambda t: self.ev.put({"type": "info", "text": t, "level": "check"}))
        self.hub = results.Results(cfg)
        self.svc = ocr.OcrService(cfg, self._on_ocr)
        # the slower, better reader for handwriting: only when the fast reader is idle, at idle priority
        self.deep = deep_read.DeepReader(cfg, self._on_deep, can_run=self._deep_can_run,
                                         on_state=lambda t: self.ev.put({"type": "info", "text": t, "level": "check"}))
        self.queued, self.seen_errors = set(), set()
        self.ocr_avg = 5.0               # seconds per page for the fast reader, learnt as it goes (time estimates)
        self.ocr_failed = set()          # (prefix, n) the reader gave up on: not retried by catch-up, only by hand
        self._last_catchup = time.time()
        self.pages = {}                  # n -> page dict (see _blank)
        self.sel = 0
        self.problem = 0                 # the unresolved red page the banner is sticking to
        self.recent_check = 0            # the latest amber page (shown until the next page arrives)
        self.follow_latest = True        # show each new page as it is saved (off while the user is reviewing)
        self.missed_latest = False       # a page was saved while not following
        self.bar_state, self.bar_text = "", ""
        self.live_info = {}
        self.phone_info = {"connected": None, "camera": None, "battery": None, "temp": None, "free_gb": None}
        self.files = []
        self.exporting = False
        self.live_ocr_busy = False       # a live-picture text test is with the reader
        self.live_ocr_last = 0.0
        self.live_ocr = None             # latest live text test result
        self.eng.on_saved = self._on_saved
        if demo and hasattr(phone, "hold"):
            phone.hold = lambda: not self.eng.running or self.eng.paused or bool(self.eng.retake)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._pump)
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._second)
        self._last_step = None

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        self.svc.start()
        self.hub.load_saved()
        self.eng.start()
        if self.phone_banner and self.phone_banner.enabled():
            self.phone_banner.hide()             # clear one left over from last time, until the camera picture is found
        self._timer.start(40)
        self._tick.start(1000)
        if self.cfg.get("word_list") and Path(self.cfg["word_list"]).exists():
            self.load_word_list(self.cfg["word_list"], quiet=True)
        if self.cfg.get("file_list") and Path(self.cfg["file_list"]).exists():
            self.load_file_list(self.cfg["file_list"], quiet=True)
        if self.cfg.get("last_prefix"):
            self.set_book(self.cfg["last_prefix"])
        if self.cfg.get("auto_ocr", True):
            threading.Thread(target=self.ocr_backlog, kwargs={"quiet": True}, daemon=True).start()
        self._emit_step(force=True)

    def shutdown(self):
        if self.phone_banner:
            self.phone_banner.stop()
        self.eng.stop = True
        self.svc.stop()
        self.deep.stop()
        try:
            self.eng.phone.restore_stay_awake()
        except Exception:
            pass
        self.hub.flush()

    # ------------------------------------------------------------------ book
    def set_book(self, text):
        text = (text or "").strip()
        ref = text.split("   ")[0].lstrip("\u2713 ").strip()          # file-list display strings
        ref = re.sub(r"^\d+\.\s+", "", ref) if self.files else ref
        if not ref:
            return
        if safe_prefix(ref) == self.eng.prefix:
            return
        self.eng.editing = False
        self.eng.set_prefix(ref)                 # the engine sends "prefix", which reloads the pages
        meta = self.file_meta()
        if meta:
            self._log(f"{meta['ref']}: {meta['title']} ({meta['dates'] or 'no dates'})")

    def file_meta(self):
        return next((it for it in self.files if safe_prefix(it["ref"]) == self.eng.prefix), None)

    def _blank(self, n):
        return {"n": n, "path": str(page_path(self.cfg["base_dir"], self.eng.prefix, n)), "original": None,
                "level": "ok", "codes": [], "advice": "", "notes": "", "approved": False, "rotation": "none",
                "rotation_set": False, "adjust": None, "ocr_status": None, "summary": "", "readable": None, "cropped": False,
                "quad": None, "mtime": 0, "sharpness": None}

    def _load_pages(self):
        """Build page states from the files on disk, their sidecars and (for older pages) the capture log."""
        prefix = self.eng.prefix
        self.pages, self.sel, self.problem, self.recent_check = {}, 0, 0, 0
        folder = Path(self.cfg["base_dir"]) / prefix
        if not prefix or not folder.exists():
            self.eng.restore_flags({})
            return
        logged = {}
        log_csv = Path(self.cfg["base_dir"]) / "capture_log.csv"
        if log_csv.exists():
            try:
                with open(log_csv, encoding="utf-8") as f:
                    for row in csv.DictReader(f):
                        if row.get("prefix") == prefix and row.get("number", "").isdigit():
                            logged[int(row["number"])] = (row.get("verdict", "OK"), row.get("notes", ""))
            except Exception:
                pass
        pat = re.compile(rf"^{re.escape(prefix)}_(\d+)\.jpe?g$", re.I)
        flags = {}
        for f in folder.iterdir():
            mm = pat.match(f.name)
            if not mm:
                continue
            n = int(mm.group(1))
            p = self._blank(n)
            p["path"], p["mtime"] = str(f), f.stat().st_mtime
            m = load_meta(self.cfg["base_dir"], prefix, n)
            if m:
                p["codes"] = list(m.get("codes") or [])
                p["approved"] = bool(m.get("approved"))
                p["rotation"] = m.get("rotation", "none")
                p["rotation_set"] = bool(m.get("rotation_set"))
                p["adjust"] = m.get("adjust")
                p["cropped"], p["quad"] = bool(m.get("cropped")), m.get("quad")
                p["sharpness"] = m.get("sharpness")
                if m.get("original"):
                    o = Path(m["original"])
                    p["original"] = str(o if o.is_absolute() else folder / o)
            else:
                verdict, notes = logged.get(n, ("OK", ""))
                if verdict in ("RETAKE", "ERROR", "PULL_FAILED"):
                    p["codes"], p["notes"] = ["processing"] if not notes else ["legacy"], notes
                elif verdict == "APPROVED":
                    p["approved"] = True
            if logged.get(n, ("",))[0] == "APPROVED":
                p["approved"] = True
            self._derive(p)
            if p["level"] != "ok":
                flags[n] = {"level": p["level"], "codes": p["codes"], "advice": p["advice"], "notes": p["notes"]}
            self.pages[n] = p
            self._apply_ocr(p, self.hub.get(prefix, n))
        self.eng.restore_flags(flags)
        if self.pages:
            self.sel = max(self.pages)

    def _derive(self, p):
        """Level + advice from codes (approved pages are always 'ok')."""
        if p["approved"]:
            p["level"], p["advice"] = "ok", ""
            return
        if "legacy" in p["codes"]:
            p["level"], p["advice"] = "problem", p["notes"].split(";")[0].strip().capitalize() or "Flagged for retake"
            return
        p["level"] = page_level(p["codes"])
        p["advice"] = advice_for(p["codes"], self.eng.rot())

    def _apply_ocr(self, p, pg):
        if not pg:
            return
        m, o = pg["match"], pg["ocr"]
        # results from before the % read measure was improved (no "rv") are re-read in the background; until then
        # their old figure is not used to flag pages
        p["ocr_status"], p["summary"], p["readable"] = m["status"], m["summary"], o.get("readable") if o.get("rv") else None
        dm = pg.get("deep_match")
        if dm and dm["status"] in ("HIT", "MAYBE"):           # the deep read can find what the fast reader missed
            if dm["status"] == "HIT" or p["ocr_status"] not in ("HIT",):
                p["ocr_status"] = "HIT" if "HIT" in (dm["status"], m["status"]) else "MAYBE"
            p["summary"] = ", ".join(dict.fromkeys([t for t in (m["summary"] + ", " + dm["summary"]).split(", ") if t]))
        if not p["rotation_set"]:
            p["rotation"] = o.get("rotation", "none")

    # ------------------------------------------------------------------ derived views
    def issues(self):
        """Page numbers to retake (red) and to check (amber), in page order."""
        red = sorted(n for n, p in self.pages.items() if p["level"] == "problem")
        amber = sorted(n for n, p in self.pages.items() if self.tile_level(p) == "check")
        return red, amber

    def hard_to_read(self, p):
        return p["readable"] is not None and p["readable"] < float(self.cfg.get("min_readable", 0.5))

    def tile_level(self, p):
        if p["level"] in ("problem", "check"):
            return p["level"]
        if not p["approved"] and self.hard_to_read(p):
            return "check"
        if not p["approved"] and p["ocr_status"] == "MAYBE":
            return "maybe"            # possible match: yellow, worth a look but nothing to fix
        if p["ocr_status"] == "HIT":
            return "hit"
        return "ok"

    def tile_reason(self, p):
        """The short reason shown in a coloured bar over a strip thumbnail ('' when there is none)."""
        lv, c = self.tile_level(p), p["codes"]
        if lv == "problem":
            return "Cut off" if any(x.startswith("cut_") for x in c) else "Covered" if "covered" in c else "Retake"
        if lv == "check":
            return "Blurry" if "blurry" in c else "Duplicate?" if "duplicate" in c else \
                   "No edges" if "not_found" in c else "Hard to read"
        if lv == "maybe":
            return "Maybe match"
        if lv == "hit":
            return "Match"
        return ""

    def tile_caption(self, p):
        return f"Page {p['n']}"

    def page(self, n):
        return self.pages.get(n)

    def display_rotation(self, n):
        p = self.pages.get(n)
        return p["rotation"] if p else "none"

    def ocr_page(self, n):
        return self.hub.get(self.eng.prefix, n)

    def page_ref(self, prefix, n):
        """Where any saved page (of any piece) is and how it is turned: {prefix, n, path, rotation, mtime, state}.
        state is the page dict for pages of the current piece, else None."""
        if prefix == self.eng.prefix and n in self.pages:
            p = self.pages[n]
            return {"prefix": prefix, "n": n, "path": p["path"], "rotation": p["rotation"], "mtime": p["mtime"],
                    "adjust": p.get("adjust"), "state": p}
        pg = self.hub.get(prefix, n)
        path = Path(self.cfg["base_dir"]) / prefix / pg["file"] if pg else page_path(self.cfg["base_dir"], prefix, n)
        m = load_meta(self.cfg["base_dir"], prefix, n)
        rot = m.get("rotation", "none") if m.get("rotation_set") or not pg else pg["ocr"].get("rotation", "none")
        try:
            mtime = Path(path).stat().st_mtime
        except OSError:
            mtime = 0
        return {"prefix": prefix, "n": n, "path": str(path), "rotation": rot, "mtime": mtime, "adjust": m.get("adjust"),
                "state": None}

    @property
    def ocr_waiting(self):
        """Pages waiting for the reader (not counting a live-picture text test)."""
        return max(0, self.svc.pending - (1 if self.live_ocr_busy else 0))

    # ------------------------------------------------------------------ next step
    def compute_step(self):
        e = self.eng
        running = e.running
        if self.problem and self.problem in self.pages and self.pages[self.problem]["level"] == "problem":
            p = self.pages[self.problem]
            return {"key": "problem", "level": "problem", "page": self.problem,
                    "banner": f"Page {self.problem}: {p['advice']}", "detail": p["notes"]}
        self.problem = 0
        if not e.prefix:
            return {"key": "no_book", "level": "idle", "banner": "Type or pick the piece reference to begin"}
        if e.phone_ok is False:
            return {"key": "phone", "level": "check", "banner": "The phone is not connected"}
        if e.retake:
            return {"key": "retake", "level": "info", "page": e.retake,
                    "banner": f"Retaking page {e.retake} \u2014 put it back under the camera" +
                              (" and press Space" if self.cfg.get("manual_mode") or not running else "")}
        if not running:
            if e.camera_ok is False:
                return {"key": "camera", "level": "check", "banner": "The camera app is not open on the phone"}
            first = not self.pages
            return {"key": "ready", "level": "idle",
                    "banner": "Ready \u2014 put the first page under the camera" if first else
                              f"Ready \u2014 next page is {e.counter}"}
        if e.paused:
            return {"key": "paused", "level": "idle", "banner": "Paused" + (f": {e.pause_reason}" if e.pause_reason else "")}
        if self.bar_state == "capturing":       # grey: the photo is being taken, don't touch the page
            return {"key": "manual" if self.cfg.get("manual_mode") else "auto", "level": "taking",
                    "banner": self.bar_text or "Taking the photo - hold still"}
        if self.recent_check and self.recent_check in self.pages and self.pages[self.recent_check]["level"] == "check":
            p = self.pages[self.recent_check]
            return {"key": "manual" if self.cfg.get("manual_mode") else "auto", "level": "check", "page": self.recent_check,
                    "banner": f"Page {self.recent_check}: {p['advice']}", "detail": p["notes"], "soft": True}
        if self.cfg.get("manual_mode"):
            return {"key": "manual", "level": "info", "banner": f"Press Space to take page {e.counter}"}
        live_txt = self.bar_text or "Turn the page"
        # green = go: the last page is saved and the camera is ready for the next one
        level = {"cut_live": "check", "same_live": "check", "turn": "ok"}.get(self.bar_state, "info")
        return {"key": "auto", "level": level, "banner": live_txt}

    def _emit_step(self, force=False):
        s = self.compute_step()
        sig = tuple(sorted((k, str(v)) for k, v in s.items()))
        if force or sig != self._last_step:
            self._last_step = sig
            self.step.emit(s)
        self._step_to_phone(s)

    def _step_to_phone(self, s):
        """Show the banner on the phone too. Only once the camera picture has been found on the phone screen, so
        the banner (which sits outside it, over the camera buttons) can't be mistaken for part of the picture."""
        pb = self.phone_banner
        if not pb:
            return
        if not pb.enabled():
            if pb.last is not None and not pb.last[3]:
                pb.hide()                        # turned off in Settings
            return
        if not (self.cfg.get("viewfinder_rect") or self.eng.vf) or not self.eng.phone_ok:
            return
        bg, fg = phone_banner.COLOURS.get(s["level"], phone_banner.COLOURS["idle"])
        pb.show(s["banner"], bg, fg)

    # ------------------------------------------------------------------ event pump
    def _pump(self):
        changed = False
        live_ev = None
        try:
            for _ in range(200):
                e = self.ev.get_nowait()
                t = e["type"]
                if t == "live":
                    live_ev = e                              # only the newest frame is worth drawing
                elif t == "bar":
                    self.bar_state, self.bar_text = e.get("state", ""), e["text"]
                    self.bar.emit(self.bar_state, self.bar_text)
                    changed = True
                elif t == "motion":
                    self.motion.emit(e["value"])
                elif t == "info":
                    self.log.emit(e["text"], e.get("level", "info"))
                elif t == "prefix":
                    self._load_pages()
                    if self.cfg.get("auto_ocr", True) and any(
                            not self.hub.get(self.eng.prefix, n)["ocr"].get("rv") for n in self.pages if self.hub.get(self.eng.prefix, n)):
                        threading.Thread(target=self.ocr_backlog, kwargs={"quiet": True}, daemon=True).start()
                    self.deep_backlog()
                    self.pages_reset.emit()
                    self.book_changed.emit(e["prefix"])
                    self.selected.emit(self.sel)
                    changed = True
                elif t == "page":
                    self._on_page(e)
                    changed = True
                elif t == "deep":
                    self._on_deep_done(e)
                elif t == "match":
                    self._on_match(e)
                elif t == "phone":
                    self.phone_info.update(connected=e["connected"], camera=e["camera"])
                    self.phone.emit(dict(self.phone_info))
                    changed = True
                elif t == "dev_stats":
                    pct, tc, free = e["stats"]
                    self.phone_info.update(battery=pct, temp=tc, free_gb=free)
                    self.phone.emit(dict(self.phone_info))
                elif t == "export_done":
                    self.exporting = False
                    self.busy.emit("", 0, 0)
                    if e.get("error"):
                        self._log(f"Export failed: {e['error']}", "problem")
                    else:
                        self._log(f"Export complete: {', '.join(Path(p).name for p in e['pdfs'])} and the summary.", "ok")
                        self.toast.emit("PDF exported", lambda d=e["dir"]: os.startfile(d) if hasattr(os, "startfile") else None)
                elif t == "busy":
                    self.busy.emit(e["text"], e["done"], e["total"])
                elif t == "live_snap":
                    self._live_snap(e)
                elif t == "live_ocr":
                    self.live_ocr_busy = False
                    self.live_ocr_last = time.time()
                    if e.get("res") is not None or e.get("err"):
                        self.live_ocr = e
                        self.live_text.emit(e)
                elif t == "call":
                    e["fn"]()
        except queue.Empty:
            pass
        if live_ev is not None:
            img = live_ev["img"]
            h, w = img.shape[:2]
            qimg = QImage(img.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
            info = {k: v for k, v in live_ev.items() if k not in ("type", "img")}     # everything the engine sent
            self.live_info = info
            self.live.emit(qimg, info)
        if changed:
            self._emit_step()

    def _second(self):
        self.ocr_queue.emit(self.ocr_waiting, len(self.hub.terms) if self.hub.terms else 0)
        self.deep_queue.emit(self.deep.pending(), self.deep_state())
        self._maybe_live_ocr()
        # every few minutes when the reader is idle, look for saved pages that were never read
        if time.time() - self._last_catchup > 300 and not self.svc.pending and self.cfg.get("auto_ocr", True) \
           and not self.svc.broken:
            self._last_catchup = time.time()
            threading.Thread(target=self.ocr_backlog, kwargs={"quiet": True}, daemon=True).start()
        self._emit_step()

    def _on_page(self, e):
        if e["prefix"] != self.eng.prefix:
            return
        n = e["n"]
        p = self.pages.get(n) or self._blank(n)
        if e["path"]:
            p["path"] = e["path"]
            try:
                p["mtime"] = Path(e["path"]).stat().st_mtime
            except OSError:
                pass
        if e.get("original"):
            p["original"] = e["original"]
        p.update(codes=list(e["codes"]), notes=e["notes"], approved=False, ocr_status=None, summary="", readable=None)
        m = load_meta(self.cfg["base_dir"], self.eng.prefix, n)
        p["rotation"], p["rotation_set"] = m.get("rotation", "none"), bool(m.get("rotation_set"))
        p["adjust"] = m.get("adjust")
        p["cropped"], p["quad"], p["sharpness"] = bool(m.get("cropped")), m.get("quad"), m.get("sharpness")
        self._derive(p)
        self.pages[n] = p
        self.hub.discard(self.eng.prefix, n)
        self.deep.cancel(self.eng.prefix, n)
        if p["level"] == "problem":
            self.problem = n
            self._log(f"Page {n}: {p['advice']}", "problem")
            self._chime("problem")
        elif self.problem == n:
            self.problem = 0
        if p["level"] == "check":
            self.recent_check = n
            self._log(f"Page {n}: {p['advice']}", "check")
        else:
            if p["level"] == "ok":
                self._log(f"Page {n} saved.", "ok")
            if self.recent_check and self.recent_check != n:
                self.recent_check = 0
        if self.follow_latest or not self.sel or self.sel == n:
            self.sel = n
            self.page_updated.emit(n)
            self.selected.emit(n)
        else:                           # someone is looking closely at another page: don't pull them away
            self.missed_latest = True
            self.page_updated.emit(n)

    # ------------------------------------------------------------------ OCR
    def _on_saved(self, prefix, n, path, level, codes):         # worker thread
        if self.cfg.get("auto_ocr", True) and "blurry" not in codes:
            m = load_meta(self.cfg["base_dir"], prefix, n)
            self.submit_ocr(prefix, n, path, force_rot=m.get("rotation") if m.get("rotation_set") else None, force=True)

    def submit_ocr(self, prefix, n, path, force_rot=None, force=False):
        if force:                                    # asked for by hand (or a new photo): always try again
            self.queued.discard((prefix, n))
            self.ocr_failed.discard((prefix, n))
        if (prefix, n) not in self.queued:
            self.queued.add((prefix, n))
            # the page's own brightness / contrast settings (from Review) are used for reading too
            adjust = load_meta(self.cfg["base_dir"], prefix, n).get("adjust") if prefix != "__live__" else None
            self.svc.submit(prefix, n, path, force_rot=force_rot, adjust=adjust)

    # ------------------------------------------------------------------ text test on the live picture
    def _maybe_live_ocr(self):
        """Every so often, when the reader has nothing else to do, read the live picture: it tells the user before
        the photo whether the text will read, and whether any word-list words are on the page."""
        if not self.cfg.get("live_ocr", True) or self.live_ocr_busy or self.svc.broken or self.svc.pending:
            return
        if time.time() - self.live_ocr_last < float(self.cfg.get("live_ocr_seconds", 12)):
            return
        if not self.live_info.get("quad") or self.eng.capture_lock.locked():
            return
        self.eng.live_snap = True                   # the engine saves the next frame and sends "live_snap"
        self.live_ocr_last = time.time()

    def _live_snap(self, e):
        if not e.get("path"):                       # the picture hasn't changed since the last test
            return
        self.live_ocr_busy = True
        self.svc.submit("__live__", 0, e["path"], token=("__live__", 0, e["path"]))

    def _on_ocr(self, token, res, err):                         # OCR reader thread
        if token == "__restarted__":
            self.ev.put({"type": "info", "text": err, "level": "problem" if self.svc.broken else "check"})
            if not self.svc.broken and self.cfg.get("auto_ocr", True):
                threading.Timer(5.0, self.ocr_backlog, kwargs={"quiet": True}).start()   # pick up anything missed
            return
        if token == "__note__":
            if err not in self.seen_errors:
                self.seen_errors.add(err)
                self.ev.put({"type": "info", "text": "Text reading: " + err, "level": "check"})
            return
        prefix, n, path = token
        if prefix == "__live__":
            m = None
            if res is not None:
                m = wordlist.match_page(res["lines"], self.hub.terms) if self.hub.terms else None
            self.ev.put({"type": "live_ocr", "res": res, "match": m, "err": err})
            return
        self.queued.discard((prefix, n))
        if err:
            if err == ocr.GAVE_UP:
                self.ocr_failed.add((prefix, n))
                self.ev.put({"type": "info", "text": f"Page {n}: {err}", "level": "check"})
            elif err not in self.seen_errors:
                self.seen_errors.add(err)
                self.ev.put({"type": "info", "text": f"Text reading failed on page {n}: {err}", "level": "check"})
            return
        self.ocr_avg = 0.7 * self.ocr_avg + 0.3 * float(res.get("seconds") or self.ocr_avg)
        try:
            self.hub.add(prefix, n, path, res)
            self.ev.put({"type": "match", "prefix": prefix, "n": n, "fresh": True})
        except Exception as ex:
            self.ev.put({"type": "info", "text": f"Text for page {n} could not be stored: {ex}", "level": "check"})

    def _on_match(self, e):
        if e["prefix"] != self.eng.prefix or e["n"] not in self.pages:
            return
        n = e["n"]
        p = self.pages[n]
        pg = self.hub.get(e["prefix"], n)
        self._apply_ocr(p, pg)
        if e.get("fresh") and pg:
            self.deep_submit(n, pg)
            st = pg["match"]["status"]
            if st in ("HIT", "MAYBE"):
                self._log(f"Page {n} {'found' if st == 'HIT' else 'maybe'}: {pg['match']['summary']}", "hit" if st == "HIT" else "maybe")
                if st == "HIT":
                    self._chime("hit")
            elif self.hard_to_read(p):
                self._log(f"Page {n}: only {int(p['readable'] * 100)}% of the text could be read - check it", "check")
        self.page_updated.emit(n)
        if self.sel == n:
            self.selected.emit(n)

    # ------------------------------------------------------------------ deep read (see deep_read.py)
    def _deep_can_run(self):
        """The deep read only works while the fast reader has nothing to do, so new pages are read first."""
        return self.svc.pending == 0 and not self.exporting

    def deep_state(self):
        if not self.cfg.get("deep_read", True):
            return "off"
        if deep_read.engine_paths(self.cfg) is None:
            return "not installed"
        return self.deep.broken and "stopped" or ""

    def deep_submit(self, n, pg=None, first=False, extra=False):
        """Queue the hard parts of a page of the current piece for the deep read."""
        p = self.pages.get(n)
        pg = pg or self.hub.get(self.eng.prefix, n)
        if not p or not pg or not pg["ocr"].get("rv") or self.deep_state():
            return
        self.deep.submit(self.eng.prefix, n, p["path"], pg["ocr"], adjust=p.get("adjust"), first=first,
                         must=self.maybe_boxes(pg), extra=extra)

    @staticmethod
    def maybe_boxes(pg):
        """The lines with a possible (undecided) match: the deep read always reads these, to confirm or not."""
        return [results.hit_line(pg, h)["box"] for h in pg["match"]["hits"] if h["strength"] == "MAYBE"]

    def maybes_unread(self, pg):
        """A page deep read before its possible matches were known (a new word list, or read by an older version)."""
        rot = pg["ocr"].get("rotation", "none")
        return any(not deep_read.covers(pg["deep"], b, rot) for b in self.maybe_boxes(pg))

    def set_verdict(self, n, term, verdict):
        """Your decision on a possible match on page n: "yes" (it is a match), "no" (remove it) or None (undo)."""
        prefix = self.eng.prefix
        p = self.pages.get(n)
        if not p:
            return
        vs = dict(load_meta(self.cfg["base_dir"], prefix, n).get("verdicts") or {})
        if verdict:
            vs[term] = verdict
        else:
            vs.pop(term, None)
        try:
            update_meta(self.cfg["base_dir"], prefix, n, verdicts=vs)
        except Exception as ex:
            self._log(f"Page {n}: could not save your decision ({ex})", "check")
            return
        pg = self.hub.set_verdicts(prefix, n, vs)
        self._apply_ocr(p, pg)
        self._log({"yes": f"Page {n}: {term} accepted as a match.", "no": f"Page {n}: {term} removed (not a match).",
                   None: f"Page {n}: {term} is a possible match again."}[verdict], "hit" if verdict == "yes" else "info")
        self.page_updated.emit(n)
        if self.sel == n:
            self.selected.emit(n)

    def backlog(self):
        """How far reading has got on this piece, for the progress bars."""
        prefix = self.eng.prefix
        pgs = [self.hub.get(prefix, n) for n in self.pages]
        read = sum(1 for pg in pgs if pg and pg["ocr"].get("rv"))
        fast_wait = self.ocr_waiting
        fast_eta = fast_wait * self.ocr_avg
        areas = self.deep.pending()
        return {"pages": len(self.pages), "read": read, "fast_wait": fast_wait, "fast_eta": fast_eta,
                "deep_state": self.deep_state(), "deep_done": sum(1 for pg in pgs if pg and "deep" in pg),
                "deep_areas": areas,
                # the deep read only works once the fast reader is idle
                "deep_eta": (fast_eta + areas * self.deep.chunk_avg) if areas else 0.0}

    def page_queue(self, n):
        """Where page n of this piece is in the reading queues, for the line under its photo."""
        prefix = self.eng.prefix
        fast = self.svc.position(prefix, n)
        out = {"fast": fast, "fast_eta": None if fast is None else (fast + 1) * self.ocr_avg, "deep": None}
        if not self.deep_state():
            d = self.deep.position(prefix, n)
            if d:
                busy = self.ocr_waiting * self.ocr_avg
                d["eta"] = busy + (d["ahead"] + d["left"]) * self.deep.chunk_avg
                out["deep"] = d
        return out

    def deep_fast_track(self, n):
        if self.deep.prioritise(self.eng.prefix, n):
            self._log(f"Page {n} will be deep read next.")
            self.deep_queue.emit(self.deep.pending(), self.deep_state())

    def deep_backlog(self):
        """Pages of this piece that have been read but not deep read yet (e.g. after a restart)."""
        for pfx in {k[0] for k in list(self.deep.jobs)} - {self.eng.prefix}:
            self.deep.cancel_piece(pfx)              # only the piece being worked on
        for n in sorted(self.pages):
            pg = self.hub.get(self.eng.prefix, n)
            if not pg or self.deep.waiting(self.eng.prefix, n) is not None:
                continue
            if "deep" not in pg:
                self.deep_submit(n, pg)
            elif self.maybes_unread(pg):         # possible matches outside what was deep read: read just those lines
                self.deep_submit(n, pg, extra=True)

    def _on_deep(self, prefix, n, res):                         # deep-read thread
        try:
            if self.hub.add_deep(prefix, n, res):
                self.ev.put({"type": "deep", "prefix": prefix, "n": n})
        except Exception as ex:
            self.ev.put({"type": "info", "text": f"Deep read of page {n} could not be stored: {ex}", "level": "check"})

    def _on_deep_done(self, e):
        prefix, n = e["prefix"], e["n"]
        pg = self.hub.get(prefix, n)
        if not pg or prefix != self.eng.prefix or n not in self.pages:
            return
        self._apply_ocr(self.pages[n], pg)
        found = results.new_deep_terms(pg, "HIT")
        maybe = [t for t in results.new_deep_terms(pg, "MAYBE") if t not in found]
        if found:
            self._log(f"Page {n}: the deep read found {', '.join(found)} (missed by the fast reader) - check the photo", "hit")
            self._chime("hit")
            self.deep_found.emit(prefix, n, found)
        elif maybe:
            self._log(f"Page {n}: the deep read maybe found {', '.join(maybe)} - have a look", "maybe")
        fast_maybe = {h["term"] for h in pg["match"]["hits"] if h["strength"] == "MAYBE"}
        sure = sorted(fast_maybe & {h["term"] for h in (pg.get("deep_match") or {}).get("hits", []) if h["strength"] == "HIT"})
        if sure:
            self._log(f"Page {n}: the deep read backs up the possible match {', '.join(sure)} - accept it in Review", "hit")
        self.page_updated.emit(n)
        if self.sel == n:
            self.selected.emit(n)

    def ocr_backlog(self, quiet=False):
        base, count = Path(self.cfg["base_dir"]), 0
        prefix = self.eng.prefix
        for n, p in list(self.pages.items()):          # this piece: pages read with the old % read measure
            pg = self.hub.get(prefix, n)
            if pg and not pg["ocr"].get("rv") and (prefix, n) not in self.queued and (prefix, n) not in self.ocr_failed:
                self.submit_ocr(prefix, n, p["path"], force_rot=p["rotation"] if p["rotation_set"] else None)
                count += 1
        for d in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("_")) if base.exists() else []:
            for f in sorted(d.glob("*.jpg")):
                mm = re.match(rf"^{re.escape(d.name)}_(\d+)\.jpe?g$", f.name, re.I)
                key = (d.name, int(mm.group(1))) if mm else None
                if mm and self.hub.get(*key) is None and key not in self.queued and key not in self.ocr_failed:
                    self.submit_ocr(d.name, int(mm.group(1)), f)
                    count += 1
        if count or not quiet:
            self.ev.put({"type": "info", "text": f"Reading text on {count} page(s)." if count else "All pages have been read.", "level": "info"})

    def set_auto_ocr(self, on):
        self.cfg["auto_ocr"] = bool(on)
        save_cfg(self.cfg)
        self._log("Text will be read automatically." if on else "Automatic text reading is off.")
        if on:
            threading.Thread(target=self.ocr_backlog, daemon=True).start()

    def text_level(self):
        """How the text is read: off, light (the fast reader) or deep (the fast reader, then the deep read)."""
        if not self.cfg.get("auto_ocr", True):
            return "off"
        return "deep" if self.cfg.get("deep_read", True) else "light"

    def set_text_level(self, level):
        was = self.text_level()
        if level == was:
            return
        self.cfg["auto_ocr"] = level != "off"
        self.cfg["deep_read"] = level == "deep"
        save_cfg(self.cfg)
        self._log({"off": "Text reading is off: pages are not read.",
                   "light": "Light text reading: each page is read by the fast reader.",
                   "deep": "Deep text reading: the fast reader, then the deep read for the hard parts."}[level])
        if level == "off" or (level == "light" and was == "deep"):
            self.deep.cancel_piece(self.eng.prefix)          # nothing more for the deep read to do
        if level != "off" and was == "off":
            threading.Thread(target=self.ocr_backlog, daemon=True).start()
        if level == "deep":
            self.deep_backlog()
        self.deep_queue.emit(self.deep.pending(), self.deep_state())

    def reread(self, n=None):
        n = n or self.sel
        p = self.pages.get(n)
        if not p:
            return
        self.hub.discard(self.eng.prefix, n)
        self.deep.cancel(self.eng.prefix, n)
        p.update(ocr_status=None, summary="", readable=None)
        self.submit_ocr(self.eng.prefix, n, p["path"], force_rot=p["rotation"] if p["rotation_set"] else None, force=True)
        self.page_updated.emit(n)
        self._log(f"Reading the text on page {n} again...")

    # ------------------------------------------------------------------ word / file lists
    def load_word_list(self, path, quiet=False):
        try:
            terms, problems = wordlist.load_word_list(path)
        except Exception as e:
            self._log(f"Word list could not be read ({Path(path).name}): {e}", "problem")
            return False
        for pr in problems:
            self._log(f"Word list: {pr}", "check")
        if not terms:
            self._log("Word list not loaded. The previous list, if any, is still in use.", "check")
            return False
        self.cfg["word_list"] = str(path)
        save_cfg(self.cfg)
        c = Counter(t["strength"] for t in terms)
        self._log(f"Word list loaded: {len(terms)} terms ({c['HIT']} strong, {c['MAYBE']} weaker, {c['INFO']} page labels).", "ok")

        def go():
            self.hub.rematch(terms, notify=lambda pg: self.ev.put({"type": "match", "prefix": pg["prefix"], "n": pg["n"], "fresh": False}))
            self.ev.put({"type": "call", "fn": self.deep_backlog})     # new possible matches: deep read their lines
        threading.Thread(target=go, daemon=True).start()
        return True

    def load_file_list(self, path, quiet=False):
        try:
            self.files = file_list.load_file_list(path)
        except Exception as e:
            self._log(f"File list could not be read: {e}", "problem")
            return False
        self.cfg["file_list"] = str(path)
        save_cfg(self.cfg)
        self.files_loaded.emit(self.files)
        if not quiet:
            self._log(f"File list loaded: {len(self.files)} records from {Path(path).name}.", "ok")
        return True

    def file_entries(self):
        """Display strings for the Piece box: '✓ 3. ABC 12/34   Title'."""
        out = []
        for it in self.files:
            done = "\u2713 " if (Path(self.cfg["base_dir"]) / safe_prefix(it["ref"])).exists() else ""
            rank = f"{int(it['rank'])}. " if it["rank"] != 9999 else ""
            out.append((f"{done}{rank}{it['ref']}   {it['title'][:50]}", it["ref"]))
        return out

    # ------------------------------------------------------------------ capture actions
    def primary(self):
        """What the big button does, given the current step."""
        k = self.compute_step()["key"]
        if k == "problem":
            self.retake(self.problem)
        elif k == "retake":
            if self.cfg.get("manual_mode") or not self.eng.running:
                self.take_photo()
            else:
                self.eng.cancel_retake()
        elif k == "phone":
            threading.Thread(target=self.eng.preflight, daemon=True).start()
        elif k == "camera":
            self.launch_camera()
        elif k == "ready":
            self.start_capture()
        elif k == "paused":
            self.resume()
        elif k == "manual":
            self.take_photo()
        elif k == "auto":
            self.pause()
        self._emit_step(force=True)

    def start_capture(self):
        if not self.eng.prefix:
            self._log("Type the piece reference first.", "check")
            return
        self.eng.paused, self.eng.pause_reason, self.eng.armed = False, "", False
        self.eng.running = True
        self._log("Capturing. Turn a page and hold still - the photo is taken automatically." if not self.cfg.get("manual_mode")
                  else "Capturing. Press Space (or Take photo) for each page.")
        self._emit_step(force=True)

    def stop_capture(self):
        self.eng.running, self.eng.paused, self.eng.pause_reason = False, False, ""
        self._log("Capture stopped.")
        self._emit_step(force=True)

    def pause(self):
        if self.eng.running:
            self.eng.paused = True
            self._emit_step(force=True)

    def resume(self):
        if self.eng.running:
            self.eng.resume()
        else:
            self.start_capture()
        self._emit_step(force=True)

    def toggle_pause(self):
        if not self.eng.running:
            return
        self.resume() if self.eng.paused else self.pause()

    def take_photo(self):
        if not self.eng.prefix:
            self._log("Type the piece reference first.", "check")
            return
        if not self.eng.running:
            self.eng.running = True
            self.eng.paused = not self.cfg.get("manual_mode")     # auto mode: take one photo, then wait for Resume
        if self.eng.paused:
            threading.Thread(target=self._one_shot, daemon=True).start()
        else:
            self.eng.capture_now = True
        self._emit_step(force=True)

    def _one_shot(self):
        self.eng.capture_now = False
        self.eng.capture()

    def retake(self, n=None):
        n = n or self.problem or self.sel
        r = self.eng.request_retake(n)
        if r:
            self.problem = 0
            self.recent_check = 0
            if not self.eng.running and not self.cfg.get("manual_mode"):
                self.start_capture()
        self._emit_step(force=True)

    def keep(self, n=None):
        n = n or self.problem or self.sel
        p = self.pages.get(n)
        if not p:
            return
        if self.eng.approve_page(n):
            p["approved"] = True
            self._derive(p)
            if self.problem == n:
                self.problem = 0
            if self.recent_check == n:
                self.recent_check = 0
            self.page_updated.emit(n)
            if self.sel == n:
                self.selected.emit(n)
        self._emit_step(force=True)

    def discard(self, n=None):
        n = n or self.sel
        if n not in self.pages:
            return
        moved = self.eng.discard_page(n)
        if not moved:
            return
        self.hub.discard(self.eng.prefix, n)
        self.deep.cancel(self.eng.prefix, n)
        old = self.pages.pop(n)
        if self.problem == n:
            self.problem = 0
        self.page_removed.emit(n)
        self.sel = max(self.pages) if self.pages else 0
        self.selected.emit(self.sel)
        self._emit_step(force=True)

        def undo():
            if self.eng.undo_discard(n, moved):
                self.pages[n] = old
                self.submit_ocr(self.eng.prefix, n, old["path"], force=True)
                self.page_updated.emit(n)
                self.select(n)
        self.toast.emit(f"Page {n} discarded", undo)

    def rotate(self, n=None):
        n = n or self.sel
        p = self.pages.get(n)
        if not p:
            return
        p["rotation"], p["rotation_set"] = next_rotation(p["rotation"]), True
        update_meta(self.cfg["base_dir"], self.eng.prefix, n, rotation=p["rotation"], rotation_set=True)
        self.page_updated.emit(n)
        self.selected.emit(n)
        self.hub.discard(self.eng.prefix, n)
        self.deep.cancel(self.eng.prefix, n)
        self.submit_ocr(self.eng.prefix, n, p["path"], force_rot=p["rotation"], force=True)

    def set_adjust(self, n, adjust, reread=True):
        """Save a page's brightness / contrast / clean-background settings (None = back to normal). The photo file is
        not changed; the settings are used when it is shown, read and exported. reread: read the text again with them."""
        import adjust as adj
        p = self.pages.get(n)
        if not p:
            return
        a = None if adj.is_default(adjust) else adj.normalise(adjust)
        if a == (adj.normalise(p["adjust"]) if p.get("adjust") else None):
            return
        p["adjust"] = a
        update_meta(self.cfg["base_dir"], self.eng.prefix, n, adjust=a)
        self.page_updated.emit(n)
        if reread:
            self.reread(n)

    def recrop(self, n, quad=None, crop=True):
        """quad: corner points in original-photo pixels (None = detect again). crop=False: use the whole photo."""
        if self.eng.recrop(n, quad=quad, crop=crop):
            self._log(f"Page {n}: " + ("using your outline" if quad is not None else "using the whole photo" if not crop else "finding the edges again") + "...")

    def select(self, n):
        if n in self.pages:
            self.sel = n
            self.selected.emit(n)

    def step_page(self, delta):
        if not self.pages:
            return
        ns = sorted(self.pages)
        i = ns.index(self.sel) if self.sel in ns else len(ns) - 1
        self.select(ns[max(0, min(len(ns) - 1, i + delta))])

    def next_issue(self, kind=None):
        red, amber = self.issues()
        pool = red if kind == "problem" else amber if kind == "check" else sorted(red + amber)
        if not pool:
            self._log("No pages need attention.", "ok")
            return
        nxt = next((n for n in pool if n > self.sel), pool[0])
        self.select(nxt)

    # ------------------------------------------------------------------ tools
    def test_shutter(self):
        if self.eng.running and not self.eng.paused:
            self._log("Pause capture first, then test the shutter.", "check")
            return

        def go():
            try:
                name = self.eng.phone.shoot_and_wait(self.eng.known)
                self.eng.info(f"The shutter works: {name} appeared on the phone (not added to the piece).", "ok")
            except PhoneError as e:
                self.eng.info(f"Shutter test failed: {e}", "problem")
        threading.Thread(target=go, daemon=True).start()

    def launch_camera(self):
        def go():
            try:
                self.eng.phone.launch_camera()
                self.eng.info("Opened the camera app on the phone.", "ok")
                time.sleep(2)
                self.eng.preflight()
            except PhoneError as e:
                self.eng.info(f"Could not open the camera: {e}", "problem")
        threading.Thread(target=go, daemon=True).start()

    def sync_backup(self):
        if not self.cfg.get("backup_dir"):
            self._log("Choose a backup folder in Settings first.", "check")
            return

        def go():
            r = self.eng.sync_backup()
            if r:
                c, f = r
                self.eng.info(f"Backup: {c} file(s) copied" + (f", {f} failed" if f else ", everything is backed up."),
                              "check" if f else "ok")
        threading.Thread(target=go, daemon=True).start()

    def find_viewfinder(self):
        """Detect the 4:3 camera picture in the phone screen. Returns (rect or None, screenshot or None)."""
        import page_detect
        try:
            scr = self.eng.phone.screen()
        except Exception as e:
            self._log(f"Could not read the phone screen: {e}", "problem")
            return None, None
        return page_detect.find_viewfinder(scr), scr

    def set_option(self, key, value):
        self.cfg[key] = value
        save_cfg(self.cfg)
        if key == "manual_mode":
            self._log("Manual: press Space for each photo." if value else "Automatic: the photo is taken when the page is still.")
        if key in ("viewfinder_rect", "motion_crop"):
            self.eng.vf = None
        self._emit_step(force=True)

    def export(self):
        if self.exporting:
            return
        prefix = self.eng.prefix
        items = [p for n, p in sorted(self.pages.items()) if Path(p["path"]).exists()]
        if not prefix or not items:
            self._log("Nothing to export yet.", "check")
            return
        self.exporting = True
        pages = [{"n": p["n"], "path": p["path"], "rotation": p["rotation"], "adjust": p.get("adjust"), "level": p["level"],
                  "advice": p["advice"]} for p in items]
        ocr_pages = self.hub.for_prefix(prefix)
        meta = self.file_meta()
        self.busy.emit("Exporting PDF", 0, len(pages))

        def go():
            try:
                pdfs, summary = export_pdf.export_book(self.cfg, prefix, pages, ocr_pages, meta,
                                                       progress=lambda d, t: self.ev.put({"type": "busy", "text": "Exporting PDF", "done": d, "total": t}))
                self.ev.put({"type": "export_done", "pdfs": [str(p) for p in pdfs], "dir": str(summary.parent)})
            except Exception as e:
                self.ev.put({"type": "export_done", "error": str(e)})
        threading.Thread(target=go, daemon=True).start()

    def open_folder(self):
        d = Path(self.cfg["base_dir"]) / self.eng.prefix if self.eng.prefix else Path(self.cfg["base_dir"])
        d.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(str(d))

    # ------------------------------------------------------------------ misc
    def _log(self, text, level="info"):
        self.eng.info(text, level)

    def _chime(self, kind):
        if not self.cfg.get("audio_cues", False):
            return

        def beep():
            try:
                import winsound
                tones = {"saved": [(880, 90)], "hit": [(1046, 90), (1318, 120)], "problem": [(330, 180), (260, 240)]}[kind]
                for f, d in tones:
                    winsound.Beep(f, d)
            except Exception:
                pass
        threading.Thread(target=beep, daemon=True).start()
