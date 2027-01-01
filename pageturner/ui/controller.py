"""Glue between the background engine / OCR and the Qt widgets.

Owns the Engine, OcrService and Results; keeps one dict per saved page; drains the engine's event queue on
a timer (so all widget updates happen on the GUI thread) and works out the single "next step" for the
big primary button and the banner. What it can do is in parts, in ui/control: they are one object, split up to be read.
"""
import logging
import os
import queue
import re
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from pageturner import deep_read
from pageturner import export_pdf
from pageturner import file_list
from pageturner import leftovers
from pageturner import name_index
from pageturner import ocr
from pageturner import phone_banner
from pageturner import rename_page
from pageturner import results
from pageturner.engine import Engine
from pageturner.pages import ranges
from pageturner.settings import piece_name, save_cfg
from pageturner.ui.control.again import Again
from pageturner.ui.control.pages import Pages
from pageturner.ui.control.reading import Reading
from pageturner.ui.control.deep import DeepReading
from pageturner.ui.control.elsewhere import Elsewhere
from pageturner.ui.control.capturing import Capturing
from pageturner.ui.control.changing import Changing
from pageturner.ui.control.noting import Noting
from pageturner.ui.control.words import Words
from pageturner.ui.control.downloads import Downloads
from pageturner.ui.control.finding import Finding
from pageturner.ui.control.translating import Translating
from pageturner.ui.two_pages import TwoPages
from pageturner.ui.up_to_date import UpToDate


SETTLE = 20          # seconds after starting before the slow background work begins: the deep read's model takes 2 GB to load


