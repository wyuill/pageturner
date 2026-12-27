"""Glue between the background engine / OCR and the Qt widgets.

Owns the Engine, OcrService and Results; keeps one dict per saved page; drains the engine's event queue on
a timer (so all widget updates happen on the GUI thread) and works out the single "next step" for the
big primary button and the banner.
"""
import csv, logging, os, queue, re, threading, time
from collections import Counter
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

import citation
import covers
import deep_install
import deep_read
import export_pdf
import file_list
import geometry
import language_models
import name_index
import ocr
import phone_banner
import rename_page
import results
import search
import sheets
import textfix
import wordlist
from engine import FAILED_CODES, keeps_whole, Engine, advice_for, page_level, piece_rules
from notes import page_uid
from pages import file_no, half, load_meta, next_rotation, page_no, page_path, ranges, update_meta
from phone import PhoneError
from settings import piece_name, safe_prefix, save_cfg
from ui.two_pages import WARNING, TwoPages
from ui.up_to_date import UpToDate


SETTLE = 20          # seconds after starting before the slow background work begins: the deep read's model takes 2 GB to load


class Controller(TwoPages, UpToDate, QObject):
    live = Signal(QImage, dict)          # picture + overlay info (quad, cut, covered, confident)
    motion = Signal(float)
    bar = Signal(str, str)               # engine state key, text
    step = Signal(dict)                  # next step: key, level, banner, primary label, page
    pages_reset = Signal()               # piece changed / pages reloaded
    # (page numbers are sent as objects: whole numbers, or halves such as 3_1, see pages.Half)
    page_updated = Signal(object)        # one page added or changed
    page_removed = Signal(object)
    pages_changed = Signal()             # many pages changed at once (their saved text was loaded, or matched again)
    text_changed = Signal(str, object)   # the text of a page of any piece was read or read again (prefix, page)
    selected = Signal(object)            # page shown in the "last page" / review viewer (0 = none)
    log = Signal(str, str)               # text, level
    phone = Signal(dict)                 # connected, camera, battery, temp, free_gb
    book_changed = Signal(str)
    ocr_queue = Signal(int, int)         # pending, word-list terms
    busy = Signal(str, int, int)         # task text, done, total (total 0 = finished)
    toast = Signal(str, object)          # message, undo callback or None
    files_loaded = Signal(list)          # file-list entries
    live_text = Signal(dict)             # text test on the live picture: lines, readable, unread, match (or error)
    deep_queue = Signal(int, str)        # deep read: areas waiting, state ("" = fine, else why it is not running)
    deep_found = Signal(str, object, list)  # prefix, page, word-list terms the deep read found that the fast reader missed
    notes_changed = Signal(object)       # a page's notes, tags or pins, or the items (0 = several pages)
    highlight_changed = Signal(str)      # "all" / "matches" / "none"
    words_changed = Signal()             # the piece's own highlighted words
    numbers_changing = Signal()          # a page is about to get another number: save what has been typed for a page
    redetect_done = Signal(int)          # pages redone by "re-detect all"
    names_changed = Signal()             # the people, places, organisations and dates found, or how far finding them has got
    models_changed = Signal(str)         # language models were installed ("" = fine, else what went wrong)
    work = Signal(list)                  # every second: what is going on in the background (see work_list)

    def __init__(self, cfg, phone, demo=False):
        super().__init__()
        self.cfg, self.demo = cfg, demo
        self.ev = queue.Queue()
        self.eng = Engine(cfg, phone, self.ev)
        # the banner on the phone too (shown by Tasker over the camera app); not in the demo
        self.phone_banner = None if demo else phone_banner.PhoneBanner(
            phone, cfg, on_error=lambda t: self.ev.put({"type": "info", "text": t, "level": "check"}))
        self.notes = self.eng.notes
        self.hub = results.Results(cfg, words_for=self.notes.words, fixes_for=self.notes.text_fixes)
        self.svc = ocr.OcrService(cfg, self._on_ocr)
        # the slower, better reader for handwriting: only when the fast reader is idle, at idle priority
        self.settled = 0                 # when the slow background work may start (see start)
        self.deep = deep_read.DeepReader(cfg, self._on_deep, can_run=self._deep_can_run,
                                         on_state=lambda t: self.ev.put({"type": "info", "text": t, "level": "check"}))
        self.names = name_index.NameIndex(cfg, self.hub, can_run=self._deep_can_run,
                                          on_change=lambda: self.ev.put({"type": "call", "fn": self.names_changed.emit}),
                                          on_error=lambda t: self.ev.put({"type": "info", "text": t, "level": "check"}))
        self.installing = False
        self.queued, self.seen_errors = set(), set()
        self.photo_read = {}             # (prefix, n) -> when the photo sent to the reader was taken
        self.said_outdated = set()       # pieces for which "done by an older version" has been said
        self.to_split = set()            # pages to split as soon as no photo is being worked on (see two_pages.py)
        self.crop_wanted = {}            # n -> True / False: pages whose crop is being turned on or off
        try:                             # seconds per page for the fast reader, learnt as it goes and kept (time estimates)
            self.ocr_avg = min(120.0, max(0.5, float(cfg.get("ocr_seconds") or 5.0)))
        except (TypeError, ValueError):
            self.ocr_avg = 5.0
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
        self.redetecting = False
        self.stop_redetect = False       # leave the rest of the pages as they are
        self._redetect_thread = None
        self.redoing = None              # while it runs: {"text", "done", "total", "since", "can_stop"} for the sign at the top
        self.numbers_lock = threading.RLock()     # held while a page's number must not change
        self.deep_tried = set()           # other pieces' pages already handed to the deep read
        self._deep_found_at, self._deep_there = 0.0, False      # whether the deep reader is installed, looked up now and then
        self._backlog_wanted = False      # look for unread pages once the saved text has been loaded
        self._stopping = False
        self.translating = None           # (page, sentences done, sentences) while the Translation tab is at work
        for s in (self.page_updated, self.page_removed, self.pages_reset, self.pages_changed, self.text_changed):
            s.connect(self._names_soon)
        self._names_timer = QTimer(self, singleShot=True, interval=3000, timeout=self._look_for_names)
        self._tags_timer = QTimer(self, singleShot=True, interval=800, timeout=lambda: self.names.set_tags(self.page_tags()))
        self.notes_changed.connect(lambda _n: self._tags_timer.start())
        self._item_starts = {}            # other pieces: (item starts, pages) -> which page each item starts on
        self._notes_csv = QTimer(self, singleShot=True, interval=1500, timeout=self.write_notes_csv)

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        """In the order things are wanted: the open piece's pages, its text, the file list, the other pieces' text, and only
        then the background work (reading, names, the deep read). Nothing slow is done here: the window is waiting."""
        for piece in rename_page.finish(self.cfg["base_dir"]):
            self._log(f"{piece}: a page has been given its new number, which was cut short last time.", "ok")
        self.eng.start()
        if self.phone_banner and self.phone_banner.enabled():
            self.phone_banner.hide()             # clear one left over from last time, until the camera picture is found
        self.settled = time.time() + SETTLE
        self._timer.start(40)
        self._tick.start(1000)
        self.hub.loading = True
        self._backlog_wanted = self.cfg.get("auto_ocr", True)
        if self.cfg.get("word_list") and Path(self.cfg["word_list"]).exists():
            self.load_word_list(self.cfg["word_list"], quiet=True)
        if self.cfg.get("last_prefix"):
            self.set_book(self.cfg["last_prefix"])
        threading.Thread(target=self._load_saved, daemon=True, name="load").start()
        self._emit_step(force=True)

    def _load_saved(self):                                       # its own thread
        started = False

        def piece_ready(prefix):
            nonlocal started
            self.ev.put({"type": "call", "fn": lambda: self._piece_loaded(prefix)})
            if not started:                                      # the open piece is there: now the reader and the file list
                started = True
                self._start_helpers()
        try:
            self.hub.load_saved(first=lambda: self.eng.prefix, on_piece=piece_ready)
        except Exception as ex:
            self.ev.put({"type": "info", "text": f"The saved text could not all be loaded: {ex}", "level": "check"})
        if not started:
            self._start_helpers()
        self.ev.put({"type": "call", "fn": self._all_loaded})

    def _start_helpers(self):                                    # loading thread
        if self._stopping:
            return
        self.svc.start()
        path = self.cfg.get("file_list")
        if path and Path(path).exists():
            try:
                files = file_list.load_file_list(path)
            except Exception as e:
                self.ev.put({"type": "info", "text": f"File list could not be read: {e}", "level": "problem"})
                return

            def show():
                self.files = files
                self.files_loaded.emit(files)
            self.ev.put({"type": "call", "fn": show})

    def _piece_loaded(self, prefix):
        """The saved text of a piece has been read from disk."""
        if prefix == self.eng.prefix:
            for n, p in self.pages.items():
                self._apply_ocr(p, self.hub.get(prefix, n))
            for n in self.pages:
                self._suggest_cover(n)
            self.deep_backlog()
            self._piece_ready()
            self.pages_changed.emit()
            bad = self.hub.unreadable.get(prefix)
            if bad:
                self._log(f"The saved text of page(s) {ranges(bad)} could not be opened, so " + (
                    "it is read again. What the deep read found is kept." if self.cfg.get("auto_ocr", True) else "it has to be read again."), "check")
        self.work.emit(self.work_list())

    def _piece_ready(self):
        """The open piece's pages and their text are both there."""
        self.to_split = {n for n in self.suggested() if self.pages[n]["auto_split"]} if self.cfg.get("two_pages") == "auto" else set()
        self.look_for_two()
        self.say_if_outdated()

    def _all_loaded(self):
        if self._stopping:
            return
        self.names.start()
        self._look_for_names()
        self.pages_changed.emit()                                # for lists that cover every piece
        if self._backlog_wanted:
            threading.Thread(target=self.ocr_backlog, kwargs={"quiet": True}, daemon=True).start()

    def shutdown(self):
        self._stopping = True
        if self._redetect_thread:                    # let it finish the page it is on
            self._redetect_thread.join(10)
        if self.phone_banner:
            self.phone_banner.stop()
        self.eng.stop = True
        self.eng.wait_for_page(8)                    # the page being saved now; photos after it are copied next time (see waiting.py)
        self.svc.stop()
        self.deep.stop()
        self.names.stop()
        try:
            self.eng.phone.restore_stay_awake()
        except Exception:
            pass
        if self._notes_csv.isActive():
            self._notes_csv.stop()
            self.write_notes_csv()
        self.hub.flush()

    # ------------------------------------------------------------------ names (see name_index.py)
    def _names_soon(self, *_):
        """Text or matches changed: look for names again once things have settled (not after every page of a batch)."""
        self.names.first = self.eng.prefix
        if not self._names_timer.isActive():
            self._names_timer.start()

    def _look_for_names(self):
        self.names.tags = self.page_tags()
        self.names.changed()

    def page_tags(self):
        """{(piece, n): [tags]} of every piece, which are listed with the names found."""
        out = {}
        for prefix in self.notes.pieces():
            for n, e in self._noted_pages(prefix):
                if e.get("tags"):
                    out[(prefix, n)] = list(e["tags"])
        return out

    def correct_names(self, changes):
        """Your corrections to the names found. Returns the changes that would undo them, or None if they were not saved."""
        try:
            before = self.names.store.corrections()
            self.names.correct(changes)
        except OSError as e:
            self._log(f"Your correction was not saved ({e}).", "check")
            return None
        return {k: before.get(k) for k in changes}

    def install_models(self, parts):
        """Download language models in the background."""
        if self.installing:
            return
        self.installing = True

        def go():
            error = ""
            try:
                language_models.install(self.cfg, parts, lambda text, done, total: self.ev.put(
                    {"type": "busy", "text": text, "done": done, "total": total}))
            except Exception as e:
                error = str(e)

            def finished():
                self.installing = False
                self.busy.emit("", 0, 0)
                if "sheets" in parts:
                    self.cfg["crop_sheet"] = sheets.installed(self.cfg)
                    save_cfg(self.cfg)
                    done = "New pages will be cropped to the one sheet with the writing on it."
                else:
                    done = "Language models installed."
                self._log(f"The download did not finish: {error}" if error else done, "check" if error else "ok")
                self.names.reload_tools()
                self.models_changed.emit(error)
            self.ev.put({"type": "call", "fn": finished})
        threading.Thread(target=go, daemon=True).start()

    def install_deep(self):
        """Download the deep reader in the background. If it is cut short, it carries on from there the next time."""
        if self.installing:
            self._log("Another download is still going on. Try again when it has finished.", "check")
            return
        self.installing = True
        self._log(f"Downloading the deep reader ({deep_install.SIZE_MB / 1000:.1f} GB). You can go on working. If you close PageTurner, start it again from "
                  "Settings: it carries on where it stopped.")

        def go():
            error = ""
            try:
                deep_install.install(self.cfg, lambda text, done, total: self._stop_download() or self.ev.put(
                    {"type": "busy", "text": text, "done": done, "total": total}))
            except Exception as e:
                error = str(e) or type(e).__name__

            def finished():
                self.installing, self._deep_found_at, self._deep_there = False, 0.0, False
                self.busy.emit("", 0, 0)
                self._log(f"The deep reader is not installed yet: {error}" if error else "The deep reader is installed. Pages are deep read from now on, when "
                          "the fast reader has nothing to do.", "check" if error else "ok")
                self.models_changed.emit(error)
                if not error:
                    self.deep_backlog()
            self.ev.put({"type": "call", "fn": finished})
        threading.Thread(target=go, daemon=True).start()

    def _stop_download(self):
        if self._stopping:
            raise OSError("PageTurner was closed")

    def install_graphics(self):
        """Download what the deep read needs to use the graphics chip, in the background; the option goes off again if it cannot."""
        if self.installing:
            self._log("Another download is still going on. Turn the graphics chip on again when it has finished.", "check")
            self.cfg["deep_read_graphics"] = False
            return
        self.installing = True

        def go():
            error = ""
            try:
                language_models.install_graphics(self.cfg, lambda text, done, total: self.ev.put(
                    {"type": "busy", "text": text, "done": done, "total": total}))
            except Exception as e:
                error = str(e) or type(e).__name__

            def finished():
                self.installing = False
                self.busy.emit("", 0, 0)
                if error:
                    self.cfg["deep_read_graphics"] = False
                    save_cfg(self.cfg)
                self._log(f"The deep read cannot use the graphics chip: {error}. It goes on using the processor." if error else
                          "The deep read will use the graphics chip from the next page.", "check" if error else "ok")
            self.ev.put({"type": "call", "fn": finished})
        threading.Thread(target=go, daemon=True).start()

    # ------------------------------------------------------------------ book
    def _wait_for_redetect(self):
        """True (and says so) while "re-detect all" is rewriting pages: nothing else may change them meanwhile."""
        if self.redetecting:
            self._log("Please wait: the page edges are still being found again.", "check")
        return self.redetecting

    def set_book(self, text):
        text = (text or "").strip()
        ref = text.split("   ")[0].lstrip("\u2713 ").strip()          # file-list display strings
        ref = re.sub(r"^\d+\.\s+", "", ref) if self.files else ref
        if not ref:
            return
        if piece_name(self.cfg["base_dir"], ref).lower() == self.eng.prefix.lower():
            self._remember_reference(ref)
            return
        if self._wait_for_redetect():
            self.book_changed.emit(self.eng.prefix)     # put the piece box back
            return
        self.eng.editing = False
        self.eng.set_prefix(ref)                 # the engine sends "prefix", which reloads the pages
        self._remember_reference(ref)
        meta = self.file_meta()
        if meta:
            self._log(f"{meta['ref']}: {meta['title']} ({meta['dates'] or 'no dates'})")

    def _remember_reference(self, ref):
        """Keep the reference as typed ("WO 170/692"): the folder name cannot hold it, and citations need it."""
        prefix = self.eng.prefix
        if prefix and ref != prefix and ref != self.notes.settings(prefix).get("reference"):
            self.notes.set_setting(prefix, "reference", ref)

    def file_meta(self):
        return self._listed(self.eng.prefix)

    def _listed(self, prefix):
        """A piece in the file list, however its reference is spelt there."""
        return next((it for it in self.files if safe_prefix(it["ref"]).lower() == prefix.lower()), None)

    def _blank(self, n):
        return {"n": n, "path": str(page_path(self.cfg["base_dir"], self.eng.prefix, n)), "original": None,
                "level": "ok", "codes": [], "advice": "", "notes": "", "approved": False, "rotation": "none",
                "rotation_set": False, "adjust": None, "ocr_status": None, "summary": "", "readable": None, "cropped": False,
                "quad": None, "how": None, "mtime": 0, "sharpness": None, "raw_codes": [], "uid": None, "colour": None,
                "suggest": None, "two": None, "one_page": False, "auto_split": False, "halves": False, "old_crop": False}

    def _from_record(self, p, m):
        """What a page's record says about two pages in one photo, and whether its crop was made by an older version."""
        p["one_page"], p["auto_split"], p["halves"] = bool(m.get("one_page")), bool(m.get("auto_split")), bool(m.get("pages"))
        p["old_crop"] = self.crop_outdated(m)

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
                        if row.get("prefix") == prefix and (n := page_no(row.get("number"))) is not None:
                            logged[n] = (row.get("verdict", "OK"), row.get("notes", ""))
            except Exception:
                pass
        flags = {}
        for f in folder.iterdir():
            n = file_no(prefix, f.name)
            if n is None:
                continue
            p = self._blank(n)
            p["path"], p["mtime"] = str(f), f.stat().st_mtime
            m = load_meta(self.cfg["base_dir"], prefix, n)
            if m:
                p["raw_codes"] = list(m.get("codes") or [])
                p["uid"], p["colour"] = m.get("uid"), m.get("colour")
                p["approved"] = bool(m.get("approved"))
                p["rotation"] = m.get("rotation", "none")
                p["rotation_set"] = bool(m.get("rotation_set"))
                p["adjust"] = m.get("adjust")
                p["cropped"], p["quad"], p["how"] = bool(m.get("cropped")), m.get("quad"), m.get("how")
                self._from_record(p, m)
                if "covered" in p["raw_codes"] and not m.get("geom"):   # 0.1 used this for any odd outline
                    p["raw_codes"] = ["uneven" if c == "covered" else c for c in p["raw_codes"]]
                p["sharpness"] = m.get("sharpness")
                if m.get("original"):
                    o = Path(m["original"])
                    p["original"] = str(o if o.is_absolute() else folder / o)
            else:
                verdict, notes = logged.get(n, ("OK", ""))
                if verdict in ("RETAKE", "ERROR", "PULL_FAILED"):
                    p["raw_codes"], p["notes"] = ["processing"] if not notes else ["legacy"], notes
                elif verdict == "APPROVED":
                    p["approved"] = True
            if logged.get(n, ("",))[0] == "APPROVED":
                p["approved"] = True
            self._derive(p)
            if p["level"] != "ok":
                flags[n] = {"level": p["level"], "codes": p["codes"], "advice": p["advice"], "notes": p["notes"]}
            self.pages[n] = p
            self._apply_ocr(p, self.hub.get(prefix, n))
        for s in self.eng.stuck(prefix):                 # taken, but still only on the phone: shown as red, not forgotten
            p = self.pages.setdefault(s.n, self._blank(s.n))
            p["raw_codes"] = [c for c in p["raw_codes"] if c not in FAILED_CODES] + ["file_failed" if s.source else "copy_failed"]
            p["notes"], p["approved"] = s.error or "PageTurner was closed before the photo had been copied", False
            self._derive(p)
            flags[s.n] = {"level": p["level"], "codes": p["codes"], "advice": p["advice"], "notes": p["notes"]}
            self.problem = self.problem or s.n
        self.eng.restore_flags(flags)
        for n in self.pages:
            self._suggest_cover(n)
        if self.pages:
            self.sel = self.problem or max(self.pages)

    def _derive(self, p):
        """Level + advice from codes (approved pages are always 'ok'). The piece's settings decide which of the
        page's warnings count."""
        p["codes"] = piece_rules(p["raw_codes"] + ([WARNING] if p.get("two") else []), self.eng.settings())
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
        self._note_two(p, pg)

    # ------------------------------------------------------------------ derived views
    def issues(self):
        """Page numbers to retake (red) and to check (amber), in page order."""
        red = sorted(n for n, p in self.pages.items() if p["level"] == "problem")
        amber = sorted(n for n, p in self.pages.items() if self.tile_level(p) == "check")
        return red, amber

    def hard_to_read(self, p):
        if p.get("suggest") or self.item_at(p["n"]):        # a cover with little to read is not a bad page
            return False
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
            return "Two pages?" if WARNING in c else "Blurry" if "blurry" in c else "Duplicate?" if "duplicate" in c else \
                   "No edges" if "not_found" in c else "At edge" if any(x.startswith("edge_") for x in c) else \
                   "Ragged" if "uneven" in c else "Hard to read"
        if lv == "maybe":
            return "Maybe match"
        if lv == "hit":
            return "Match"
        if any(x.startswith("edge_") for x in c):
            return "At edge"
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
            return {"key": "copy" if self.can_copy(self.problem) else "problem", "level": "problem", "page": self.problem,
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
        live_ev, again = None, []
        for _ in range(200):
            try:
                e = self.ev.get_nowait()
            except queue.Empty:
                break
            if e["type"] == "live":
                live_ev = e                                  # only the newest frame is worth drawing
            elif e["type"] == "match" and not e.get("fresh"):
                again.append(e)                              # matched again: often every page of the piece at once
            else:
                try:                                         # one that goes wrong must not hold up the ones after it
                    changed = bool(self._event(e)) or changed
                except Exception as ex:
                    logging.getLogger("pageturner").exception("handling %s", e["type"])
                    self._log(f"Something went wrong ({type(ex).__name__}: {ex}). The details are in the log: see Help, If something goes wrong.", "problem")
        self._matched_again(again)
        if live_ev is not None:
            img = live_ev["img"]
            h, w = img.shape[:2]
            qimg = QImage(img.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()
            info = {k: v for k, v in live_ev.items() if k not in ("type", "img")}     # everything the engine sent
            self.live_info = info
            self.live.emit(qimg, info)
        if changed:
            self._emit_step()

    def _event(self, e):
        """Act on one thing the background work has sent. True if the next step may have changed."""
        t = e["type"]
        if t == "bar":
            self.bar_state, self.bar_text = e.get("state", ""), e["text"]
            self.bar.emit(self.bar_state, self.bar_text)
            return True
        elif t == "motion":
            self.motion.emit(e["value"])
        elif t == "info":
            self.log.emit(e["text"], e.get("level", "info"))
        elif t == "prefix":
            self._load_pages()
            if self.cfg.get("auto_ocr", True) and not self.hub.loading and any(
                    not self.hub.get(self.eng.prefix, n)["ocr"].get("rv") for n in self.pages if self.hub.get(self.eng.prefix, n)):
                threading.Thread(target=self.ocr_backlog, kwargs={"quiet": True}, daemon=True).start()
            self.deep_backlog()
            self.to_split = set()
            if self.hub.is_loaded(self.eng.prefix):
                self._piece_ready()
            self.pages_reset.emit()
            self.book_changed.emit(e["prefix"])
            self.selected.emit(self.sel)
            return True
        elif t == "page":
            self._on_page(e)
            return True
        elif t == "deep":
            self._on_deep_done(e)
        elif t == "match":
            self._on_match(e)
        elif t == "phone":
            self.phone_info.update(connected=e["connected"], camera=e["camera"])
            self.phone.emit(dict(self.phone_info))
            return True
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
        return False

    def _second(self):
        self.ocr_queue.emit(self.ocr_waiting, len(self.hub.terms) if self.hub.terms else 0)
        self.deep_other_pieces()
        self.deep_queue.emit(self.deep.pending(), self.deep_state())
        self.work.emit(self.work_list())
        self._maybe_live_ocr()
        if self.to_split:
            self._split_waiting()
        # every few minutes when the reader is idle, look for saved pages that were never read
        if time.time() - self._last_catchup > 300 and not self.svc.pending and self.cfg.get("auto_ocr", True) \
           and not self.svc.broken:
            self._last_catchup = time.time()
            threading.Thread(target=self.ocr_backlog, kwargs={"quiet": True}, daemon=True).start()
        self._emit_step()

    def _on_page(self, e):
        if e["prefix"] != self.eng.prefix:
            if e["path"]:                             # its picture is new: its text is read again
                self.hub.discard(e["prefix"], e["n"])
                self.deep.cancel(e["prefix"], e["n"])
                self.deep_tried.discard((e["prefix"], e["n"]))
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
        p.update(raw_codes=list(e.get("raw_codes", e["codes"])), notes=e["notes"], ocr_status=None, summary="",
                 readable=None, suggest=None, two=None)
        m = load_meta(self.cfg["base_dir"], self.eng.prefix, n)
        p["rotation"], p["rotation_set"] = m.get("rotation", "none"), bool(m.get("rotation_set"))
        p["adjust"] = m.get("adjust")
        self.crop_wanted.pop(n, None)
        p["cropped"], p["quad"], p["sharpness"] = bool(m.get("cropped")), m.get("quad"), m.get("sharpness")
        p["how"] = m.get("how")
        self._from_record(p, m)
        self.to_split.discard(n)
        p["uid"], p["colour"] = m.get("uid"), m.get("colour")
        p["approved"] = bool(m.get("approved")) and not set(p["raw_codes"]) & set(FAILED_CODES)
        self._derive(p)
        self.pages[n] = p
        self.hub.discard(self.eng.prefix, n)
        self.deep.cancel(self.eng.prefix, n)
        if e.get("tidied"):                          # the page was there already: only its crop is better now
            if self.problem == n and p["level"] != "problem":
                self.problem = 0
            if self.recent_check == n and p["level"] == "ok":
                self.recent_check = 0
            self.page_updated.emit(n)
            if self.sel == n:
                self.selected.emit(n)
            return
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
            self.photo_read[(prefix, n)] = self._taken(path)
            # the page's own brightness / contrast settings (from Review) are used for reading too
            adjust = load_meta(self.cfg["base_dir"], prefix, n).get("adjust") if prefix != "__live__" else None
            tidy = self.eng.to_tidy(prefix, n) if prefix != "__live__" else None
            self.svc.submit(prefix, n, path, force_rot=force_rot, adjust=adjust, **({"tidy": tidy} if tidy else {}))

    @staticmethod
    def _taken(path):
        try:
            return Path(path).stat().st_mtime_ns
        except OSError:
            return None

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
        taken = self.photo_read.pop((prefix, n), None)
        with self.numbers_lock:
            self._store_ocr(prefix, n, path, taken, res, err)

    def _store_ocr(self, prefix, n, path, taken, res, err):
        now = self._taken(path)
        if now is None or taken not in (None, now):
            return                                       # discarded, taken again or split while it was being read
        if err:
            if err == ocr.GAVE_UP:
                self.ocr_failed.add((prefix, n))
                self.ev.put({"type": "info", "text": f"Page {n}: {err}", "level": "check"})
            elif err not in self.seen_errors:
                self.seen_errors.add(err)
                self.ev.put({"type": "info", "text": f"Text reading failed on page {n}: {err}", "level": "check"})
            return
        self.ocr_avg = 0.7 * self.ocr_avg + 0.3 * float(res.get("seconds") or self.ocr_avg)
        self.cfg["ocr_seconds"] = round(self.ocr_avg, 1)             # saved with the other settings
        better = res.pop("tidy", None)
        try:
            if better and better.get("error") and better["error"] not in self.seen_errors:
                self.seen_errors.add(better["error"])
                self.ev.put({"type": "info", "text": f"Page {n} could not be looked at for a better crop: {better['error']}", "level": "check"})
            if self.eng.tidy(prefix, n, res, better and better["sheet"]):
                return                                   # it is being cropped better, and read again after that
            self.hub.add(prefix, n, path, res)
            self.ev.put({"type": "match", "prefix": prefix, "n": n, "fresh": True})
        except Exception as ex:
            self.ev.put({"type": "info", "text": f"Text for page {n} could not be stored: {ex}", "level": "check"})

    def _matched_again(self, events):
        """Pages matched against a new word list: one update for all of them, not one each."""
        ns = [e["n"] for e in events if e["prefix"] == self.eng.prefix and e["n"] in self.pages]
        for n in ns:
            self._apply_ocr(self.pages[n], self.hub.get(self.eng.prefix, n))
            self._suggest_cover(n)
        if ns:
            self.pages_changed.emit()

    def _on_match(self, e):
        if e["prefix"] != self.eng.prefix or e["n"] not in self.pages:
            return
        n = e["n"]
        p = self.pages[n]
        pg = self.hub.get(e["prefix"], n)
        self._apply_ocr(p, pg)
        self._suggest_cover(n)
        if e.get("fresh") and pg:
            self.deep_submit(n, pg)
            self._two_noticed(n)
            if n not in self.pages or self.hub.get(e["prefix"], n) is not pg:      # split straight away
                return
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
        return self.svc.pending == 0 and not self.exporting and not self.hub.loading and time.time() >= self.settled

    def deep_state(self):
        if not self.cfg.get("deep_read", True):
            return "off"
        if not self._deep_installed():
            return "not installed"
        return self.deep.broken and "stopped" or ""

    def _deep_installed(self):
        if not self._deep_there or time.time() - self._deep_found_at > 30:       # asked many times a second
            self._deep_there, self._deep_found_at = deep_read.engine_paths(self.cfg) is not None, time.time()
        return self._deep_there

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
        if not p or self._wait_for_redetect():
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
        areas = self.deep.pending(prefix)
        return {"deep_other": self.deep.pending() - areas, "pages": len(self.pages), "read": read, "fast_wait": fast_wait, "fast_eta": fast_eta,
                "deep_state": self.deep_state(), "deep_done": sum(1 for pg in pgs if pg and "deep" in pg),
                "deep_areas": areas,
                # the deep read only works once the fast reader is idle
                "deep_eta": (fast_eta + self.deep.seconds_left(prefix)) if areas else 0.0}

    def work_list(self):
        """What is going on in the background, for the signs at the top of the window: [{"key", "on" (at work now),
        "off" (turned off, or not working), "text", "stop" (it can be stopped)}]. The times are rough."""
        from ui.widgets.common import eta_text
        out = []

        def add(key, on, text, off=False, stop=False):
            out.append({"key": key, "on": bool(on), "off": off, "text": text, "stop": stop})
        r = self.redoing
        if r:
            left = "" if not r["done"] else ", " + eta_text((r["total"] - r["done"]) * (time.time() - r["since"]) / r["done"])
            stopping = r["can_stop"] and self.stop_redetect
            add("crop", True, f"{r['text']}: {r['done']} of {r['total']} done" + (". Stopping after this one" if stopping else left),
                stop=r["can_stop"] and not stopping)
        else:
            add("crop", False, "Cropping again: nothing waiting")
        wait = self.ocr_waiting
        if self.hub.loading:
            add("read", True, f"Reading text: loading the text saved earlier ({len(self.hub.loaded)} of {self.hub.pieces} pieces)")
        elif not self.cfg.get("auto_ocr", True):
            add("read", wait, "Reading text: turned off", off=True)
        else:
            add("read", wait, f"Reading text: {wait} page{'s' if wait != 1 else ''} to go, {eta_text(wait * self.ocr_avg)}" if wait
                else "Reading text: nothing waiting")
        state, areas = self.deep_state(), self.deep.pending()
        if state:
            add("deep", False, {"off": "Deep read: turned off", "not installed": "Deep read: not installed"}.get(
                state, "Deep read: stopped. See the activity list; restart PageTurner to try again"), off=True)
        elif areas:
            now = self.deep.current
            here = self.deep.pending(self.eng.prefix)
            text = f"Deep read: {areas} hard part{'s' if areas != 1 else ''} to go, {eta_text(wait * self.ocr_avg + self.deep.seconds_left())}"
            if here and here != areas:
                text += f" ({here} in the open piece)"
            text += f". Now on {'' if now[0] == self.eng.prefix else now[0] + ', '}page {now[1]}" if now else ". Waiting for the fast reader" if wait else ""
            add("deep", True, text)
        else:
            add("deep", False, "Deep read: nothing waiting")
        ix = self.names
        left = max(0, ix.total - ix.done)
        if not ix.enabled:
            add("names", False, "Finding names: turned off", off=True)
        elif self.hub.loading:
            add("names", False, "Finding names: waiting for the saved text")
        elif left:
            add("names", self._deep_can_run(), f"Finding names: {ix.done} of {ix.total} pages done, {eta_text(left)}"
                + ("" if self._deep_can_run() else ". Starting shortly" if time.time() < self.settled or self.hub.loading else ". Waiting for the fast reader"))
        else:
            add("names", not ix.ready, "Finding names: up to date" if ix.ready else "Finding names: starting")
        t = self.translating
        add("translate", t, f"Translating page {t[0]}: {t[1]} of {t[2]} sentences" if t and t[2] else f"Translating page {t[0]}" if t else
            "Translation: nothing waiting")
        return out

    def page_queue(self, n):
        """Where page n of this piece is in the reading queues, for the line under its photo."""
        prefix = self.eng.prefix
        fast = self.svc.position(prefix, n)
        out = {"fast": fast, "fast_eta": None if fast is None else (fast + 1) * self.ocr_avg, "deep": None}
        if not self.deep_state():
            d = self.deep.position(prefix, n)
            if d:
                busy = self.ocr_waiting * self.ocr_avg
                d["eta"] = busy + d["seconds"]
                out["deep"] = d
        return out

    def deep_fast_track(self, n):
        if self.deep.prioritise(self.eng.prefix, n):
            self._log(f"Page {n} will be deep read next.")
            self.deep_queue.emit(self.deep.pending(), self.deep_state())

    def deep_backlog(self):
        """Pages of this piece that have been read but not deep read yet (e.g. after a restart). Pages of other
        pieces already queued stay queued, behind these."""
        self.deep.set_focus(self.eng.prefix)
        for n in sorted(self.pages, key=lambda n: (self.deep_outdated(self.hub.get(self.eng.prefix, n)), n)):
            pg = self.hub.get(self.eng.prefix, n)
            if not pg or self.deep.waiting(self.eng.prefix, n) is not None:
                continue
            if "deep" not in pg or self.deep_outdated(pg):
                self.deep_submit(n, pg)
            elif self.maybes_unread(pg):         # possible matches outside what was deep read: read just those lines
                self.deep_submit(n, pg, extra=True)

    @staticmethod
    def deep_outdated(pg):
        """Deep read by an older version, which often made text up. It is read again when there is time; until then the old text stays."""
        d = (pg or {}).get("deep")
        return bool(d and d["chunks"] and d.get("v", 1) < deep_read.VERSION)

    def deep_other_pieces(self, limit=20):
        """When the deep read has nothing left to do, give it a page from another piece, the most recently
        photographed piece first. (Pages with nothing hard on them finish at once, so up to `limit` are handed over.)"""
        if self.hub.loading or not self.cfg.get("deep_read_other", True) or self.deep_state() or self.redetecting \
                or not self._deep_can_run() or self.deep.pending():
            return
        base = Path(self.cfg["base_dir"])
        with self.hub.lock:
            todo = [(k, pg) for k, pg in self.hub.pages.items()
                    if k[0] != self.eng.prefix and k not in self.deep_tried and pg["ocr"].get("rv")
                    and ("deep" not in pg or self.deep_outdated(pg) or self.maybes_unread(pg))]
        if not todo:
            return

        ages = {}
        for prefix in {k[0] for k, _pg in todo}:
            try:
                ages[prefix] = -(base / prefix).stat().st_mtime
            except OSError:
                ages[prefix] = 0.0
        until = time.time() + 0.03                   # the window is waiting: the rest next time
        for (prefix, n), pg in sorted(todo, key=lambda item: (self.deep_outdated(item[1]), ages[item[0][0]], item[0]))[:limit]:
            self.deep_tried.add((prefix, n))     # once per run: a page that cannot be read is not retried for ever
            path = base / prefix / pg["file"]
            if path.exists():
                self.deep.submit(prefix, n, path, pg["ocr"], adjust=load_meta(base, prefix, n).get("adjust"),
                                 must=self.maybe_boxes(pg), extra="deep" in pg and not self.deep_outdated(pg))
                if self.deep.pending() or time.time() > until:
                    break

    def _on_deep(self, prefix, n, res):                         # deep-read thread
        try:
            with self.numbers_lock:
                if self.hub.add_deep(prefix, n, res):
                    self.ev.put({"type": "deep", "prefix": prefix, "n": n})
        except Exception as ex:
            self.ev.put({"type": "info", "text": f"Deep read of page {n} could not be stored: {ex}", "level": "check"})

    def _on_deep_done(self, e):
        prefix, n = e["prefix"], e["n"]
        pg = self.hub.get(prefix, n)
        here = prefix == self.eng.prefix
        if not pg or (here and n not in self.pages):
            return
        if here:
            self._apply_ocr(self.pages[n], pg)
        page = f"Page {n}" if here else f"In {prefix}, page {n}"      # the activity list opens the right piece from this
        known = pg.get("deep_before", ())                # read again: only what is new is worth saying
        found = [t for t in results.new_deep_terms(pg, "HIT") if t not in known]
        maybe = [t for t in results.new_deep_terms(pg, "MAYBE") if t not in found and t not in known]
        if found:
            self._log(f"{page}: the deep read found {', '.join(found)} (missed by the fast reader) - check the photo", "hit")
            self._chime("hit")
            self.deep_found.emit(prefix, n, found)
        elif maybe:
            self._log(f"{page}: the deep read maybe found {', '.join(maybe)} - have a look", "maybe")
        fast_maybe = {h["term"] for h in pg["match"]["hits"] if h["strength"] == "MAYBE"}
        sure = sorted(fast_maybe & {h["term"] for h in (pg.get("deep_match") or {}).get("hits", []) if h["strength"] == "HIT"})
        if sure:
            self._log(f"{page}: the deep read backs up the possible match {', '.join(sure)} - accept it in Review", "hit")
        self.text_changed.emit(prefix, n)
        if here:                                     # page numbers in the other signals are of the open piece
            self.page_updated.emit(n)
            if self.sel == n:
                self.selected.emit(n)

    def ocr_backlog(self, quiet=False):
        if self.hub.loading:                         # pages whose text is still being loaded are not unread
            self._backlog_wanted = True
            return
        base, count = Path(self.cfg["base_dir"]), 0
        prefix = self.eng.prefix
        for n, p in list(self.pages.items()):          # this piece: pages read with the old % read measure
            pg = self.hub.get(prefix, n)
            if pg and not pg["ocr"].get("rv") and (prefix, n) not in self.queued and (prefix, n) not in self.ocr_failed:
                self.submit_ocr(prefix, n, p["path"], force_rot=p["rotation"] if p["rotation_set"] else None)
                count += 1
        for d in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("_")) if base.exists() else []:
            for f in sorted(d.glob("*.jpg")):
                key = (d.name, file_no(d.name, f.name))
                if key[1] is not None and self.hub.get(*key) is None and key not in self.queued and key not in self.ocr_failed:
                    self.submit_ocr(*key, f)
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
            self.deep.cancel_all()                           # nothing more for the deep read to do
            self.deep_tried.clear()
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
        if self.hub.loading and self.hub.terms is None:           # starting up: the text is matched as it is loaded
            self.hub.terms = terms
            return True

        def go():
            while self.hub.loading and not self._stopping:       # a list chosen while the saved text is still loading
                time.sleep(0.1)
            self.hub.rematch(terms, notify=lambda pg: self.ev.put({"type": "match", "prefix": pg["prefix"], "n": pg["n"], "fresh": False}))
            self.ev.put({"type": "call", "fn": self.deep_backlog})     # new possible matches: deep read their lines
        threading.Thread(target=go, daemon=True).start()
        return True

    def leave_out_again(self):
        """The setting for text the deep read seems to have made up was changed: use it on every page."""
        threading.Thread(target=self.hub.leave_out_again, daemon=True, args=(
            lambda pg: self.ev.put({"type": "match", "prefix": pg["prefix"], "n": pg["n"], "fresh": False}),)).start()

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
        elif k == "copy":
            self.copy_again(self.problem)
        elif k == "retake":
            if self.cfg.get("manual_mode") or not self.eng.running:
                self.take_photo()
            else:
                self.eng.cancel_retake()
        elif k == "phone":
            self.eng.check_phone()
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
        if self._wait_for_redetect():
            return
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
        if self._wait_for_redetect():
            return
        if not self.eng.prefix:
            self._log("Type the piece reference first.", "check")
            return
        if self.eng.capture_lock.locked():                        # Space pressed twice: one photo is enough
            self._log("Still taking the last photo. Press Space again when it is done.", "check")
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

    # ------------------------------------------------------------------ photos not saved yet, and photos from elsewhere
    def can_copy(self, n):
        """Whether the photo of page n was taken but not copied, so that it can be copied again."""
        p = self.pages.get(n)
        return bool(p and set(p["raw_codes"]) & set(FAILED_CODES) and any(n in s.pages for s in self.eng.stuck()))

    def unsaved(self):
        """How many photos are being taken, or are on their way from the phone."""
        return len(self.eng.queued) + bool(self.eng.shooting)

    def copy_again(self, n=None):
        """Copy a photo that did not arrive again, or (no page given) all of them, of every piece."""
        if self._wait_for_redetect():
            return
        count = self.eng.copy_again(self.eng.prefix if n else None, n)
        if not count:
            self._log("There are no photos waiting to be copied.", "ok")
            return
        self._log(f"Copying the photo of page {n} again." if n else f"Copying {count} photo(s).")
        if n and self.problem == n:
            self.problem = 0
        if self.eng.paused and self.eng.pause_page in (n, None) and self.eng.pause_reason:
            self.eng.resume()
        self._emit_step(force=True)

    def add_photos(self, files):
        """Photos on this computer become new pages of the open piece, in this order. Returns their numbers."""
        if self._wait_for_redetect() or not self.eng.prefix or not files:
            return []
        try:
            ns = self.eng.add_photos(files)
        except OSError as e:
            self._log(f"The photos could not be added ({e}).", "problem")
            return []
        self._log(f"Adding {len(files)} photo(s) as page(s) {ranges(ns)}. The files themselves are left as they are.")
        return ns

    def retake(self, n=None):
        if self._wait_for_redetect():
            return
        n = n or self.problem or self.sel
        r = self.eng.request_retake(n)
        if r:
            self.problem = 0
            self.recent_check = 0
            if not self.eng.running and not self.cfg.get("manual_mode"):
                self.start_capture()
        self._emit_step(force=True)

    def keep(self, n=None):
        if self._wait_for_redetect():
            return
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
        if self._wait_for_redetect():
            return
        n = n or self.sel
        if n not in self.pages:
            return
        moved, shots = self.eng.discard_page(n), []
        if not moved:                                             # a page without a picture: its photo was never copied
            shots = self.eng.discard_waiting(n)
        gone = sorted(self.pages)
        i = gone.index(n)
        beside = (gone[i + 1:i + 2] or gone[max(0, i - 1):i] or [0])[0]
        self.hub.discard(self.eng.prefix, n)
        self.deep.cancel(self.eng.prefix, n)
        old = self.pages.pop(n)
        self._notes_saved(0)
        if self.problem == n:
            self.problem = 0
        self.page_removed.emit(n)
        self.sel = beside                                         # not the last page: Del once more would discard that
        self.selected.emit(self.sel)
        self._emit_step(force=True)

        prefix = self.eng.prefix

        def undo():
            if self.eng.prefix != prefix:
                self._log(f"Open piece {prefix} to bring back page {n}; it is in its _discarded folder.", "check")
                return
            if self.eng.in_use(n):
                self._log(f"Another page has number {n} by now, so the discarded one stays in the _discarded folder of the piece.", "check")
                return
            if not moved:
                try:
                    self.eng.keep_waiting(shots)
                except OSError as e:
                    self._log(f"Page {n} was not brought back ({e}).", "check")
                    return
                self.pages[n] = old
                self.page_updated.emit(n)
                self.select(n)
                return
            if self.eng.undo_discard(n, moved):
                old["uid"] = load_meta(self.cfg["base_dir"], self.eng.prefix, n).get("uid") or old["uid"]
                self.pages[n] = old
                self.notes_changed.emit(n)
                self.submit_ocr(self.eng.prefix, n, old["path"], force=True)
                self.page_updated.emit(n)
                self.select(n)
        self.toast.emit(f"Page {n} discarded", undo)

    def rotate(self, n=None):
        if self._wait_for_redetect():
            return
        n = n or self.sel
        p = self.pages.get(n)
        if not p:
            return
        if not self._set_meta(n, rotation=next_rotation(p["rotation"]), rotation_set=True):
            return
        p["rotation"], p["rotation_set"] = next_rotation(p["rotation"]), True
        self.page_updated.emit(n)
        self.selected.emit(n)
        self.hub.discard(self.eng.prefix, n)
        self.deep.cancel(self.eng.prefix, n)
        self.submit_ocr(self.eng.prefix, n, p["path"], force_rot=p["rotation"], force=True)

    def _set_meta(self, n, **changes):
        """Change a page's record. If it cannot be done just now, say so and change nothing."""
        try:
            update_meta(self.cfg["base_dir"], self.eng.prefix, n, **changes)
            return True
        except OSError as e:
            self._log(f"Page {n} was not changed: {e}. Try again in a moment.", "check")
            return False

    def set_adjust(self, n, adjust, reread=True):
        """Save a page's brightness / contrast / clean-background settings (None = back to normal). The photo file is
        not changed; the settings are used when it is shown, read and exported. reread: read the text again with them."""
        import adjust as adj
        p = self.pages.get(n)
        if not p:
            return
        a = None if adj.is_default(adjust) else adj.normalise(adjust)
        if a == (adj.normalise(p["adjust"]) if p.get("adjust") else None) or self._wait_for_redetect():
            return
        if not self._set_meta(n, adjust=a):
            return
        p["adjust"] = a
        self.page_updated.emit(n)
        if reread:
            self.reread(n)

    def recrop(self, n, quad=None, crop=True, whole_file=False):
        """quad: corner points in original-photo pixels (None = detect again). crop=False: use the whole photo.
        whole_file: find the edges, but don't crop down to one sheet."""
        if not self._wait_for_redetect() and self.eng.recrop(n, quad=quad, crop=crop, whole_file=whole_file):
            self._log(f"Page {n}: " + ("using your outline" if quad is not None else "using the whole photo" if not crop else
                                       "cropping to the whole file" if whole_file else "finding the edges again") + "...")

    def toggle_crop(self, n):
        """The whole photo if the page is cropped, and back again: to the corners set by hand if there were any."""
        p = self.pages.get(n)
        if not p or n in self.crop_wanted:
            return
        m = load_meta(self.cfg["base_dir"], self.eng.prefix, n)
        if p["cropped"]:
            quad, crop = None, False
        else:
            quad, crop = m.get("hand_quad"), True
        if self._wait_for_redetect() or not self.eng.recrop(n, quad=quad, crop=crop, whole_file=bool(m.get("whole_file"))):
            return
        self.crop_wanted[n] = crop
        self._log(f"Page {n}: " + ("using the whole photo" if not crop else "using your outline" if quad else "finding the edges again") + "...")

    def select(self, n):
        """Show page n. (A page noted down as 3 may be 3_1 by now, and the other way round.)"""
        n = next((k for k in (n, half(n, 1), half(n, 2), int(n)) if k in self.pages), n)
        if n in self.pages:
            self.sel = n
            self.selected.emit(n)

    def step_page(self, delta):
        if not self.pages:
            return
        ns = sorted(self.pages)
        i = ns.index(self.sel) if self.sel in ns else len(ns) - 1
        self.select(ns[max(0, min(len(ns) - 1, i + delta))])

    def beside(self, n):
        """The pages just after and before page n."""
        ns = sorted(self.pages)
        i = ns.index(n) if n in self.pages else len(ns)
        return [*ns[i + 1:i + 2], *ns[max(0, i - 1):i]]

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
                name = self.eng.try_shutter()
                if name is None:
                    self.eng.info("A photo is being taken already. Try again in a moment.", "check")
                    return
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
                  "advice": p["advice"], "uid": p.get("uid")} for p in items]
        for page in pages:
            if page["uid"]:
                e = self.notes.entry(prefix, page["uid"])
                page["note"], page["tags"] = e["note"], e["tags"]
                page["pins"] = [(x, y, note) for _id, _k, x, y, note in self.pins_on_page(page["n"])]
        bookmarks = [(item["title"], ns[0]) for item, ns in self.item_ranges()]
        ocr_pages = self.hub.for_prefix(prefix)
        uid_map = self.uid_map()
        meta = self.file_meta()
        self.busy.emit("Exporting PDF", 0, len(pages))

        def go():
            try:
                pdfs, summary = export_pdf.export_book(self.cfg, prefix, pages, ocr_pages, meta, bookmarks=bookmarks,
                                                       progress=lambda d, t: self.ev.put({"type": "busy", "text": "Exporting PDF", "done": d, "total": t}))
                self.notes.write_csv(summary.parent / "notes.csv", [prefix], uid_map)
                self.ev.put({"type": "export_done", "pdfs": [str(p) for p in pdfs], "dir": str(summary.parent)})
            except Exception as e:
                self.ev.put({"type": "export_done", "error": str(e)})
        threading.Thread(target=go, daemon=True).start()

    def open_folder(self):
        d = Path(self.cfg["base_dir"]) / self.eng.prefix if self.eng.prefix else Path(self.cfg["base_dir"])
        d.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(str(d))

    # ------------------------------------------------------------------ notes, tags and pins
    def uid(self, n, create=False):
        """The permanent id of page n of this piece (create=True gives one to a page saved by an older version)."""
        p = self.pages.get(n)
        if not p:
            return None
        if not p.get("uid") and create:
            p["uid"] = page_uid(self.cfg["base_dir"], self.eng.prefix, n)
        return p.get("uid")

    def uid_map(self):
        return {n: p["uid"] for n, p in self.pages.items() if p.get("uid")}

    def entry(self, n):
        return self.notes.entry(self.eng.prefix, self.uid(n))

    def has_notes(self, n):
        e = self.entry(n)
        return bool(e["note"].strip() or e["pins"])

    def _notes_saved(self, n):
        self.notes_changed.emit(n)
        self._notes_csv.start()

    def write_notes_csv(self):
        """notes.csv next to matches.csv: every piece's notes and pins."""
        root = Path(self.cfg["base_dir"]) / "_notes"
        if root.exists():
            self.notes.write_csv(Path(self.cfg["base_dir"]) / "notes.csv", sorted(f.stem for f in root.glob("*.json")),
                                 self._uids_of)

    def _uids_of(self, prefix):
        """{page number: uid} of any piece, from its files."""
        if prefix == self.eng.prefix:
            return self.uid_map()
        base = self.cfg["base_dir"]
        found = {}
        for f in (Path(base) / prefix / "_meta").glob(f"{prefix}_*.json"):
            n = page_no(f.stem[len(prefix) + 1:])
            if n is not None and page_path(base, prefix, n).exists():
                uid = load_meta(base, prefix, n).get("uid")
                if uid:
                    found[n] = uid
        return found

    def update_notes(self, n, uid=None, **changes):
        """Set a page's note, tags or needs_review. uid: the page it was typed for, in case the number has since
        been reused."""
        uid = uid or self.uid(n, create=True)
        if uid:
            self.notes.update(self.eng.prefix, uid, n, **changes)
            self._notes_saved(n)

    def tags_of(self, prefix, n):
        """The tags of a page of any piece."""
        if prefix == self.eng.prefix:
            return self.entry(n)["tags"]
        return self.notes.entry(prefix, load_meta(self.cfg["base_dir"], prefix, n).get("uid"))["tags"]

    def set_tags(self, prefix, n, tags):
        """Tag a page of any piece."""
        if prefix == self.eng.prefix:
            if n in self.pages:
                self.update_notes(n, tags=tags)
        else:
            self.notes.update(prefix, page_uid(self.cfg["base_dir"], prefix, n), n, tags=tags)
            self._notes_saved(0)

    def tag_pages(self, numbers, tags):
        self.notes.add_tags(self.eng.prefix, [(self.uid(n, create=True), n) for n in numbers if n in self.pages], tags)
        self._notes_saved(0)

    def page_geom(self, n):
        """How page n was made from its original photo, or None if there is no original to place pins on."""
        p = self.pages.get(n)
        if not p or not p.get("original") or not Path(p["original"]).exists():
            return None
        meta = load_meta(self.cfg["base_dir"], self.eng.prefix, n)
        if meta.get("geom"):
            return meta["geom"]
        from ui.widgets.image_view import upright_size
        return geometry.from_meta(meta, upright_size(p["original"]), self.cfg.get("crop_margin", 0.015),
                                  self.cfg.get("spread_overlap", 0.03))

    def pins_on_page(self, n):
        """[(id, number, x, y, note)] with x, y as fractions of the page as shown."""
        pins = self.entry(n)["pins"]
        geom = self.page_geom(n) if pins else None
        if not geom:
            return []
        rot = self.pages[n]["rotation"]
        return [(p["id"], k, *geometry.to_page(p["x"], p["y"], geom, rot), p.get("note", "")) for k, p in enumerate(pins, 1)]

    def add_pin(self, n, fx, fy):
        """A pin at (fx, fy), fractions of the page as shown. Returns its id, or None."""
        geom = self.page_geom(n)
        if not geom:
            self._log(f"Page {n} has no original photo, so pins can't be placed on it.", "check")
            return None
        x, y = geometry.to_original(fx, fy, geom, self.pages[n]["rotation"])
        pin = self.notes.add_pin(self.eng.prefix, self.uid(n, create=True), n, x, y)
        self._notes_saved(n)
        return pin

    def move_pin(self, n, pin_id, fx, fy):
        geom = self.page_geom(n)
        if geom:
            x, y = geometry.to_original(fx, fy, geom, self.pages[n]["rotation"])
            self.notes.change_pin(self.eng.prefix, self.uid(n), n, pin_id, x=round(x, 1), y=round(y, 1))
            self._notes_saved(n)

    def set_pin_note(self, n, pin_id, text, uid=None):
        self.notes.change_pin(self.eng.prefix, uid or self.uid(n), n, pin_id, note=text)
        self._notes_saved(n)

    def delete_pin(self, n, pin_id):
        self.notes.delete_pin(self.eng.prefix, self.uid(n), n, pin_id)
        self._notes_saved(n)

    # ------------------------------------------------------------------ correcting the text (see textfix.py)
    def text_base(self, prefix, n):
        """What there is to correct on a page: {reader: (lines as read, lines as shown, indexes left out)}."""
        pg = self.hub.get(prefix, n)
        return {r: (results.as_read(pg, r)["lines"], pg[r]["lines"], tuple(pg.get("left_out", ())) if r == "deep" else ())
                for r in textfix.READERS if pg and pg.get(r) and results.as_read(pg, r)}

    def correct_text(self, prefix, n, texts, base=None):
        """Make the text of a page say this. texts: {reader: [its lines]}; base: the text_base they were typed over, in case the
        page has been read again since. What was read is kept, so it can be put back. Returns whether it was saved."""
        pg, base = self.hub.get(prefix, n), base or self.text_base(prefix, n)
        lost = pg.get("lost", {}) if pg else {}
        return self._save_fixes(prefix, n, {r: textfix.compare(*base[r][:2], texts[r], base[r][2]) + lost.get(r, []) for r in texts if r in base})

    def keep_guess(self, prefix, n, lines=None):
        """Lines the deep read seemed to have made up (indexes as read, or None for all of them) are right: put them back."""
        pg = self.hub.get(prefix, n)
        if pg:
            read = results.as_read(pg, "deep")["lines"]
            self._save_fixes(prefix, n, {"deep": self._fixes(prefix, n).get("deep", []) + [
                textfix.fix(read[i], [read[i]["text"]], kept=True) for i in pg.get("left_out", {}) if lines is None or i in lines]})

    def drop_lost(self, prefix, n):
        """Forget the corrections that no longer fit the text of a page."""
        pg = self.hub.get(prefix, n)
        if pg:
            self._save_fixes(prefix, n, {r: [f for f in self._fixes(prefix, n).get(r, []) if f not in lost] for r, lost in pg.get("lost", {}).items()})

    def as_it_was_read(self, prefix, n):
        """Forget every correction of a page."""
        self._save_fixes(prefix, n, {r: [] for r in textfix.READERS})

    def _page_id(self, prefix, n, create=False):
        return self.uid(n, create) if prefix == self.eng.prefix and n in self.pages else page_uid(self.cfg["base_dir"], prefix, n, create)

    def _fixes(self, prefix, n):
        return self.notes.text_fixes(prefix, self._page_id(prefix, n))

    def _save_fixes(self, prefix, n, changed, undoing=False):
        uid = self._page_id(prefix, n, create=True)
        before = dict(self.notes.text_fixes(prefix, uid)) if uid else {}
        after = {**before, **changed}
        if uid and {k: v for k, v in after.items() if v} == before:
            return True                                      # nothing has changed
        if not uid or not self.notes.set_text_fixes(prefix, uid, after):
            self._log(f"Page {n}: your corrections were NOT saved, as its files cannot be read just now. Try again in a moment.", "problem")
            return False
        pg = self.hub.correct(prefix, n, uid)
        if prefix == self.eng.prefix and n in self.pages:
            self._apply_ocr(self.pages[n], pg)
            self.page_updated.emit(n)
        self.text_changed.emit(prefix, n)
        if not undoing:
            self.toast.emit(f"Text of page {n} corrected", lambda: self._save_fixes(prefix, n, {r: before.get(r, []) for r in textfix.READERS}, True))
        return True

    # ------------------------------------------------------------------ highlighting, search and words
    HIGHLIGHTS = ("all", "matches", "none")

    def highlight(self):
        h = self.cfg.get("highlight")
        if h not in self.HIGHLIGHTS:                      # settings from before there were three states
            h = "all" if self.cfg.get("show_text_areas", True) else "matches"
        return h

    def set_highlight(self, state):
        self.cfg["highlight"] = state
        save_cfg(self.cfg)
        self.highlight_changed.emit(state)

    def cycle_highlight(self):
        self.set_highlight(self.HIGHLIGHTS[(self.HIGHLIGHTS.index(self.highlight()) + 1) % 3])

    def find(self, query, prefix, n=None, similar=True):
        """Hits for the search box: on page (prefix, n), or on the whole piece if n is None. Covers the fast
        reader's text, the deep read and your notes and tags. similar: also words spelled a little differently."""
        with self.hub.lock:
            pages = {k: {"ocr": pg["ocr"]["lines"], "deep": (pg.get("deep") or {}).get("lines", [])}
                     for k, pg in self.hub.pages.items() if k[0] == prefix and n in (None, k[1])}
        for num, texts in self.note_texts(prefix).items():
            if n in (None, num):
                pages.setdefault((prefix, num), {})["notes"] = texts
        return search.find_hits(query, [(p, k, parts) for (p, k), parts in pages.items()], similar)

    def note_texts(self, prefix):
        """{page number: [note, tags, pin notes]} for searching."""
        return {n: [t for t in [e.get("note", ""), " ".join(e.get("tags", []))] + [p.get("note", "") for p in e.get("pins", [])] if t]
                for n, e in self._noted_pages(prefix)}

    def _noted_pages(self, prefix):
        """[(page number, its notes)] of any piece."""
        here = prefix == self.eng.prefix
        numbers = {u: n for n, u in self.uid_map().items()} if here else {}
        pages = [(numbers.get(uid) if here else e.get("n"), e) for uid, e in self.notes.doc(prefix)["pages"].items()]
        return [(n, e) for n, e in pages if n is not None]

    def added_texts(self, prefix):
        """{page number: [(where it is, text)]} of what you have added: "note", "tag", "pin" and "item" (its title)."""
        out = {}
        for n, e in self._noted_pages(prefix):
            out[n] = [(w, t) for w, t in [("note", e.get("note", ""))] + [("tag", t) for t in e.get("tags", [])]
                      + [("pin", p.get("note", "")) for p in e.get("pins", [])] if t.strip()]
        items = {i["start_uid"]: i["title"] for i in self.notes.items(prefix)}
        if items:
            if prefix == self.eng.prefix:
                numbers = {u: n for n, u in self.uid_map().items()}
            else:                                                # looked up once, as it means opening a file for each page
                ns = [n for p, n in self.hub.pages.copy() if p == prefix]
                key = (prefix, tuple(items), len(ns))
                if key not in self._item_starts:
                    self._item_starts[key] = {load_meta(self.cfg["base_dir"], prefix, n).get("uid"): n for n in ns}
                numbers = self._item_starts[key]
            for uid, title in items.items():
                if numbers.get(uid) is not None:
                    out.setdefault(numbers[uid], []).append(("item", title))
        return out

    def _rematch_piece(self):
        prefix = self.eng.prefix

        def go():
            self.hub.rematch_piece(prefix, notify=lambda pg: self.ev.put(
                {"type": "match", "prefix": pg["prefix"], "n": pg["n"], "fresh": False}))
        threading.Thread(target=go, daemon=True).start()
        self.words_changed.emit()

    def add_word(self, word):
        """Highlight a word on every page of this piece (without changing the word list)."""
        word = " ".join(word.split())[:80]
        if not self.eng.prefix or not wordlist.word_term(word):
            return False
        self.notes.add_word(self.eng.prefix, word)
        self._log(f'Highlighting "{word}" on this piece.', "ok")
        self._rematch_piece()
        return True

    def remove_word(self, word):
        self.notes.remove_word(self.eng.prefix, word)
        self._rematch_piece()

    def save_word_to_list(self, word):
        """Add a word to the CSV word list for good."""
        word = " ".join(word.split())[:80]
        path = self.cfg.get("word_list")
        if not path or not Path(path).exists():
            self._log("Load a word list first (from the settings menu), then save words to it.", "check")
            return False
        try:
            added = wordlist.append_term(path, word)
        except PermissionError:
            self._log(f"{Path(path).name} is open in another program (Excel?). Close it and try again.", "problem")
            return False
        except (OSError, ValueError, UnicodeError) as e:
            self._log(f"The word list could not be changed: {e}", "problem")
            return False
        self._log(f'"{word}" {"added to" if added else "is already in"} {Path(path).name}.', "ok")
        self.load_word_list(path, quiet=True)
        return True

    # ------------------------------------------------------------------ items within a piece
    def citation_for(self, numbers, prefix=None):
        """A reference for these pages, ready to paste. prefix: the piece they are in (None = the open one)."""
        prefix = prefix or self.eng.prefix
        if prefix == self.eng.prefix:
            numbers = [n for n in numbers if n in self.pages]
        meta = self._listed(prefix or "") or {}
        ranges = self.notes.item_ranges(prefix, self._uids_of(prefix)) if prefix and self.notes.items(prefix) else []
        items = [next((item["title"] for item, ns in ranges if n in ns), "") for n in sorted(numbers)]
        reference = meta.get("ref") or self.notes.settings(prefix).get("reference") or prefix
        return citation.cite(numbers, reference,
                             self.cfg.get("citation_format") or citation.DEFAULT_FORMAT,
                             self.cfg.get("archive_name", ""), meta.get("title", ""), items)

    def item_at(self, n):
        """The item that starts on page n, or None."""
        uid = self.uid(n)
        return next((i for i in self.notes.items(self.eng.prefix) if i["start_uid"] == uid), None) if uid else None

    def item_ranges(self):
        return self.notes.item_ranges(self.eng.prefix, self.uid_map()) if self.eng.prefix else []

    def item_of(self, n):
        return next((item for item, ns in self.item_ranges() if n in ns), None)

    def start_item(self, n, title):
        uid = self.uid(n, create=True)
        if not uid:
            return
        self.notes.start_item(self.eng.prefix, uid, title.strip() or "Untitled item")
        self.pages[n]["suggest"] = None
        self._log(f"Page {n} starts a new item: {title.strip()}", "ok")
        self._notes_saved(0)

    def remove_item(self, n):
        self.notes.remove_item(self.eng.prefix, self.uid(n))
        self._notes_saved(0)

    def suggested_title(self, n):
        pg = self.hub.get(self.eng.prefix, n)
        return covers.title_for(pg["ocr"]["lines"]) if pg else f"Item starting on page {n}"

    def reject_cover(self, n):
        self.notes.reject_cover(self.eng.prefix, self.uid(n, create=True))
        self.pages[n]["suggest"] = None
        self.notes_changed.emit(n)

    def _suggest_cover(self, n):
        """Note on the page whether it looks like a cover (only a suggestion: the user decides)."""
        p, pg = self.pages.get(n), self.hub.get(self.eng.prefix, n)
        if not p:
            return
        p["suggest"] = None
        if not pg or not self.cfg.get("suggest_items", True) or self.item_at(n):
            return
        if p.get("uid") and p["uid"] in self.notes.doc(self.eng.prefix)["rejected_covers"]:
            return
        near = [self.pages[k]["colour"] for i in range(int(n) - 3, int(n) + 4) for k in (i, half(i, 1), half(i, 2)) if k != n and k in self.pages]
        p["suggest"] = covers.suggest(pg["ocr"]["lines"], p.get("colour"), near)

    # ------------------------------------------------------------------ whole-piece actions
    def keep_many(self, numbers):
        if self._wait_for_redetect():
            return
        done = 0
        for n in list(numbers):
            p = self.pages.get(n)
            if p and self.tile_level(p) in ("problem", "check") and self.eng.approve_page(n):
                p["approved"] = True
                self._derive(p)
                done += 1
                if self.problem == n:
                    self.problem = 0
                if self.recent_check == n:
                    self.recent_check = 0
                self.page_updated.emit(n)
        if self.sel in numbers:
            self.selected.emit(self.sel)
        self._log(f"Kept {done} page(s) as they are.", "ok")
        self._emit_step(force=True)

    def piece_settings(self):
        return self.eng.settings()

    def set_piece_setting(self, key, value):
        """Loose sheets mode, crop mode, or the warnings that are fine for this piece."""
        if not self.eng.prefix:
            return
        self.notes.set_setting(self.eng.prefix, key, value)
        flags = {}
        for n, p in self.pages.items():
            self._derive(p)
            if p["level"] != "ok":
                flags[n] = {"level": p["level"], "codes": p["codes"], "advice": p["advice"], "notes": p["notes"]}
        self.eng.restore_flags(flags)
        if key == "loose_sheets" and value and self.eng.pause_reason:
            self.eng.resume()
        self.problem = 0 if self.problem not in flags else self.problem
        self.pages_reset.emit()
        self.selected.emit(self.sel)
        self._emit_step(force=True)

    def redetect_preview(self, n):
        """(current page path, proposed picture, current warnings, proposed warnings) for page n."""
        from image_checks import load_upright
        meta = load_meta(self.cfg["base_dir"], self.eng.prefix, n)
        orig = self.eng.original_of(n, meta)
        img = load_upright(orig) if orig else None
        if img is None:
            return None
        read = self.eng.read_says(n, meta, img, self._as_read(self.eng.prefix, n)) or {}
        read.pop("again", None)
        found = self.eng.analyse(self.eng.prefix, img, crop=False if keeps_whole(meta) else None, **read)
        rules = self.eng.settings()
        return (str(page_path(self.cfg["base_dir"], self.eng.prefix, n)), found["flat"],
                piece_rules(meta.get("codes") or [], rules), piece_rules(found["codes"], rules))

    def _as_read(self, prefix, n):
        pg = self.hub.get(prefix, n)
        return results.as_read(pg) if pg else None

    def redetect_all(self, only=None):
        """Find the edges again on every page of the piece, or on only = {piece: pages}, in the background."""
        todo = {k: ns for k, ns in ({self.eng.prefix: self.eng.redetect_candidates(self.pages)} if only is None else only).items() if ns}
        total = sum(map(len, todo.values()))
        if not total or self.redetecting:
            return
        if self.eng.working or not self.eng.jobs.empty():
            self._log("A photo is still being processed. Try re-detecting again in a moment.", "check")
            return
        if self.eng.running:
            self.stop_capture()
        self.eng.redetect_undo = {}

        def go():
            done = 0
            try:
                for prefix in sorted(todo, key=lambda k: (k != self.eng.prefix, k)):              # the open piece first
                    ns, before = todo[prefix], sum(len(todo[k]) for k in self.eng.redetect_undo)
                    done += len(self.eng.redetect(ns, prefix=prefix, stop=lambda: self.stop_redetect or self._stopping,
                                                  text_of=lambda n, prefix=prefix: self._as_read(prefix, n),
                                                  progress=lambda d, _t, before=before: self.redoing.update(done=before + d)))
                    if self.stop_redetect or self._stopping:
                        break
            finally:
                self.ev.put({"type": "call", "fn": lambda: self._redetected(done, total)})
        self._redetect_on("Cropping again", total, go, can_stop=True)
        self._log(f"Cropping {total} photo(s) again. To see how far it is, or stop it, click the signs at the top right.")

    def _redetect_on(self, text, total, go, can_stop=False):
        """Do something to many pages on another thread. Nothing else changes them meanwhile (see _wait_for_redetect)."""
        self.redetecting, self.stop_redetect = True, False
        self.redoing = {"text": text, "done": 0, "total": total, "since": time.time(), "can_stop": can_stop}
        self.work.emit(self.work_list())
        self._redetect_thread = threading.Thread(target=go, daemon=True, name="redetect")
        self._redetect_thread.start()

    def stop_redoing(self):
        """Stop cropping again after the photo it is on. The others stay as they are."""
        self.stop_redetect = True
        self.work.emit(self.work_list())

    def _redone(self):
        self.redetecting, self.redoing = False, None
        self.work.emit(self.work_list())

    def _redetected(self, count, total):
        self._redone()
        self._log(f"Edges found again on {count} photo(s)" + (f" of {total}. You stopped it: the others are as they were" if self.stop_redetect else "")
                  + ". Undo is in the settings menu.", "ok")
        self.redetect_done.emit(count)

    def undo_redetect(self):
        if self.redetecting:
            return
        total = sum(len(after) for _keep, after in self.eng.redetect_undo.values())
        if not total:
            self._log("Nothing to undo.", "info")
            return

        def go():
            back = []
            try:
                back = self.eng.undo_redetect(progress=lambda d, _t: self.redoing.update(done=d))
            except Exception as e:
                self.ev.put({"type": "info", "text": f"Not all pages could be put back: {e}", "level": "problem"})
            finally:
                self.ev.put({"type": "call", "fn": lambda: self._put_back(back)})
        self._redetect_on("Putting pages back", total, go)

    def _put_back(self, back):
        self._redone()
        base = self.cfg["base_dir"]
        for prefix, n in back:
            self.hub.discard(prefix, n)
            self.deep.cancel(prefix, n)
            self.deep_tried.discard((prefix, n))
        sel = self.sel
        self._load_pages()
        self.sel = sel if sel in self.pages else self.sel
        for prefix, n in back:
            m = load_meta(base, prefix, n)
            self.submit_ocr(prefix, n, str(page_path(base, prefix, n)), force_rot=m.get("rotation") if m.get("rotation_set") else None, force=True)
        self.pages_reset.emit()
        self.selected.emit(self.sel)
        self._log(f"Put back {len(back)} page(s) as they were before re-detecting.", "ok")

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