class Controller(Pages, Reading, Again, DeepReading, Capturing, Changing, Noting, Finding, Words, Downloads, TwoPages, UpToDate, Elsewhere, Translating, QObject):
    live = Signal(QImage, dict)          # picture + overlay info (quad, cut, covered, confident)
    motion = Signal(float)
    bar = Signal(str, str)               # engine state key, text
    step = Signal(dict)                  # next step: key, level, banner, primary label, page
    pages_reset = Signal()               # piece changed / pages reloaded
    # (page numbers are sent as objects: whole numbers, or halves such as 3_1, see pages.Half)
    page_updated = Signal(object)        # one page added or changed
    page_removed = Signal(object)
    pages_changed = Signal()             # many pages changed at once (their saved text was loaded, or matched again)
    elsewhere = Signal()                 # what there is to review in other pieces was counted (to_review)
    text_changed = Signal(str, object)   # the text of a page of any piece was read or read again (prefix, page)
    selected = Signal(object)            # page shown in the "last page" / review viewer (0 = none)
    log = Signal(str, str)               # text, level
    notice = Signal(str, str)            # the same, of a warning that has to stay until it was seen (it is in log too)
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
    findings_changed = Signal(str)       # a subject or its findings (its id)
    highlight_changed = Signal(str)      # "all" / "matches" / "none"
    words_changed = Signal()             # the piece's own highlighted words
    numbers_changing = Signal()          # a page is about to get another number: save what has been typed for a page
    redo_started = Signal()              # many pages are being cropped or read again
    redetect_done = Signal(int)          # pages redone by "re-detect all"
    names_changed = Signal()             # the people, places, organisations and dates found, or how far finding them has got
    update_found = Signal()              # GitHub has said which version is the newest (see update)
    models_changed = Signal(str)         # language models were installed ("" = fine, else what went wrong)
    translated = Signal(object, str)     # (piece, page), what went wrong ("" = fine)
    translate_step = Signal()            # another sentence of the page you asked for (see translating)
    _translate_end = Signal(object, str)
    _translate_step = Signal(int, int)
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
        self.read_after = set()          # (piece, page): read as soon as its new crop is saved, also if pages are not read by themselves
        self.deep_after = set()          # (piece, page): deep read again once it has been read, also if deep read is off: it had been
        self.hand_edits = set()          # (piece, page): its crop was changed by hand, so it waits to be read (see read_later)
        self.edit_wait = {}              # (piece, page) -> when to read it, after your changes to it
        self._edit_timer = QTimer(self, interval=500, timeout=self.read_edited)
        self.settled = 0                 # when the slow background work may start (see start)
        self.deep = deep_read.DeepReader(cfg, self._on_deep, can_run=self._deep_can_run, can_ask=self._deep_can_ask,
                                         on_state=lambda t: self.ev.put({"type": "info", "text": t, "level": "check"}))
        self.names = name_index.NameIndex(cfg, self.hub, can_run=self._deep_can_run,
                                          on_change=lambda: self.ev.put({"type": "call", "fn": self.names_changed.emit}),
                                          on_error=lambda t: self.ev.put({"type": "info", "text": t, "level": "check"}))
        self.installing = False
        self.queued, self.seen_errors = set(), set()
        self._again_start()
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
        self.phone_info = {"connected": None, "camera": None, "seen": None, "battery": None, "temp": None, "free_gb": None}
        self.files = []
        self.exporting = False
        self.live_ocr_busy = False       # a live-picture text test is with the reader
        self.live_ocr_last = 0.0
        self.live_ocr = None             # latest live text test result
        self.eng.on_saved = self._on_saved
        self.eng.free_memory = self.deep.make_room
        if demo and hasattr(phone, "hold"):
            phone.hold = lambda: not self.eng.running or self.eng.paused or bool(self.eng.retake)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._pump)
        self._tick = QTimer(self)
        self._tick.timeout.connect(self._second)
        self._last_step = None
        self.redetecting = False
        self.redid_by_hand = False       # the last cropping again also replaced crops made by hand
        self.stop_redetect = False       # leave the rest of the pages as they are
        self._redetect_thread = None
        self.redoing = None              # while it runs: {"text", "done", "total", "since", "can_stop"} for the sign at the top
        self.numbers_lock = threading.RLock()     # held while a page's number must not change
        self._parts_known = {}            # see deep_elsewhere
        self.deep_tried = set()           # other pieces' pages already handed to the deep read
        self._deep_found_at, self._deep_there = 0.0, False      # whether the deep reader is installed, looked up now and then
        self._backlog_wanted = False      # look for unread pages once the saved text has been loaded
        self._stopping = False
        self._elsewhere_start()
        self._translate_start()
        for s in (self.page_updated, self.page_removed, self.pages_reset, self.pages_changed, self.text_changed):
            s.connect(self._names_soon)
        self._names_timer = QTimer(self, singleShot=True, interval=3000, timeout=self._look_for_names)
        self._tags_timer = QTimer(self, singleShot=True, interval=800, timeout=lambda: self.names.set_tags(self.page_tags()))
        self.notes_changed.connect(lambda _n: self._tags_timer.start())
        self._item_starts = {}            # other pieces: (item starts, pages) -> which page each item starts on
        self.notes_waiting = {}           # (save folder, piece, page id) -> (page, changes): notes that could not be saved yet
        self._notes_retry = QTimer(self, singleShot=True, interval=3000, timeout=self.save_waiting_notes)
        self._findings_start()
        self._copy_timer = QTimer(self, singleShot=True, interval=15000, timeout=self.write_copies)
        for s in (self.pages_reset, self.pages_changed, self.page_removed, self.numbers_changing):
            s.connect(lambda *_: self._page_by_id.clear())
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
        try:
            count, size = leftovers.clear(self.cfg["base_dir"], in_use=lambda: [keep for keep, _after in list(self.eng.redetect_undo.values())])
            if count:
                self.ev.put({"type": "info", "level": "ok", "text": f"{count} old copies of pages were removed, which frees {size / 1e9:.1f} GB. The pages and their "
                             "original photos are all there."})
        except OSError:
            pass                                                 # tried again next time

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
        if not (self._redetect_thread and self._redetect_thread.is_alive()):
            self.eng.forget_undo()
        self.svc.stop()
        self.deep.stop()
        self.names.stop()
        if self._translate_thread:                   # the sentence it is on
            self._translate_thread.join(5)
        try:
            self.eng.phone.restore_stay_awake()
        except Exception:
            pass
        if self._notes_csv.isActive():
            self._notes_csv.stop()
            self.write_notes_csv()
        self.write_copies()
        self.hub.flush()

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

    def piece_name(self, prefix):
        """A piece as people write it (WO 170/692), not as its folder is called."""
        return self.notes.settings(prefix).get("reference") or prefix

    def file_meta(self):
        return self._listed(self.eng.prefix)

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
            return {"key": "phone", "level": "check", "banner": "Tap Allow on your phone" if self.phone_info.get("seen") == "unauthorized" else "The phone is not connected"}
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
                    self._log(f"Something went wrong ({type(ex).__name__}: {ex}). The details are in the log: see Help, If something goes wrong.", "problem", stay=True)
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
            if e.get("stay"):
                self.notice.emit(e["text"], e["level"])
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
            self.phone_info.update(connected=e["connected"], camera=e["camera"], seen=e.get("seen"))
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
                self._log(f"Export failed: {e['error']}", "problem", stay=True)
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
        self._feed_again()
        self.ocr_queue.emit(self.ocr_waiting, len(self.hub.terms) if self.hub.terms else 0)
        self.deep_other_pieces()
        self.translate_next()
        self.deep_queue.emit(self.deep.pending(), self.deep_state())
        self.work.emit(self.work_list())
        self._maybe_live_ocr()
        if self.to_split:
            self._split_waiting()
        # every few minutes when the reader is idle, look for saved pages that were never read
        if time.time() - self._last_catchup > 300 and not self.ocr_waiting and self.cfg.get("auto_ocr", True) \
           and not self.svc.broken:
            self._last_catchup = time.time()
            threading.Thread(target=self.ocr_backlog, kwargs={"quiet": True}, daemon=True).start()
        self._emit_step()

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
                                                       on_backup_failed=lambda why: self.eng.info(
                                                           f"The PDF is saved, but could not be copied to the backup folder ({why}).", "check", stay=True),
                                                       progress=lambda d, t: self.ev.put({"type": "busy", "text": "Exporting PDF", "done": d, "total": t}))
                self.notes.write_csv(summary.parent / "notes.csv", [prefix], uid_map)
                self.ev.put({"type": "export_done", "pdfs": [str(p) for p in pdfs], "dir": str(summary.parent)})
            except Exception as e:
                self.ev.put({"type": "export_done", "error": str(e)})
        threading.Thread(target=go, daemon=True).start()

    def open_folder(self, folder=None):
        """The open piece's folder, or another."""
        d = Path(folder or (Path(self.cfg["base_dir"]) / self.eng.prefix if self.eng.prefix else self.cfg["base_dir"]))
        d.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(str(d))

    # ------------------------------------------------------------------ misc
    def _log(self, text, level="info", stay=False):
        self.eng.info(text, level, **({"stay": True} if stay else {}))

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
