"""The capture engine: watches the phone, fires the shutter, saves, flattens and checks each page.

Runs on two background threads (loop: watch the screen; worker: copy + process photos) and talks to the
UI only through `events` (a queue of plain dicts):

  {"type": "bar", "state": ..., "text": ..., "color": ...}   transient status (see STATES)
  {"type": "live", "img": rgb, "quad": [[x,y]...] | None, "cut": [...], "covered": bool, "confident": bool}
  {"type": "motion", "value": float}
  {"type": "page", "prefix", "n", "level": ok|check|problem, "codes": [...], "advice": str, "notes": str,
                   "path": str | None, "original": str | None}
  {"type": "phone", "connected": bool, "camera": bool, "seen": what was found (see Phone.connected)}
  {"type": "dev_stats", "stats": (battery %, temp C, free GB)}
  {"type": "info", "text": str, "level": "info"|"ok"|"check"|"problem"}
  {"type": "prefix", "prefix": str}
"""
import csv, gc, hashlib, logging, math, os, queue, shutil, threading, time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from pageturner import backup
from pageturner import geometry
from pageturner import page_detect as pd
from pageturner import recent
from pageturner import rename_page
from pageturner import sheets
from pageturner import waiting
from pageturner.image_checks import imwrite, in_words, is_duplicate, shifted_diff, short_of_memory, similarity, load_upright, make_thumb, sharpness, small_gray, thumb_diff, work_gray
from pageturner.notes import NotesStore, new_uid, page_uid
from pageturner.pages import Half, half, load_meta, numbers, page_no, read_meta, meta_path, page_path, replace_file, save_meta, update_meta
from pageturner.phone import PhoneError
from pageturner.settings import CAPT, ERR, IDLE, LOG_COLS, RETAKE, SAVED, WAIT, piece_name, redo_threads, save_cfg
from pageturner.waiting import Shot

HOLD_SECONDS = 8.0      # auto: longest wait for a cut-off page to be moved or a page to be turned
FAILED_SHOTS = 3        # auto: pause after this many photos in a row that the camera did not take
LOW_DISK = 1 << 30      # say so when there is less free space than this where the pages are saved

# Plain-English messages. Every problem says what to do about it.
PROBLEM_TEXT = {
    "covered": "A hand is over the page - move it away and retake",
    "copy_failed": "The photo is still only on the phone - check the cable, then copy it again",
    "file_failed": "The photo could not be read from its folder - check that it is there, then copy it again",
    "unreadable": "The photo could not be opened - copy it again, or retake",
    "processing": "Something went wrong saving this page - copy it again, or retake",
    "spread_cut": "The facing page in this photo is cut off - retake both pages",
}
CHECK_TEXT = {
    "blurry": "Text looks blurry - hold still and retake, or keep it if it reads fine",
    "duplicate": "Looks the same as the last page - did the page turn? Retake or keep",
    "not_found": "Couldn't find the page edges - the whole photo was saved",
    "uneven": "The page outline is very ragged - check nothing is covering it",
    "two_pages": "Looks like two pages in one photo - split it in Check photos, or keep it if it is one page",
}


def live_light(pic, find):
    """(brightness 0-255, share of glare) of the page in a live picture (the whole picture if no page was found)."""
    g = cv2.cvtColor(pic, cv2.COLOR_BGR2GRAY)
    if find is not None and find.found:
        fw, fh = find.size
        q = (np.asarray(find.quad, float) * [g.shape[1] / max(fw, 1), g.shape[0] / max(fh, 1)]).astype(np.int32)
        mask = np.zeros_like(g)
        cv2.fillConvexPoly(mask, q, 255)
        vals = g[mask > 0]
        if vals.size < 100:
            vals = g.ravel()
    else:
        vals = g.ravel()
    return float(np.median(vals)), float(np.mean(vals >= 250))


def page_level(codes):
    if any(c.startswith("cut_") or c in PROBLEM_TEXT for c in codes):
        return "problem"
    return "check" if codes else "ok"


FAILED_CODES = ("copy_failed", "file_failed", "unreadable", "processing")    # the new photo did not become a page


def keeps_whole(meta):
    """True if this page is uncropped on purpose. Pages from 0.1 do not say: an uncropped page whose edges were
    not found was not a choice, any other uncropped one is left as it is."""
    return meta.get("whole", not meta.get("cropped", True) and "not_found" not in (meta.get("codes") or []))


def cropped_by_hand(meta):
    """True if you chose how this page is cropped: its corners, the whole photo, or the whole open file."""
    return bool(meta.get("manual_quad") or meta.get("whole_file") or keeps_whole(meta))


def code_family(code):
    """"cut_left" and "cut_top" are both "cut"; other codes are their own family."""
    return code.split("_")[0] if code.startswith(("cut_", "edge_")) else code


def piece_rules(codes, settings):
    """The warnings that count for a piece: "loose sheets" relaxes the outline checks, and warnings the user has
    said are fine for this piece are left out."""
    out = list(codes)
    if settings.get("loose_sheets"):
        out = [c for c in out if not c.startswith(("cut_", "edge_")) and c not in ("uneven", "spread_cut")]
    ignore = set(settings.get("ignore") or [])
    if "cut" in ignore:
        ignore.add("spread_cut")
    return [c for c in out if code_family(c) not in ignore]


def advice_for(codes, rot=0):
    """The one most useful sentence for a set of problem codes."""
    if "covered" in codes:                      # a hand in the way is the thing to fix first
        return PROBLEM_TEXT["covered"]
    for c in codes:
        if c in PROBLEM_TEXT:
            return PROBLEM_TEXT[c]
    cut = [c[4:] for c in codes if c.startswith("cut_")]
    if cut:
        return pd.advice(cut, rot) + " and retake"
    edge = [c[5:] for c in codes if c.startswith("edge_")]
    for c in codes:
        if c in CHECK_TEXT:
            return CHECK_TEXT[c]
    return pd.edge_advice(edge, rot) if edge else ""


WAITS = (3, 10, 25)          # seconds before trying again when there is no memory left


class Engine:
    def __init__(self, cfg, phone, events):
        self.cfg, self.phone, self.ev = cfg, phone, events
        self.prefix, self.counter, self.paused, self.editing = "", 1, False, False
        self.running = False
        self.pause_reason, self.pause_page = "", None       # why it paused by itself, and the page it is about
        self.armed, self.capture_now, self.retake, self.last_saved = False, False, None, 0
        self.known, self.prev_thumb = set(), None
        self._flagged, self.flag_lock = {}, threading.Lock()    # n -> {"level", "codes", "advice", "notes"}
        self.stop, self.flash, self._last_bar = False, ("", IDLE, 0.0, ""), None
        self.jobs, self.log_lock = queue.Queue(), threading.Lock()
        self.working = False             # a photo is being processed right now
        self.taking = threading.Lock()   # held for the moment in which a job leaves the queue and "working" is set
        self.on_saved = None
        self.free_memory = lambda: None    # put away what takes a lot of memory and can wait
        self.not_redone = {}               # (piece, page) -> why it could not be cropped again: offered again in "Crop and read again"
        self.live_big = False
        self.retake_pair = None         # the pending retake replaces both halves of a spread: their numbers, first half first
        self.backup_todo = set()        # (prefix, page) whose backup copy failed; retried automatically
        self.backup_lock = threading.Lock()
        self.phone_ok = None            # None = not checked yet
        self.camera_ok = None
        self.live_find = None           # last PageFind from the live view (view orientation)
        self.vf = None                  # auto-detected viewfinder rectangle for this session
        self.capture_lock = threading.Lock()   # one photo at a time (Space pressed twice, loop + button)
        # which page comes next, and which is being retaken: read and changed only with this held, never for long
        self.state = threading.RLock()
        self.shooting, self.dropped = None, False       # the Shot being taken now, and whether its retake was cancelled meanwhile
        self.queued = {}                # (piece, key) -> Shot: photos in the queue or being worked on
        self.shot_in = set()            # the pieces photographed since PageTurner was started
        self._worker = None
        self.failed_shots = 0           # photos in a row that the camera did not take
        self._busy_checks, self._said = set(), {}       # background checks that are running; what has been said already
        self._log_rows = []             # log lines that could be written nowhere yet
        self.live_snap = False          # set by the UI: save the next live picture for a text test
        self._snap_thumb = None
        self.live_light = (None, None)  # (brightness 0-255, share of glare) of the page in the live picture
        # "did the page turn?": the live page compared with how it looked when the last photo was taken
        self.live_thumb = None          # the page in the live picture now (flattened thumbnail)
        self.live_ref, self.live_ref_n = None, 0
        self.live_same = None           # difference from live_ref (as for duplicates: lower = more alike)
        self.notes = NotesStore(cfg, on_error=lambda t: self.info(t, "problem", stay=True))
        self.outlines = {}              # piece -> boxes of its recent trustworthy outlines (see usual_box)
        self.redetect_undo = {}         # piece -> (folder of copies, {page: its state after}) of the last "re-detect all"

    # ------------------------------------------------------------ small helpers
    def info(self, text, level="info", stay=False):
        """stay: a warning that nothing else on the screen says, so it has to be seen."""
        self.ev.put({"type": "info", "text": f"{datetime.now():%H:%M:%S}  {text}", "level": level, "stay": stay})

    def named(self, prefix, n):
        """A page at the start of a message. The activity list opens the right piece from this."""
        return f"Page {n}" if prefix == self.prefix else f"In {prefix}, page {n}"

    def patiently(self, do, waits=None, stop=lambda: False):
        """Do something that takes much memory. If there is none left, make room, wait a moment and try again."""
        for wait in (*(WAITS if waits is None else waits), None):
            try:
                return do()
            except Exception as e:                         # let go of e, and all it holds on to, before waiting
                if wait is None or stop() or self.stop or not short_of_memory(e):
                    raise
            self.free_memory()
            gc.collect()
            until = time.time() + wait
            while time.time() < until and not stop() and not self.stop:
                time.sleep(.1)

    def bar(self, state, text, color, force=False):
        if not force and time.time() < self.flash[2]:
            text, color, state = self.flash[0], self.flash[1], self.flash[3]
        if (state, text, color) != self._last_bar:
            self._last_bar = (state, text, color)
            self.ev.put({"type": "bar", "state": state, "text": text, "color": color})

    def folder(self):
        return Path(self.cfg["base_dir"]) / self.prefix

    def rot(self):
        return int(self.cfg.get("view_rotation", 0) or 0) % 360

    @property
    def flagged(self):
        """A snapshot copy: safe to iterate from the UI thread."""
        with self.flag_lock:
            return dict(self._flagged)

    def _flag(self, n, info=None):
        with self.flag_lock:
            if info:
                self._flagged[n] = info
            else:
                self._flagged.pop(n, None)

    def set_prefix(self, text):
        with self.state:                       # a photo being taken belongs to the piece that was open when it was begun
            self.prefix = piece_name(self.cfg["base_dir"], text)
            self.counter = self.next_free(self.prefix) if self.prefix else 1
            with self.flag_lock:
                self._flagged = {}
            self.retake, self.retake_pair, self.armed, self.last_saved = None, None, False, max(self._numbers(), default=0)
            self.prev_thumb = None
            self.live_ref, self.live_same = None, None
            self.outlines = {}
        self.ev.put({"type": "prefix", "prefix": self.prefix})
        if self.prefix:
            self.cfg["last_prefix"] = text
            recent.opened(self.cfg, self.prefix)
            save_cfg(self.cfg)
            self.info(f"Piece {self.prefix}: next page is {self.counter} (saved in {self.folder()})")
        return self.prefix

    def next_free(self, prefix):
        """The number for the next page of a piece: after its pages, and after the photos that are not saved yet."""
        used = {int(n) for n in numbers(self.cfg["base_dir"], prefix)}
        coming = waiting.of(self.cfg["base_dir"], prefix) + [s for s in list(self.queued.values()) + [self.shooting] if s and s.prefix == prefix]
        return max(used | {int(n) for s in coming for n in s.pages}, default=0) + 1

    def restore_flags(self, flags):
        """Re-load unresolved warnings for the current book (read from the log by the UI on start-up)."""
        with self.flag_lock:
            self._flagged = dict(flags)

    # ------------------------------------------------------------ backup
    def _backup_copy(self, src, prefix, sub=""):
        """Copy one file into the backup folder and check its size. Raises if anything goes wrong."""
        dst_dir = Path(self.cfg["backup_dir"]) / prefix / sub
        with self.backup_lock:
            dst_dir.mkdir(parents=True, exist_ok=True)
            dst = dst_dir / Path(src).name
            shutil.copy2(src, dst)
            if dst.stat().st_size != Path(src).stat().st_size:
                raise OSError("size mismatch")

    def retry_backups(self):
        """Copy pages whose backup failed earlier. A failed backup never changes a page's status."""
        if not self.cfg.get("backup_dir"):
            return
        for prefix, n in sorted(self.backup_todo):
            src = page_path(self.cfg["base_dir"], prefix, n)
            if not src.exists():                           # discarded since: nothing to back up
                self.backup_todo.discard((prefix, n))
                continue
            try:
                self._backup_copy(src, prefix)
            except Exception:
                continue                                   # still failing: try again later, but not to the others' cost
            self.backup_todo.discard((prefix, n))
            self.log(prefix, n, src.name, "", "BACKED_UP", "", "backup retried OK", "yes", "")
            self.info(f"{self.named(prefix, n)}: the backup is now done.", "ok")

    def sync_backup(self):
        """Copy everything that is missing from the backup folder or differs from its copy there. Returns (copied, failed), or None if no backup folder."""
        if not self.cfg.get("backup_dir"):
            return None
        base, bd, copied, failed = Path(self.cfg["base_dir"]), Path(self.cfg["backup_dir"]), 0, 0
        for src, dst in backup.wanted_all(base, bd):
            if backup.same(src, dst, thorough=False):
                continue
            try:
                with self.backup_lock:
                    backup.copy(src, dst, keep_earlier=backup.newer(dst, src))
                copied += 1
            except OSError:
                failed += 1
        log = base / "capture_log.csv"
        if log.exists() and not backup.same(log, bd / log.name):
            backup.copy_soon(self.cfg, log)                    # a copy to go by; it changes with every photo, so it is not counted
        self.backup_todo = {(p, n) for (p, n) in self.backup_todo if not (bd / p / f"{p}_{n:04d}.jpg").exists()}
        return copied, failed

    def _backup_quiet(self, path, prefix, sub=""):
        if not self.cfg.get("backup_dir"):
            return
        try:
            self._backup_copy(path, prefix, sub)
        except Exception as e:
            self.info(f"Backup of {Path(path).name} failed ({e}). 'Back up now' in Settings will retry it.", "check", stay=True)

    # ------------------------------------------------------------ retake / approve / discard
    def spread_pair(self, n):
        """The page numbers of the first and second half if page n came from a split spread, else None."""
        m = load_meta(self.cfg["base_dir"], self.prefix, n)
        if "pages" in m:
            return tuple(m["pages"]) if m["pages"] and len(m["pages"]) == 2 else None
        for s in waiting.of(self.cfg["base_dir"], self.prefix):       # taken, but not saved yet
            if n in s.pages:
                return s.pages if len(s.pages) == 2 else None
        log = Path(self.cfg["base_dir"]) / "capture_log.csv"          # older pages: read the capture log
        if not log.exists():
            return None
        by_phone = {}
        try:
            with open(log, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    if row.get("prefix") == self.prefix and row.get("phone_file") and (k := page_no(row.get("number"))) is not None:
                        by_phone.setdefault(row["phone_file"], set()).add(k)
        except Exception:
            return None
        for pages in by_phone.values():
            if n in pages and len(pages) == 2:
                return tuple(sorted(pages))
        return None

    def request_retake(self, n=None):
        flags = self.flagged
        n = n or (max(flags) if flags else self.last_saved)
        if not n:
            self.info("Nothing to retake yet.")
            return None
        pair = self.spread_pair(n)
        if pair:                                          # a spread is one photo: redo both pages together
            n = min(pair)
        with self.state:
            if self.retake == n:
                self.cancel_retake()
                return None
            self.retake, self.retake_pair = n, pair
            self.armed = ((max(pair) if pair else n) == self.last_saved)
        if self.paused and self.pause_reason:
            self.resume()
        label = f"pages {n} and {max(pair)}" if pair else f"page {n}"
        self.info(f"Next photo replaces {label}" + ("" if self.armed else " - turn back to it first."))
        return n

    def cancel_retake(self):
        with self.state:
            if self.retake:
                self.info(f"Retake of page {self.retake} cancelled.")
                self._forget_retake(self.retake)
            self.retake, self.retake_pair = None, None

    def _forget_retake(self, n):
        """Page n is not to be retaken after all, even if its new photo is being taken at this moment."""
        if self.retake == n:
            self.retake, self.retake_pair = None, None
        if self.shooting and self.shooting.replacing and n in self.shooting.pages:
            self.dropped = True

    def resume(self):
        self.paused, self.pause_reason, self.pause_page, self.failed_shots = False, "", None, 0

    def approve_page(self, n):
        if not self.prefix or not n:
            return False
        if not page_path(self.cfg["base_dir"], self.prefix, n).exists():
            self.info(f"Page {n} has no picture yet, so it cannot be kept. Copy its photo again, retake it or discard it.", "check")
            return False
        self.drop_waiting(n)                               # a retake that was not copied: the page stays as it was
        self._flag(n)
        with self.state:
            self._forget_retake(n)
        if self.paused and self.pause_reason and self.pause_page is not None and (self.pause_page == n or self.pause_page not in self.flagged):
            self.resume()                                  # (not if it paused because of another page)
        if meta_path(self.cfg["base_dir"], self.prefix, n).exists():
            try:
                update_meta(self.cfg["base_dir"], self.prefix, n, approved=True)
            except OSError as e:
                self.info(f"Page {n}: not kept, as {e}. Try again in a moment.", "check")
                return False
        self.log(self.prefix, n, f"{self.prefix}_{n:04d}.jpg", "", "APPROVED", "", "kept by user", "", "")
        self.info(f"Page {n}: kept as it is.", "ok")
        return True

    def discard_page(self, n, notes=True):
        """Move a page to _discarded. Returns the moved path (for undo) or None. notes=False: its notes have been dealt with."""
        if not self.prefix or not n:
            return None
        folder = self.folder()
        final = folder / f"{self.prefix}_{n:04d}.jpg"
        if not final.exists():
            return None
        disc = folder / "_discarded"
        disc.mkdir(exist_ok=True)
        moved = self._aside(disc / f"{final.stem}_discarded.jpg")
        uid = load_meta(self.cfg["base_dir"], self.prefix, n).get("uid")
        replace_file(final, moved)                      # first: if the picture is in use, nothing has changed
        self.drop_waiting(n)
        sidecar = meta_path(self.cfg["base_dir"], self.prefix, n)
        if sidecar.exists():
            replace_file(sidecar, moved.with_suffix(".json"))
        if uid and notes:
            self.notes.discard(self.prefix, uid, self._next_uid(n))
        self._flag(n)
        self._number_freed(n)
        self.log(self.prefix, n, final.name, "", "DISCARDED", "", f"moved to {moved.name}", "", str(moved))
        if notes:
            self.info(f"Page {n} discarded (moved to _discarded).")
        return moved

    def _number_freed(self, n):
        """Page n is gone."""
        with self.state:
            self._forget_retake(n)
            left = self._numbers()
            if int(n) == self.counter - 1 and int(n) not in map(int, left):          # the last photo's number is free again
                self.counter = max(int(n), self.next_free(self.prefix))
            if n == self.last_saved:
                self.last_saved = max(left, default=0)

    @staticmethod
    def _aside(path):
        """A name for a file that is being put aside: with the date and time, and never one that is there already."""
        for i in range(1, 1000):
            p = path.with_name(f"{path.stem}_{datetime.now():%Y%m%d_%H%M%S}{f'_{i}' if i > 1 else ''}{path.suffix}")
            if not p.exists():
                return p
        raise OSError(f"no free name for {path.name}")

    # ------------------------------------------------------------ photos taken but not saved yet (see waiting.py)
    def stuck(self, prefix=None):
        """The photos of a piece that were taken but not saved, and that nothing is being done about."""
        return [s for s in waiting.of(self.cfg["base_dir"], prefix or self.prefix) if (s.prefix, s.key) not in self.queued]

    def copy_again(self, prefix=None, n=None):
        """Copy photos that are not saved yet: of one page, one piece or (neither given) every piece. Returns how many."""
        with self.state:
            left = [s for s in (waiting.of(self.cfg["base_dir"], prefix) if prefix else waiting.everywhere(self.cfg["base_dir"]))
                    if (s.prefix, s.key) not in self.queued and (n is None or n in s.pages)]
            for s in left:
                self._queue(s)
        return len(left)

    def drop_waiting(self, n):
        """Stop waiting for photos of page n that could not be copied. They stay where they are. Returns them, for keep_waiting."""
        out = [s for s in self.stuck() if n in s.pages]
        for s in out:
            waiting.remove(self.cfg["base_dir"], s)
            self.info(f"The photo of page {n} that was not copied is left " + (f"where it is ({s.source})." if s.source else f"on the phone ({s.name})."))
        return out

    def discard_waiting(self, n):
        """Discard a page that has no picture, as its photo could not be copied. Returns what keep_waiting needs to undo it."""
        out = self.drop_waiting(n)
        for k in {k for s in out for k in s.pages} or {n}:
            self._flag(k)
            self._number_freed(k)
        return out

    def keep_waiting(self, shots):
        """Undo discard_waiting."""
        for s in shots:
            waiting.add(self.cfg["base_dir"], s)
        with self.state:
            self.counter = max(self.counter, self.next_free(self.prefix))

    def _queue(self, shot):
        self.queued[(shot.prefix, shot.key)] = shot
        self.jobs.put(shot)

    def add_photos(self, files):
        """Add photos that are on this computer already as new pages, in this order. They are copied: the files themselves are not
        touched. Returns their page numbers."""
        out = []
        with self.state:
            for f in files:
                n, two = self._next_number(), bool(self.cfg.get("split_spread"))
                shot = Shot(self.prefix, n, Path(f).name, False, two, None, self._layout(n, False, two), source=str(f), taken=time.time())
                waiting.add(self.cfg["base_dir"], shot)
                self.counter = max(shot.pages) + 1
                self._queue(shot)
                out += shot.pages
        return out

    def _next_number(self):
        """The next page number, also while a photo is being taken."""
        s = self.shooting
        return max(self.counter, int(max(s.pages)) + 1 if s and s.prefix == self.prefix else 0)

    def _next_uid(self, n):
        """The id of the next page after n, if there is one."""
        later = [k for k in numbers(self.cfg["base_dir"], self.prefix) if k > n]
        return page_uid(self.cfg["base_dir"], self.prefix, min(later)) if later else None

    def in_use(self, n, prefix=None):
        """Whether there is a page n, or for a half of a photo the whole of it (or the other way round)."""
        there = numbers(self.cfg["base_dir"], prefix or self.prefix)
        return n in there or (int(n) in there if isinstance(n, Half) else half(n, 1) in there or half(n, 2) in there)

    def undo_discard(self, n, moved):
        final = self.folder() / f"{self.prefix}_{n:04d}.jpg"
        if self.in_use(n) or not Path(moved).exists():
            return False
        replace_file(moved, final)
        kept = Path(moved).with_suffix(".json")
        if kept.exists():
            sidecar = meta_path(self.cfg["base_dir"], self.prefix, n)
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            replace_file(kept, sidecar)
            uid = load_meta(self.cfg["base_dir"], self.prefix, n).get("uid")
            if uid:
                self.notes.restore(self.prefix, uid)
        self.counter = max(self.counter, int(n) + 1)
        self.last_saved = max(self.last_saved, n)
        self.log(self.prefix, n, final.name, "", "RESTORED", "", "discard undone", "", "")
        self.info(f"Page {n} restored.", "ok")
        return True

    # ------------------------------------------------------------ threads
    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()
        self._worker = threading.Thread(target=self.worker, daemon=True)
        self._worker.start()

    def wait_for_page(self, seconds):
        """After stop: let the worker finish the page it is on."""
        if self._worker:
            self._worker.join(seconds)

    def _in_background(self, name, fn):
        """Run a check on a thread of its own, unless the last one has not finished: a phone that does not answer holds it up."""
        with self.state:
            if name in self._busy_checks:
                return
            self._busy_checks.add(name)

        def go():
            try:
                fn()
            except Exception:
                logging.getLogger("pageturner").exception(name)
            finally:
                self._busy_checks.discard(name)
        threading.Thread(target=go, daemon=True, name=name).start()

    def _say_once(self, what, state, text, level="check", stay=True):
        """Say something when it becomes true (state is new), not every time it is looked at."""
        if self._said.get(what) != state:
            self._said[what] = state
            if state:
                self.info(text, level, stay)

    def check_phone(self):
        self._in_background("preflight", self.preflight)

    def preflight(self):
        """Check the phone and camera app. Safe to call again at any time (e.g. after plugging in late)."""
        was = self.phone_ok
        ok = self.phone.connected()
        cam = False
        if ok:
            try:
                if not was:
                    self.phone.stay_awake()
                    self.known = self.phone.list_photos()
                    self.info(f"Phone connected. {len(self.known)} photos already on it are ignored.", "ok")
                cam = self.phone.camera_in_front()
            except PhoneError as e:
                self.info(f"Phone check failed: {e}", "check")
                ok = False
        elif was or was is None:
            self.info("No phone found. Take photos says how to connect it.", "check")
        if ok and not cam and self.camera_ok is not False:
            app = "Pixel Camera" if self.cfg.get("camera_app") == "pixel" else "Open Camera"
            self.info(f"{app} does not seem to be open on the phone.", "check")
        self.phone_ok, self.camera_ok = ok, cam
        self.ev.put({"type": "phone", "connected": ok, "camera": cam, "seen": getattr(self.phone, "seen", "ready" if ok else "none")})
        if ok and not was and (left := self.copy_again()):
            self.info(f"Copying {left} photo(s) that were taken earlier but not saved yet.")
        if was is None and not self.cfg.get("backup_dir"):
            self.info("Tip: choose a backup folder in Settings for a second copy of every page.")

    def _poll_stats(self):
        stats = self.phone.device_stats()
        if stats:
            self.ev.put({"type": "dev_stats", "stats": stats})
            if stats[0] is not None:
                self._say_once("battery", stats[0] // 5 + 1 if stats[0] <= 15 else 0, f"Phone battery low ({stats[0]}%).")
            if stats[2] is not None:
                self._say_once("phone space", stats[2] < 1, f"The phone is nearly full ({stats[2]} GB free). Delete or move some photos, but not those of pages "
                               "that are not saved yet.", "problem")

    def _check_disk(self):
        """Say so before the disk is full, not when a page could not be saved."""
        try:
            base = Path(self.cfg["base_dir"])
            free = shutil.disk_usage(base if base.exists() else base.anchor or ".").free
        except OSError:
            return
        self._say_once("disk", free < LOW_DISK, f"The disk your pages are saved on is nearly full ({free / LOW_DISK:.1f} GB free). Make some room, or choose "
                       "another folder in Settings.", "problem")

    def _viewfinder(self, frame):
        """The 4:3 camera picture inside the phone screen: set in Settings, else found automatically
        (retried every couple of seconds until found), else the screen margins from Settings."""
        vf = self.cfg.get("viewfinder_rect") or self.vf
        if vf:
            return vf
        if time.time() - getattr(self, "_vf_try", 0) > 2.0:
            self._vf_try = time.time()
            self.vf = pd.find_viewfinder(frame)
            if self.vf:
                return self.vf
        return list(self.cfg["motion_crop"])

    def _live(self, frame, detect):
        """Crop the phone screen to the 4:3 camera picture, rotate it like the user sees the page, send it."""
        h, w = frame.shape[:2]
        l, t, r, b = self._viewfinder(frame)
        pic = frame[int(h * t):max(int(h * t) + 2, int(h * (1 - b))), int(w * l):max(int(w * l) + 2, int(w * (1 - r)))]
        rot = self.rot()
        if rot:
            pic = cv2.rotate(pic, {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}[rot])
        full = pic
        side = 900 if self.live_big else 640
        s = side / max(pic.shape[:2])
        pic = cv2.resize(pic, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        ev = {"type": "live", "img": cv2.cvtColor(pic, cv2.COLOR_BGR2RGB)}
        if detect:
            f = pd.find_page(pic, max_side=400)
            self.live_find = f
            self.live_light = live_light(pic, f)
            if self.live_snap:
                self.live_snap = False
                self._save_snap(full)
            self._live_compare(pic, f)
        f = self.live_find
        ev["light"], ev["glare"] = self.live_light
        ev["same"] = self.live_same if not self.retake else None
        ev["same_page"], ev["armed"] = self.live_ref_n, self.armed
        if f is not None and f.found:
            ph, pw = pic.shape[:2]
            fw, fh = f.size
            sx, sy = pw / max(fw, 1), ph / max(fh, 1)
            ev.update(quad=[[float(x * sx / pw), float(y * sy / ph)] for x, y in f.quad],
                      cut=self._live_cut(f), covered=f.covered, confident=f.confident)
        else:
            ev.update(quad=None, cut=[], covered=False, confident=False)
        self.ev.put(ev)

    def _live_cut(self, f):
        """The sides to warn about in the live view (none where this piece's settings say not to)."""
        return [c[4:] for c in piece_rules([f"cut_{s}" for s in f.cut], self.settings())]

    def settings(self, prefix=None):
        prefix = prefix or self.prefix
        return self.notes.settings(prefix) if prefix else {"loose_sheets": False, "crop": "auto", "ignore": []}

    def usual_box(self, prefix):
        """The area pages of a piece usually fill (photo pixels), or None until a few have been seen."""
        seen = self.outlines.get(prefix, [])
        return tuple(float(v) for v in np.median(np.array(seen), axis=0)) if len(seen) >= 3 else None

    def _live_compare(self, pic, f):
        """Compare the page in view with the last page photographed (only the page itself: the desk around it is the
        same in every picture, so including it would make every page look alike)."""
        thumb = None
        if f is not None and f.found and not f.covered:
            try:
                flat, _ = pd.flatten(pic, f, 0.0)
                thumb = make_thumb(cv2.cvtColor(flat, cv2.COLOR_BGR2GRAY))
            except Exception:
                thumb = None
        self.live_thumb = thumb
        ref = self.live_ref
        self.live_same = shifted_diff(thumb, ref) if thumb is not None and ref is not None and \
            self.cfg.get("check_duplicate", True) else None

    def _save_snap(self, pic):
        """Save the live picture (full screen resolution) for a text test, unless it is the same as last time."""
        try:
            thumb = make_thumb(cv2.cvtColor(pic, cv2.COLOR_BGR2GRAY))
            if thumb is not None and self._snap_thumb is not None and thumb_diff(thumb, self._snap_thumb) < 0.6:
                self.ev.put({"type": "live_snap", "path": None})
                return
            self._snap_thumb = thumb
            d = Path(self.cfg["base_dir"]) / "_live"
            d.mkdir(parents=True, exist_ok=True)
            path = d / "live_test.jpg"
            imwrite(path, pic, [cv2.IMWRITE_JPEG_QUALITY, 92])
            self.ev.put({"type": "live_snap", "path": str(path)})
        except Exception:
            self.ev.put({"type": "live_snap", "path": None})

    def live_blocks_shot(self):
        """True when auto mode should wait: the live view clearly shows the page running off the picture."""
        f = self.live_find
        return bool(self.cfg.get("wait_for_whole_page", True) and f is not None and f.found
                    and self._live_cut(f) and 0.06 < f.area_frac < 0.95 and not f.covered)

    def live_unturned(self):
        """True when auto mode should wait: the live view still shows the page just photographed (moved, not turned)."""
        return bool(self.cfg.get("wait_for_turn", True) and not self.retake and self.live_same is not None
                    and similarity(self.live_same) >= int(self.cfg.get("live_same_percent", 60)))

    def loop(self):
        """Watch the phone until the program ends. Whatever goes wrong, it is said and written in the log, and the watching goes on."""
        failed = 0.0
        while not self.stop:
            try:
                self._watch()
            except Exception as e:
                logging.getLogger("pageturner").exception("watching the phone")
                if time.time() - failed > 60:              # not the same line over and over
                    self.info(f"Something went wrong while watching the camera ({type(e).__name__}: {e}). Trying again.", "problem")
                failed = time.time()
                self.bar("stopped", "The camera picture stopped - trying again", ERR, force=True)
                time.sleep(2)

    def _watch(self):
        self.preflight()
        prev, still_since, cooldown_until, last_live, last_stats, last_detect, last_check = None, None, 0.0, 0.0, 0.0, 0.0, time.time()
        blocked_since = None
        before = None                                  # (view, camera picture) just before the last photo: see _turned_meanwhile
        while not self.stop:
            time.sleep(self.cfg["poll_seconds"])
            now = time.time()
            if now - last_stats >= 30.0:
                last_stats = now
                self._in_background("stats", self._poll_stats)
                self._in_background("disk", self._check_disk)
                if self.backup_todo:
                    self._in_background("backup", self.retry_backups)
            # re-check the phone and camera app: often while idle (for the checklist), rarely while capturing
            if now - last_check >= (30.0 if self.running else 5.0) or (not self.phone_ok and now - last_check >= 3.0):
                last_check = now
                self.check_phone()
            detect = now - last_detect >= 0.33
            if detect:
                last_detect = now
            if not self.prefix:
                self.bar("no_book", "Type or pick the piece reference to begin", IDLE)
            if not self.running or self.paused or self.editing:
                prev, still_since, before = None, None, None
                if not self.running or self.paused or self.editing:      # (a press of Space may have started it just now)
                    self.capture_now = False
                if self.running and self.editing:
                    self.bar("editing", "Editing the piece reference", IDLE)
                elif self.running and self.paused:
                    self.bar("paused_problem" if self.pause_reason else "paused",
                             f"Paused: {self.pause_reason}" if self.pause_reason else "Paused", RETAKE if self.pause_reason else IDLE)
                elif self.prefix:
                    self.bar("idle", "Ready - press Start capturing", IDLE)
                if now - last_live >= 0.5 and self.phone_ok:
                    last_live = now
                    try:
                        self._live(self.phone.screen(), detect)
                    except PhoneError:
                        pass
                continue
            try:
                frame = self.phone.screen()
            except PhoneError as e:
                self.bar("phone", "Check the phone - it is not answering", ERR, force=True)
                self._say_once("screen", str(e), str(e), "problem", stay=False)            # the banner says it
                self.phone_ok = False
                time.sleep(1.5); prev = None; continue
            self._said["screen"] = None
            now = time.time()
            self._live(frame, detect)
            if self.cfg.get("manual_mode"):
                if self.retake:
                    self.bar("retake", f"Retaking page {self.retake} - press Space to take it (R cancels)", RETAKE)
                else:
                    self.bar("manual", f"Press Space to take page {self.counter}", SAVED)
                if self.capture_now:
                    self.capture_now = False
                    self.capture()
                time.sleep(0.15)
                continue
            where = tuple(self.cfg.get("viewfinder_rect") or self.vf or self.cfg["motion_crop"])
            g = small_gray(frame, where)
            if g.mean() < 3:
                self.bar("screen_off", "The phone screen is off - wake it up", ERR, force=True); prev = None; continue
            m = self._moved(prev, g) if prev is not None else 0.0
            prev = g
            self.ev.put({"type": "motion", "value": m})
            if now < cooldown_until:
                still_since = None
            elif m > self.cfg["motion_threshold"]:
                self.armed, still_since, before = True, None, None
            elif m < self.cfg["still_threshold"]:
                still_since = still_since or now
            else:
                still_since = None
            if before and still_since and now - still_since >= .5:         # settled, and the live picture has been looked at since
                if before[1] == where and self._turned_meanwhile(before[0], g):
                    self.armed = True
                before = None
            cut_block = self.armed and still_since and self.live_blocks_shot()
            same_block = self.armed and still_since and not cut_block and self.live_unturned()
            blocked = cut_block or same_block
            if blocked:
                blocked_since = blocked_since or now
            else:
                blocked_since = None
            # shown in the banner: how long until the photo is taken anyway
            left = f"taking it anyway in {max(1, math.ceil(HOLD_SECONDS - (now - blocked_since)))} s" if blocked else ""
            if self.retake:
                self.bar("retake", f"Retaking page {self.retake} - put it back under the camera", RETAKE)
            elif cut_block:
                f = self.live_find
                self.bar("cut_live", f"{pd.advice(self._live_cut(f))} - {left}", WAIT)
            elif same_block:
                self.bar("same_live", f"Still page {self.live_ref_n} - turn the page ({left})", WAIT)
            elif not self.armed:
                self.bar("turn", "Turn to the first page" if self.last_saved == 0 else f"Page {self.last_saved} saved - turn the page", SAVED)
            elif still_since:
                self.bar("hold", "Hold still...", WAIT)
            else:
                self.bar("waiting", "Waiting for the page to settle", WAIT)
            ready = self.armed and still_since and now - still_since >= self.cfg["still_seconds"] and now >= cooldown_until
            if ready and blocked and now - blocked_since < HOLD_SECONDS:     # wait for the page to be moved
                ready = False
            if self.capture_now or ready:
                self.capture_now = False
                if self.capture():
                    before = (g, where)
                else:
                    self.armed = True
                prev, still_since, cooldown_until = None, None, time.time() + self.cfg["cooldown"]

    @staticmethod
    def _moved(a, b):
        """How much changed between two small pictures of the camera's view."""
        diff = cv2.absdiff(a, b)
        diff[diff < 8] = 0
        return float(np.mean(diff))

    def _turned_meanwhile(self, before, now):
        """Whether the page was turned while its photo was being taken, when nothing was watching: without this the new page would
        be waited for, and missed. Taking a page twice does no harm (it is shown as a duplicate), leaving one out does."""
        alike = self.live_same is not None and similarity(self.live_same) >= int(self.cfg.get("live_same_percent", 60))
        return not alike and self._moved(before, now) > self.cfg["motion_threshold"]

    def capture(self):
        """Take one photo and queue it. Returns False if it failed, or if a photo is already being taken."""
        if not self.capture_lock.acquire(blocking=False):
            return False
        try:
            return self._capture()
        finally:
            self.capture_lock.release()

    def _next_shot(self):
        """What the next photo is of. It is settled before the photo is taken: that takes seconds, and by then you may have opened another
        piece, or asked for another page to be retaken."""
        n, base = self.retake or self._next_number(), self.cfg["base_dir"]
        if self.retake is None:                            # a new page follows the layout setting
            two = bool(self.cfg.get("split_spread"))
            return Shot(self.prefix, n, "", False, two, None, self._layout(n, False, two))
        # a retake redoes the page the way it was taken (one page, or both halves of a spread), whatever the setting is now
        pair, axis = self.retake_pair or False, None
        if pair:
            axis = load_meta(base, self.prefix, n).get("axis") or next((s.axis for s in waiting.of(base, self.prefix) if n in s.pages), None)
        return Shot(self.prefix, n, "", True, pair, axis, self._layout(n, True, pair), latest=(max(pair) if pair else n) == self.last_saved)

    def _capture(self):
        with self.state:
            if not self.prefix:
                return False
            shot = self.shooting = self._next_shot()
            self.dropped = False
        seen = self.live_thumb                  # the page as the live view showed it when the shot was taken
        self.bar("capturing", f"Taking page {shot.n} - hold still", CAPT, force=True)
        try:
            name = self.phone.shoot_and_wait(self.known)
        except PhoneError as e:
            self.shooting = None
            self._shot_failed(e)
            return False
        except BaseException:
            self.shooting = None
            raise
        self.failed_shots = 0
        self.shot_in.add(shot.prefix)
        with self.state:
            self.shooting, shot = None, shot._replace(name=name, taken=time.time())
            self.armed = False
            if self.dropped:
                self.info(f"Page {shot.n} is left as it was: its retake was cancelled while the photo was being taken ({name}, on the phone).")
                return True
            try:
                waiting.add(self.cfg["base_dir"], shot)
            except OSError as e:
                self.info(f"Page {shot.n} could not be noted down as taken ({e}). Wait until it is saved before closing PageTurner.", "check")
            if shot.prefix == self.prefix:
                self._taken(shot, seen)
            self._queue(shot)
        return True

    def _taken(self, shot, seen):
        """A photo has been taken for the open piece: what comes next?"""
        end = max(shot.pages)
        if not shot.replacing:
            self.counter = max(self.counter, end + 1)
        elif self.retake == shot.n:                        # (another page may have been asked for meanwhile)
            self.retake, self.retake_pair = None, None
        self.last_saved = max(self.last_saved, end) if shot.replacing else end       # a retake of an old page must not move "last" back
        if shot.latest:
            self.live_ref, self.live_ref_n, self.live_same = seen, end, None

    def _shot_failed(self, e):
        self.failed_shots += 1
        self.bar("shutter_failed", "The camera did not take the photo", ERR, force=True)
        self.info(f"No photo was taken: {e}. Check the camera app is open, unlocked and in front.", "problem")
        if self.failed_shots >= FAILED_SHOTS and self.running and not self.cfg.get("manual_mode"):     # not for ever: each try may make a noise
            self.failed_shots, self.paused, self.pause_page = 0, True, None
            self.pause_reason = "the camera is not taking photos. Check the phone, then press Resume"
        time.sleep(2)

    def try_shutter(self):
        """Take a photo that is not added to the piece. Returns its name, or None if a photo is being taken already."""
        if not self.capture_lock.acquire(blocking=False):
            return None
        try:
            return self.phone.shoot_and_wait(self.known)
        finally:
            self.capture_lock.release()

    def _layout(self, n, replacing, splitting):
        """What was chosen for a photo that is not split now: "auto" (split it if it turns out to hold two pages), "one" (it is one
        page, whatever it looks like) or None (nothing: ask if it looks like two)."""
        if splitting:
            return None
        if replacing:
            return "one" if load_meta(self.cfg["base_dir"], self.prefix, n).get("one_page") else None
        if self.cfg.get("two_pages") != "auto":
            return None
        return "auto" if self.cfg.get("layout_auto", True) else "one"

    def worker(self):
        while not self.stop:
            try:
                idle = not self.do_next()
            except Exception:                              # whatever it is, the photos after it must still be saved
                logging.getLogger("pageturner").exception("working on a photo")
                idle = True
            if idle:
                time.sleep(0.05)

    def busy(self):
        """How many photos are being taken, copied or worked on."""
        return len(self.queued) + bool(self.shooting) or int(self.working or not self.jobs.empty())

    def do_next(self):
        """Do the next job in the queue, if there is one."""
        with self.taking:
            try:
                job = self.jobs.get_nowait()
            except queue.Empty:
                return False
            due, tries = 0, 0
            if job[0] == "__later__":                      # there was no memory for it: new photos go first
                due, tries, job = job[1:]
                if time.time() < due:
                    self.jobs.put(("__later__", due, tries, job))
                    return False
            self.working = True
        special = {"__recrop__": self._do_recrop, "__tidy__": self._do_tidy, "__uncrop__": self._do_uncrop, "__split__": self._do_split, "__join__": self._do_join,
                   "__renamed__": self._rename_backup}
        try:
            (special[job[0]](*job[1:]) if job[0] in special else self.finish(*job))
        except Exception as e:
            if job[0] == "__renamed__":
                self.info(f"Page {job[2]} could not be given its new number in the backup folder ({e}). 'Back up now' in Settings puts it right.", "check", stay=True)
            elif job[0] == "__tidy__" and short_of_memory(e) and tries < len(WAITS):
                self.free_memory()
                self.jobs.put(("__later__", time.time() + WAITS[tries], tries + 1, job))
            elif job[0] in special:
                split = job[0] in ("__split__", "__join__")
                self.info(f"In {job[1]}, page {job[2]}: could not redo the {'split' if split else 'crop'}, as {in_words(e)}. The page is unchanged."
                          + ("" if split else " To try again: settings menu, Crop and read again."), "problem")
                if not split:
                    self.not_redone[(job[1], job[2])] = in_words(e)
                if job[0] in ("__tidy__", "__uncrop__"):
                    self._as_it_was(job[1], job[2])
            else:
                logging.getLogger("pageturner").exception("saving a page")
                self._not_saved(Shot(*job), "processing", str(e) or type(e).__name__, "ERROR")
        finally:
            self.working = False
        return True

    # ------------------------------------------------------------ processing one photo
    def _report(self, prefix, n, codes, notes, path, original, tidied=False):
        """tidied: the page was there already and has only been cropped better, so it does not stop the capture."""
        settings = self.settings(prefix)
        raw, codes = codes, piece_rules(codes, settings)
        if set(raw) & set(FAILED_CODES) and meta_path(self.cfg["base_dir"], prefix, n).exists():
            try:
                update_meta(self.cfg["base_dir"], prefix, n, approved=False)
            except OSError as e:                           # the warning is still shown; only "kept" could not be taken back
                self.info(f"{self.named(prefix, n)}: {e}.", "check")
        level = page_level(codes)
        adv = advice_for(codes, self.rot())
        if prefix != self.prefix:                          # the piece was closed meanwhile, or every piece is being cropped again
            pass
        elif level == "ok":
            self._flag(n)
        elif not tidied or n in self.flagged:
            self._flag(n, {"level": level, "codes": codes, "advice": adv, "notes": notes})
            if not tidied and (level == "problem" and self.cfg.get("pause_on_problem", True) or
                               level == "check" and self.cfg.get("pause_on_warning", False) and not settings.get("loose_sheets")):
                if self.running and not self.cfg.get("manual_mode"):
                    self.paused, self.pause_page = True, n
                    self.pause_reason = f"page {n} - {adv.split(' - ')[0].lower()}"
        self.ev.put({"type": "page", "prefix": prefix, "n": n, "level": level, "codes": codes, "raw_codes": raw, "advice": adv,
                     "notes": notes, "path": str(path) if path else None, "original": str(original) if original else None,
                     "tidied": tidied})

    def _keep_original(self, raw_tmp, folder, prefix, n, splitting):
        sub = "_spreads" if splitting else "_originals"
        d = folder / sub
        d.mkdir(exist_ok=True)
        stem = f"{prefix}_{int(n):04d}_spread" if splitting else f"{prefix}_{int(n):04d}"
        orig = d / f"{stem}.jpg"
        if orig.exists():
            old = folder / "_replaced"
            old.mkdir(exist_ok=True)
            replace_file(orig, self._aside(old / f"{stem}_original.jpg"))
        replace_file(raw_tmp, orig)
        self._backup_quiet(orig, prefix, sub)
        return orig

    def finish(self, *shot):
        """Copy a photo from the phone and make its page or pages of it. shot: see waiting.Shot."""
        shot = Shot(*shot)
        try:
            self._finish(shot)
        finally:
            self.queued.pop((shot.prefix, shot.key), None)

    def _finish(self, shot):
        base = self.cfg["base_dir"]
        if shot.late and not waiting.there(base, shot):    # retaken or discarded meanwhile
            return
        if shot.late and load_meta(base, shot.prefix, shot.n).get("phone_file") == shot.name:       # saved, and then PageTurner was stopped
            waiting.remove(base, shot)
            return
        shot = self._own_number(shot)
        prefix, n = shot.prefix, shot.n
        folder = Path(base) / prefix
        folder.mkdir(parents=True, exist_ok=True)
        raw_tmp, err = folder / f"{prefix}_{n:04d}.raw.jpg", ""
        for i in range(3):
            try:
                self._fetch(shot, raw_tmp); err = ""; break
            except (PhoneError, OSError) as e:
                err = str(e)
                if i < 2:
                    time.sleep(1)
        if err:
            raw_tmp.unlink(missing_ok=True)
            self._not_saved(shot, "file_failed" if shot.source else "copy_failed", err, "PULL_FAILED")
            return
        img = load_upright(raw_tmp)
        if img is None:                                    # put aside: the photo a retake was to replace stays in use
            bad = self._aside(folder / f"{prefix}_{int(n):04d}_unreadable.jpg")
            replace_file(raw_tmp, bad)
            self._not_saved(shot, "unreadable", f"the photo cannot be opened (a copy is in {bad.name})", "ERROR")
            return
        orig = self._keep_original(raw_tmp, folder, prefix, n, shot.splitting)
        self.process(prefix, n, orig, shot.name, shot.replacing, shot.splitting, axis=shot.axis, layout=shot.layout, img=img,
                     latest=shot.latest and not shot.late)
        waiting.remove(base, shot)
        for s in waiting.of(base, prefix):                 # an earlier photo of the same page that was never copied
            if s.taken < shot.taken and set(s.pages) <= set(shot.pages):
                waiting.remove(base, s)

    def _own_number(self, shot):
        """A photo never takes the place of a page unless it was meant to: if its number is in use by now, it gets the next one."""
        base = self.cfg["base_dir"]
        there = numbers(base, shot.prefix)
        if not any(self.in_use(k, shot.prefix) and not (shot.replacing and k in there) for k in shot.pages):
            return shot
        with self.state:
            n = max(self.next_free(shot.prefix), self._next_number() if shot.prefix == self.prefix else 0)
            new = shot._replace(n=n, replacing=False, splitting=len(shot.pages) == 2)
            waiting.remove(base, shot)
            waiting.add(base, new)
            if shot.prefix == self.prefix:
                self.counter = max(new.pages) + 1
        self.info(f"There is another page {shot.n} by now, so this photo becomes page {n}.", "check")
        return new

    def _fetch(self, shot, dest):
        """Copy a photo to dest, a .jpg, and make sure that it is on the disk before it is taken to be safe."""
        if not shot.source:
            self.phone.pull(shot.name, dest)
        elif Path(shot.source).suffix.lower() in (".jpg", ".jpeg"):
            shutil.copyfile(shot.source, dest)
        else:
            img = load_upright(shot.source)
            if img is None:
                raise OSError(f"{shot.source} cannot be opened")
            imwrite(dest, img, [cv2.IMWRITE_JPEG_QUALITY, 97])
        with open(dest, "rb+") as f:
            os.fsync(f.fileno())

    def _not_saved(self, shot, code, err, verdict):
        """A photo has not become a page. It is remembered (see waiting.py), so that it can be copied again."""
        prefix, n = shot.prefix, shot.n
        try:
            waiting.add(self.cfg["base_dir"], shot._replace(error=err))
        except OSError:
            pass
        self.info(f"{self.named(prefix, n)} is not saved yet: {err}. " + (
            f"Its photo is {shot.source}." if shot.source else f"Its photo is on the phone as {shot.name}: don't delete it there."), "problem")
        self.log(prefix, n, f"{prefix}_{n:04d}.jpg", shot.name, verdict, "", err, "", "")
        self._report(prefix, n, [code], err, None, None)

    def crop_mode(self, prefix, crop=None):
        """How this piece's photos are cropped: "auto" / "file" (never down to one sheet) / "rotate" / "box" / "off"."""
        crop = self.cfg.get("auto_crop", True) if crop is None else crop
        return self.settings(prefix)["crop"] if crop else "off"

    def analyse(self, prefix, img, quad=None, crop=None, sheet=None, lines=()):
        """Outline, warnings and flattened picture for one original photo (nothing is saved).
        quad: a hand-adjusted outline; crop=False: use the whole photo. Once the page has been read: sheet: the corners of
        the one sheet to crop to (see sheets.py), lines: both ends of the lines read, on the photo, to make them level."""
        choice = self.crop_mode(prefix, crop)
        mode = "auto" if choice == "file" else choice
        codes, notes = [], []
        size = (img.shape[1], img.shape[0])
        if quad is not None:
            find = pd.PageFind(quad=pd.order_quad(quad), size=size, confident=True)
        else:
            find = pd.find_page(img)
            if self.cfg.get("check_framing", True) and find.found:
                codes += [f"cut_{s}" for s in find.cut] + [f"edge_{s}" for s in find.edge]
            if self.cfg.get("check_obstruction", True) and find.found:
                if find.covered:
                    codes.append("covered")
                elif find.uneven:
                    codes.append("uneven")
                    notes.append(f"outline solidity {find.solidity:.2f}")
            if mode != "off" and not find.found:
                codes.append("not_found")
        src, how = pd.source_quad(find, mode, self.cfg.get("crop_margin", 0.015), self.usual_box(prefix), quad is not None)
        if sheet is not None and choice == "auto" and quad is None:
            sheet = pd.order_quad(np.float32(sheet))
            src, how = pd.clip_quad(pd.expand_quad(sheet, self.cfg.get("crop_margin", 0.015)), size), "sheet"
            codes = [c for c in codes if c == "covered" or c.startswith("cut_") and self._leaves(sheet, size, c[4:])]
            notes = []
            find = pd.PageFind(quad=sheet, size=size, confident=True)
        flat, turned = img if how == "none" else pd.warp(img, src), 0.0
        if len(lines) and how != "none" and choice != "box" and quad is None and self.cfg.get("straighten", True):
            turned = pd.slope(lines, src)
            if turned:
                src = pd.straighten(src, turned)
                flat = pd.warp(img, src)
        if how == "box" and quad is None:
            notes.append("outline not certain: cropped loosely")
        return {"flat": flat, "find": find, "codes": codes, "notes": notes, "src": src, "how": how, "turned": turned}

    @staticmethod
    def _leaves(quad, size, side):
        """Whether a page with these corners reaches that side of the photo, so that it may go on beyond it."""
        x0, y0, x1, y1 = pd.bounds(quad)
        return {"left": x0, "top": y0, "right": size[0] - x1, "bottom": size[1] - y1}[side] < .012 * max(size)

    def process(self, prefix, n, orig, phone_name="", replacing=False, splitting=False, quad=None, crop=None, axis=None,
                only=None, whole_file=False, read=None, layout=None, now=None, at=None, fold=False, img=None, latest=None):
        """Flatten + check + save one original photo as page n (or n and n+1 for a spread; splitting can also be the two numbers).
        layout: see _layout. now: the page's record, to cut its picture as it is now in two, or put it together again.
        at: where to split it (0-1; None = at the fold); fold: that place was chosen by hand.
        quad: a hand-adjusted outline (photo pixels) to use instead of detection. crop=False saves the whole photo.
        only: of a spread, write just these page numbers (the other half has been discarded or replaced).
        whole_file: never crop this page down to one sheet. read: the page has been read, and this is what that says about its
        crop: {"sheet", "lines"} (see analyse). Otherwise the page is marked to be looked at once it has been read.
        img: the photo, if it has been opened already. latest: it is the newest page, which the next one is compared with."""
        folder = Path(self.cfg["base_dir"]) / prefix
        img = load_upright(orig) if img is None else img
        latest = not replacing if latest is None else latest
        if img is None:
            self.info(f"{self.named(prefix, n)}: could not open the photo. The original is kept as {Path(orig).name}.", "problem")
            self._report(prefix, n, ["unreadable"], "image unreadable", None, orig)
            return
        read = dict(read or {})
        again = read.pop("again", False)                 # read before the slope of the lines was noted: look when it is read again
        found = self._as_now(prefix, img, now) if now else self.analyse(prefix, img, quad, crop, **read)
        waits = quad is None and not now and not splitting and (not read or again) and self.crop_mode(prefix, crop) in ("auto", "file", "rotate") and (
            self.cfg.get("straighten", True) or self.cfg.get("crop_sheet") and sheets.installed(self.cfg))
        flat, find, codes, notes = found["flat"], found["find"], found["codes"], found["notes"]
        if quad is None and not read and not now and find.found and find.confident and not find.weak:    # any size: the usual one may change
            self.outlines[prefix] = (self.outlines.get(prefix, []) + [pd.bounds(find.quad)])[-9:]
        g = work_gray(flat)
        thumb = make_thumb(g)
        if latest and quad is None and crop is not False and phone_name is not None:
            dup, d = (False, 0) if replacing else is_duplicate(thumb, self.prev_thumb, self.cfg)
            if dup:
                codes.append("duplicate")
                notes.append(f"duplicate diff {d:.2f}")
            self.prev_thumb = thumb
        if splitting:
            axis = axis or self.cfg.get("spread_axis", "lr")
            pair = tuple(splitting) if isinstance(splitting, (tuple, list)) else (n, n + 1)
            if at is None and not phone_name:             # a fold set by hand stays where it is on the photo
                was = load_meta(self.cfg["base_dir"], prefix, pair[0]).get("fold")
                if was:
                    fold, at = True, geometry.to_page(*was, geometry.make_geom((img.shape[1], img.shape[0]), found["src"],
                                                                               (flat.shape[1], flat.shape[0])))[axis == "tb"]
                    at = min(.9, max(.1, at))
            a, b, at = pd.split_spread(flat, axis, self.cfg.get("spread_overlap", 0.03), at)
            pieces = [(pair[0], a, "first"), (pair[1], b, "second")]
        else:
            at, pieces, pair = None, [(n, flat, None)], None
        quad_list = find.quad.tolist() if find.found else None
        size, src = (img.shape[1], img.shape[0]), found["src"]
        if found["how"] == "none":
            src = pd.box_quad(0, 0, *size)
        flat_size = (flat.shape[1], flat.shape[0])
        boxes = pd.split_boxes(flat_size, axis, self.cfg.get("spread_overlap", 0.03), at) if splitting else (None, None)
        middle = (at, .5) if axis == "lr" else (.5, at)
        fold = list(geometry.to_original(*middle, geometry.make_geom(size, src, flat_size))) if splitting and fold else None
        hand, whole = (bool(now.get("manual_quad")), keeps_whole(now)) if now else (quad is not None, crop is False)
        for page_n, im, side in pieces:
            if only is not None and page_n not in only:
                continue
            old_meta = before = read_meta(self.cfg["base_dir"], prefix, page_n)     # first: without it nothing is replaced
            if now and page_n != n:                        # a new page, turned and shown as the one it was part of
                old_meta = {k: now.get(k) for k in ("rotation", "rotation_set", "adjust", "verdicts", "auto_split", "hand_quad", "whole_file")}
            final = folder / f"{prefix}_{page_n:04d}.jpg"
            replaced = self._put_picture(im, final, keep=self.original_of(page_n, before, prefix) is None)
            pcodes, pnotes = self._codes_of_half(codes, side, axis or "lr") if side else list(codes), list(notes)
            sh = sharpness(work_gray(im))
            if self.cfg.get("check_blur", True) and sh < self.cfg["min_sharpness"]:
                pcodes.append("blurry")
                pnotes.append(f"sharpness {sh:.0f} (needs {self.cfg['min_sharpness']:.0f})")
            same_page = replacing or not phone_name            # a retake or re-crop keeps the page's id
            uid = old_meta.get("uid") if same_page else None
            if uid and phone_name:
                try:
                    self.notes.mark_retaken(prefix, uid)
                except OSError as e:                           # the photo matters more
                    self.info(f"{self.named(prefix, page_n)} was retaken: check that its pins still line up ({e}).", "check")
            colour = cv2.cvtColor(cv2.resize(im, (64, 64), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2LAB)
            save_meta(self.cfg["base_dir"], prefix, page_n, {
                "original": str(Path(orig).relative_to(folder)) if Path(orig).is_relative_to(folder) else str(orig),
                "phone_file": phone_name or old_meta.get("phone_file"), "uid": uid or new_uid(), "colour": [int(v) for v in np.median(colour.reshape(-1, 3), axis=0)],
                "geom": geometry.make_geom(size, src, flat_size, boxes[0 if side != "second" else 1]),
                "quad": quad_list, "cropped": found["how"] != "none", "manual_quad": hand,
                # corners set by hand, kept while the whole photo is shown so that cropping again brings them back
                "hand_quad": (old_meta.get("quad") if old_meta.get("manual_quad") else old_meta.get("hand_quad"))
                if whole and not phone_name else None,
                "uncropped": not phone_name and bool(old_meta.get("uncropped")),       # see uncrop
                "side": side, "split_at": at, "how": found["how"], "turned": found["turned"], "tidy": "wait" if waits else None,
                "whole_file": bool(whole_file or (now or crop is False) and old_meta.get("whole_file")), "whole": whole,
                "pages": list(pair) if pair else None, "axis": axis if splitting else None, "fold": fold,
                # one_page: you have said that it is one page; auto_split: split it if it looks like two
                "one_page": layout == "one" or not phone_name and bool(old_meta.get("one_page")),
                "auto_split": layout == "auto" or not phone_name and bool(old_meta.get("auto_split")),
                "made": (now or {}).get("made", 1) if now else pd.VERSION,
                "looked": bool((now or {}).get("looked")) if now else bool(self.cfg.get("crop_sheet") and sheets.installed(self.cfg)),
                # a recrop (no phone photo) keeps the page's rotation; a new photo starts fresh
                "rotation": old_meta.get("rotation", "none") if not phone_name else "none",
                "rotation_set": bool(old_meta.get("rotation_set")) if not phone_name else False,
                "adjust": old_meta.get("adjust") if not phone_name else None,     # brightness / contrast from Review
                "verdicts": old_meta.get("verdicts") if same_page else None,       # accepted / removed matches
                "text_final": bool(old_meta.get("text_final")) and not phone_name,   # you have finished with its text: not a new photo's
                "codes": pcodes, "approved": bool(old_meta.get("approved")) if phone_name is None else False,
                "sharpness": round(sh, 1)})
            self._backup_quiet(meta_path(self.cfg["base_dir"], prefix, page_n), prefix, "_meta")
            backup = "not configured"
            if self.cfg.get("backup_dir"):
                try:
                    self._backup_copy(final, prefix)
                    backup = "yes"
                except Exception as e:
                    backup = f"FAILED: {e}"
                    self.backup_todo.add((prefix, page_n))
                    self.info(f"{self.named(prefix, page_n)}: the backup failed ({e}). The photo is saved here and the copy will be retried.", "check", stay=True)
            self.not_redone.pop((prefix, page_n), None)
            level = page_level(pcodes)
            all_notes = "; ".join([advice_for(pcodes)] + pnotes if pcodes else pnotes)
            verdict = {"ok": "OK", "check": "CHECK", "problem": "RETAKE"}[level]
            if phone_name:
                self.log(prefix, page_n, final.name, phone_name, verdict, f"{sh:.0f}", all_notes, backup, replaced)
            self._report(prefix, page_n, pcodes, all_notes, final, orig, tidied=bool(read or now))
            if self.on_saved:
                self.on_saved(prefix, page_n, final, level, pcodes)

    def _put_picture(self, img, final, keep=True):
        """Save a page's picture. keep: the one that is there already cannot be made again (it has no original photo), so it is
        moved to _replaced: returns where, or ""."""
        tmp, replaced = final.with_name(f"{final.stem}.part.jpg"), ""
        imwrite(tmp, img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if keep and final.exists():
            old = final.parent / "_replaced"
            old.mkdir(exist_ok=True)
            replaced = self._aside(old / final.name)
            replace_file(final, replaced)
        replace_file(tmp, final)
        return replaced

    @staticmethod
    def _codes_of_half(codes, side, axis):
        """The warnings of one page of a photo of two: only the edges that this half touches count."""
        mine = {"first": ("left", "top", "bottom") if axis == "lr" else ("top", "left", "right"),
                "second": ("right", "top", "bottom") if axis == "lr" else ("bottom", "left", "right")}[side]
        out = [c for c in codes if not c.startswith(("cut_", "edge_")) or c.split("_")[1] in mine]
        if any(c.startswith("cut_") for c in codes) and not any(c.startswith("cut_") for c in out):
            out.append("spread_cut")
        return out

    def recrop(self, n, quad=None, crop=True, whole_file=False):
        """Redo page n from its original photo: with a hand-adjusted outline, re-detected (quad None; whole_file: but not
        down to one sheet), or uncropped."""
        base = self.cfg["base_dir"]
        m = load_meta(base, self.prefix, n)
        if not m.get("original"):
            self.info(f"Page {n} has no original photo to work from.", "check")
            return False
        orig = Path(m["original"])
        if not orig.is_absolute():
            orig = Path(base) / self.prefix / orig
        if not orig.exists():
            self.info(f"The original photo for page {n} is missing ({orig.name}).", "check")
            return False
        pair = self._pair(n, m)
        axis = (m.get("axis") or self.cfg.get("spread_axis", "lr")) if pair else None
        only = set(self.made_from_same_photo(self.prefix, n, m))
        self.jobs.put(("__recrop__", self.prefix, min(pair or [n]), orig, quad, crop, axis, only, whole_file, pair))
        return True

    @staticmethod
    def _pair(n, meta):
        """The two pages of the photo of page n, first half first, or None if it is one page."""
        pair = meta.get("pages")
        return pair if pair and n in pair else None

    def made_from_same_photo(self, prefix, n, meta):
        """Page n and, for a spread, its other half - but only those that still exist and come from the same photo
        (a number may since have been discarded and used again)."""
        base, pair = self.cfg["base_dir"], meta.get("pages") or [n]
        if n not in pair:                                # it was being made one page again, which was cut short
            return [n]
        return [k for k in pair if page_path(base, prefix, k).exists()
                and load_meta(base, prefix, k).get("original") == meta.get("original")]

    def _do_recrop(self, prefix, first, orig, quad, crop, axis, only=None, whole_file=False, pair=None):
        # the piece is fixed when the recrop is asked for: switching piece meanwhile must not write into the new one
        self.patiently(lambda: self.process(prefix, first, orig, "", True, pair or axis is not None, quad=quad, crop=crop, axis=axis, only=only,
                                            whole_file=whole_file), WAITS[:2])
        self.log(prefix, first, f"{prefix}_{first:04d}.jpg", "", "RECROPPED", "",
                 "manual outline" if quad is not None else ("uncropped" if not crop else "re-detected"), "", "")

    # ------------------------------------------------------------ two pages in one photo, found out later
    @contextmanager
    def quiet(self):
        """with eng.quiet() as ok: ...  - a page may be given another number in the block if ok: no photo is being taken or worked on, and
        none will be before the block ends."""
        if not self.capture_lock.acquire(blocking=False):
            yield False
            return
        try:
            with self.taking:                            # jobs added in the block are begun after it
                yield not self.working and self.jobs.empty()
        finally:
            self.capture_lock.release()

    def _numbers(self):
        """The page numbers in use, with those of photos that could not be copied from the phone."""
        return numbers(self.cfg["base_dir"], self.prefix) | set(self.flagged)

    def _rename(self, old, new):
        """Give a page another number. Raises OSError, with nothing changed, if it cannot be done just now."""
        prefix = self.prefix
        rename_page.rename(self.cfg["base_dir"], prefix, old, new)
        waiting.renamed(self.cfg["base_dir"], prefix, old, new)

        def now(n):
            return new if n == old else n
        with self.flag_lock:
            self._flagged = {now(n): f for n, f in self._flagged.items()}
        self.retake, self.last_saved, self.live_ref_n = now(self.retake), now(self.last_saved), now(self.live_ref_n)
        self.backup_todo = {(p, now(n) if p == prefix else n) for p, n in self.backup_todo}
        if self.cfg.get("backup_dir"):
            self.jobs.put(("__renamed__", prefix, old, new))

    def _rename_backup(self, prefix, old, new):
        """The same in the backup folder, so that no copy is left there under the old number."""
        with self.backup_lock:
            if page_path(self.cfg["backup_dir"], prefix, old).exists():
                rename_page.rename(self.cfg["backup_dir"], prefix, old, new, over=True)

    def split_pages(self, wanted):
        """Split photos saved as one page into two: page 3 becomes 3_1 and 3_2, and no other page changes its number. Only within quiet().
        wanted: {n: {"axis": "lr"/"tb", "at": 0-1 or None, "second_first": the second half comes first, "by_hand"}}.
        Returns {n: (page, page)}. The splitting itself is done by the worker."""
        out, wrong = {}, None
        for n, how in sorted(wanted.items()):
            a, b = half(n, 1), half(n, 2)
            try:
                if n != a:                               # (it is, if an earlier split was cut short)
                    self._rename(n, a)
            except OSError as e:
                wrong = e
                self.info(f"Page {n} was not split: {e}. Try again in a moment.", "check")
                continue
            out[n] = (a, b)
            self.jobs.put(("__split__", self.prefix, a, (b, a) if how.get("second_first") else (a, b), how["axis"], how.get("at"),
                           bool(how.get("by_hand"))))
            if self.retake == a:
                self.retake_pair = (a, b)
            if self.last_saved == a:
                self.last_saved = b
            for k in (a, b):
                self.log(self.prefix, k, f"{self.prefix}_{k:04d}.jpg", "", "SPLIT", "", f"split from page {n}", "", "")
        if wrong and not out:
            raise wrong
        return out

    def can_split(self, n, meta=None):
        """Whether page n is a whole photo that can be split."""
        meta = load_meta(self.cfg["base_dir"], self.prefix, n) if meta is None else meta
        return not meta.get("pages") and self.original_of(n, meta) is not None

    def _do_split(self, prefix, n, pair, axis, at, by_hand):
        m = read_meta(self.cfg["base_dir"], prefix, n)
        orig = self.original_of(n, m, prefix)
        if m.get("pages") or orig is None:
            raise OSError("its photo as taken is missing" if orig is None else "it is split already")
        self.process(prefix, n, orig, "", True, pair, axis=axis, at=at, fold=by_hand, now=m)
        self._share_pins(prefix, n, pair[0] if pair[1] == n else pair[1])

    def _share_pins(self, prefix, n, other):
        """Pins that are on the other half now belong to that page."""
        base = self.cfg["base_dir"]
        a, b = (load_meta(base, prefix, k) for k in (n, other))
        on = lambda pin, m: all(0 <= v <= 1 for v in geometry.to_page(pin["x"], pin["y"], m["geom"]))
        self.notes.move_pins(prefix, a.get("uid"), b.get("uid"), n, other, lambda pin: not on(pin, a) and on(pin, b))

    def halves(self, n):
        """The pages made from the same photo as page n, in order."""
        return sorted(self.made_from_same_photo(self.prefix, n, load_meta(self.cfg["base_dir"], self.prefix, n)))

    def join_pages(self, n):
        """Make the two halves of a photo one page again: 3_1 and 3_2 become 3. (Of pages 3 and 4, taken as two, 4 is then free.) Only
        within quiet(). Notes, tags and pins of both are kept. Returns (the first half's number, the page's number now, the number
        that has gone or None)."""
        base, prefix = self.cfg["base_dir"], self.prefix
        halves = self.halves(n)
        first, gone = halves[0], halves[1] if len(halves) > 1 else None
        uids = [page_uid(base, prefix, k) for k in halves]
        if None in uids:
            raise OSError("a page cannot be read just now")
        whole = int(first)
        if first != whole:
            self._rename(first, whole)
        try:
            if gone and not self.discard_page(gone, notes=False):
                raise OSError(f"page {gone} is not there")
        except OSError:
            if first != whole:
                self._rename(whole, first)
            raise
        if self.retake == whole:
            self.retake_pair = None
        if gone:
            self.notes.join(prefix, uids[1], uids[0], whole)
        self.jobs.put(("__join__", prefix, whole))
        self.log(prefix, whole, f"{prefix}_{whole:04d}.jpg", "", "JOINED", "", "one page again", "", "")
        return first, whole, gone

    def _do_join(self, prefix, n):
        m = read_meta(self.cfg["base_dir"], prefix, n)
        orig = self.original_of(n, m, prefix)
        if orig is None:
            raise OSError("its photo as taken is missing")
        self.process(prefix, n, orig, "", True, False, now=m, layout="one")

    def _as_now(self, prefix, img, meta):
        """Like analyse, but with the corners the page has now."""
        size = (img.shape[1], img.shape[0])
        geom = geometry.from_meta(meta, size, self.cfg.get("crop_margin", 0.015), self.cfg.get("spread_overlap", 0.03))
        how = meta.get("how") or ("warp" if meta.get("cropped") else "none")
        quad = meta.get("quad")
        found = self.analyse(prefix, img, quad if meta.get("manual_quad") else None, False if keeps_whole(meta) else None,
                             quad if how == "sheet" else None)
        src = np.float32(geom["src"])
        find = pd.PageFind(quad=np.float32(quad), size=size, confident=True) if quad else pd.PageFind(size=size)
        return {**found, "find": find, "src": src, "how": how, "flat": img if how == "none" else pd.warp(img, src),
                "turned": meta.get("turned") or 0.0}

    # ------------------------------------------------------------ a better crop once the page has been read
    def to_tidy(self, prefix, n):
        """What the text reader needs to look for the one sheet to crop to on a page it is about to read (see ocr._tidy), or
        None if it need not."""
        m = load_meta(self.cfg["base_dir"], prefix, n)
        orig = self.original_of(n, m, prefix) if m.get("tidy") == "wait" else None
        if orig is None or m.get("how") == "sheet" or not self.to_sheet(prefix, m) or not sheets.installed(self.cfg):
            return None
        return {"original": str(orig), "geom": m["geom"], "cfg": {"deep_read_dir": self.cfg.get("deep_read_dir")}}

    def to_sheet(self, prefix, meta):
        """Whether this page may be cropped to one sheet of the open file."""
        return bool(self.cfg.get("crop_sheet")) and not meta.get("whole_file") and self.settings(prefix)["crop"] == "auto"

    @staticmethod
    def _lines(text, geom):
        """The lines of a page's text on its original photo: [(x0, y0, x1, y1)]."""
        return [(*geometry.to_original(x0, y0, geom), *geometry.to_original(x1, y1, geom)) for x0, y0, x1, y1 in text.get("slopes") or []]

    def tidy(self, prefix, n, text, sheet=None):
        """The page has been read. text: the fast reader's result; sheet: the corners to crop to, if ocr._tidy found them.
        Returns True if the page is now being cropped again (and so will be read again)."""
        m = load_meta(self.cfg["base_dir"], prefix, n)
        if m.get("tidy") != "wait":                      # changed by hand meanwhile
            return False
        lines = self._lines(text, m["geom"]) if self.cfg.get("straighten", True) and m.get("how") != "none" else []
        if sheet is None and not pd.slope(lines, m["geom"]["src"]) or self.original_of(n, m, prefix) is None:
            self._as_redetected(prefix, n, lambda: update_meta(self.cfg["base_dir"], prefix, n, tidy=None))
            return False
        if sheet is None and m.get("how") == "sheet":    # found when the edges were found again; now its lines are made level
            sheet = m["quad"]
        self.jobs.put(("__tidy__", prefix, n, m["original"], {"sheet": sheet, "lines": lines}))
        return True

    def _as_redetected(self, prefix, n, change):
        """Make a change that belongs to the last re-detect, if that is what the page still is, so that it can be undone with it."""
        after = self.redetect_undo.get(prefix, (None, {}))[1]
        mine = n in after and after[n] == self._state(prefix, n)
        change()
        if mine:
            after[n] = self._state(prefix, n)

    def may_uncrop(self, prefix, n):
        """The original photo of a page that PageTurner cropped by itself, for the text reader to look at if it finds no text on the page
        (see ocr.text_outside). None if you chose the crop, it was tried before, or two pages share the photo."""
        m = load_meta(self.cfg["base_dir"], prefix, n)
        if not m.get("cropped") or cropped_by_hand(m) or m.get("uncropped") or m.get("pages") or m.get("side"):
            return None
        return self.original_of(n, m, prefix)

    def uncrop(self, prefix, n):
        """There is text on the photo of this page but none where it was cropped, so the wrong thing was taken for the page (a bright blank
        sheet beside a dark one): use the whole photo. Returns True if that is being done (and the page will be read again)."""
        if self.may_uncrop(prefix, n) is None:           # changed by hand meanwhile
            return False
        self.jobs.put(("__uncrop__", prefix, n, load_meta(self.cfg["base_dir"], prefix, n)["original"]))
        return True

    def _do_uncrop(self, prefix, n, original):
        orig = self.may_uncrop(prefix, n)
        if orig is None or load_meta(self.cfg["base_dir"], prefix, n).get("original") != original:
            return

        def change():
            update_meta(self.cfg["base_dir"], prefix, n, uncropped=True, tidy=None)       # first: it is tried once, whatever happens
            self.process(prefix, n, orig, None, True, crop=False)
        self._as_redetected(prefix, n, change)
        self.log(prefix, n, f"{prefix}_{n:04d}.jpg", "", "RECROPPED", "", "uncropped: no text where it was cropped", "", "")
        self.info(f"{self.named(prefix, n)}: no text where it was cropped, but there is some elsewhere on the photo, so the whole photo is used. "
                  "Use Crop in Check photos to set the edges.", "check")

    def _do_tidy(self, prefix, n, original, read):
        m = load_meta(self.cfg["base_dir"], prefix, n)
        if m.get("tidy") != "wait" or m.get("original") != original:       # retaken, discarded or cropped by hand meanwhile
            return
        self._as_redetected(prefix, n, lambda: self.process(prefix, n, self.original_of(n, m, prefix), None, True, crop=True,
                                                            whole_file=m.get("whole_file"), read=read))

    def _as_it_was(self, prefix, n):
        """The page could not be cropped better: leave it as it is, and don't try for ever. What was read is not kept until a page has
        been cropped better, so it has to be read again."""
        update_meta(self.cfg["base_dir"], prefix, n, tidy=None)
        if self.on_saved:
            self.on_saved(prefix, n, page_path(self.cfg["base_dir"], prefix, n), "ok", [])

    def read_says(self, n, meta, img, text, outliner=None, prefix=None):
        """What an earlier reading of the page says about its crop (for process and analyse), or None. text: the fast reader's
        result. A page cropped to one sheet is found afresh: its text says nothing about the rest of the photo."""
        if not text or not meta.get("original") or meta.get("how") == "sheet" or meta.get("pages") or keeps_whole(meta):
            return None
        geom, prefix = geometry.from_meta(meta, (img.shape[1], img.shape[0])), prefix or self.prefix
        q = None
        if self.to_sheet(prefix, meta):
            now = self.analyse(prefix, img)["src"]                    # what it would be cropped to without this
            q = sheets.find(self.cfg, img, sheets.words_on(text["lines"], geom), now, outliner)
        return {"sheet": q, "lines": self._lines(text, geom), "again": "slopes" not in text}

    # ------------------------------------------------------------ re-detect a whole piece
    def original_of(self, n, meta=None, prefix=None):
        """The original photo of page n (of the current piece unless prefix is given), or None."""
        prefix = prefix or self.prefix
        meta = load_meta(self.cfg["base_dir"], prefix, n) if meta is None else meta
        if not meta.get("original"):
            return None
        orig = Path(meta["original"])
        if not orig.is_absolute():
            orig = Path(self.cfg["base_dir"]) / prefix / orig
        return orig if orig.exists() else None

    def redetect_candidates(self, ns, prefix=None, by_hand=False):
        """The pages that "re-detect all" would redo: those with an original photo and no hand-set corners (by_hand: those too).
        A spread is listed once, by its first page still there."""
        out, seen = [], set()
        for n in sorted(ns):
            m = load_meta(self.cfg["base_dir"], prefix or self.prefix, n)
            if (by_hand or not m.get("manual_quad")) and self.original_of(n, m, prefix) and m["original"] not in seen:
                out.append(n)
                seen.add(m["original"])
        return out

    def _state(self, prefix, n):
        """A fingerprint of a page's picture and settings, to see whether it has changed since."""
        h = hashlib.sha1()
        for f in (page_path(self.cfg["base_dir"], prefix, n), meta_path(self.cfg["base_dir"], prefix, n)):
            h.update(f.read_bytes() if f.exists() else b"-")
        return h.hexdigest()

    def redetect(self, ns, progress=None, text_of=lambda n: None, prefix=None, stop=lambda: False, more=False, by_hand=False):
        """Find the edges again on these pages (see redetect_candidates) of a piece (None: the open one), keeping notes, tags, pins,
        rotation, picture adjustments, match decisions and "kept". The old pages are copied aside so it can be undone while PageTurner is open (for a
        new go over several pieces, call forget_undo first; more: undone together with those before). text_of: what the fast reader read on a page. stop(): whether to leave the rest. by_hand: also replace what you chose by hand
        (see cropped_by_hand). Returns the pages redone."""
        prefix = prefix or self.prefix
        outliner = sheets.Outliner(self.cfg, threads=redo_threads(self.cfg)) if self.cfg.get("crop_sheet") and sheets.installed(self.cfg) else None
        folder = Path(self.cfg["base_dir"]) / prefix
        done, (keep, after) = [], more and self.redetect_undo.get(prefix) or (folder / "_redetect_undo" / f"{datetime.now():%Y%m%d_%H%M%S_%f}", {})
        self.redetect_undo[prefix] = (keep, after)                 # first: a folder not named here is cleared away (leftovers.py)
        keep.mkdir(parents=True, exist_ok=True)
        for i, n in enumerate(ns, 1):
            if stop():
                break
            m = load_meta(self.cfg["base_dir"], prefix, n)
            orig, pair = self.original_of(n, m, prefix), self._pair(n, m)
            only = self.made_from_same_photo(prefix, n, m)
            try:
                for k in only:
                    for src in (page_path(self.cfg["base_dir"], prefix, k), meta_path(self.cfg["base_dir"], prefix, k)):
                        if src.exists():
                            shutil.copy2(src, keep / src.name)
                axis = (m.get("axis") or self.cfg.get("spread_axis", "lr")) if pair else None

                def crop():
                    img = load_upright(orig)
                    was = {**m, "whole_file": False} if by_hand else m
                    read = self.read_says(n, was, img, text_of(n), outliner, prefix) if img is not None else None
                    self.process(prefix, min(pair or [n]), orig, None, True, pair or False, axis=axis,
                                 crop=False if keeps_whole(m) and not by_hand else None, only=set(only),
                                 whole_file=m.get("whole_file") and not by_hand, read=read)
                self.patiently(crop, stop=stop)
                after.update({k: self._state(prefix, k) for k in only})
                done.append(n)
                self.log(prefix, n, f"{prefix}_{n:04d}.jpg", "", "RECROPPED", "", "re-detected (whole piece)", "", "")
            except Exception as e:
                self.not_redone[(prefix, n)] = in_words(e)
                self.info(f"In {prefix}, page {n} could not be cropped again, as {in_words(e)}. It is unchanged. To try again: settings menu, "
                          "Crop and read again.", "problem")
            if progress:
                progress(i, len(ns))
        return done

    def undo_redetect(self, progress=lambda done, total: None):
        """Put back the pages as they were before the last re-detect, leaving alone any changed since (retaken,
        turned, decided on, discarded...). Returns the pages restored: [(piece, n)]."""
        back, base = [], self.cfg["base_dir"]
        k, total = 0, sum(len(after) for _keep, after in self.redetect_undo.values())
        for prefix, (keep, after) in sorted(self.redetect_undo.items()):
            changed = []
            for n, state in sorted(after.items()):
                k += 1
                progress(k, total)
                old = keep / page_path(base, prefix, n).name
                if not old.exists():
                    continue
                if self._state(prefix, n) != state:
                    changed.append(n)
                    continue
                final = page_path(base, prefix, n)
                shutil.copy2(old, final)
                sidecar = keep / f"{old.stem}.json"
                if sidecar.exists():
                    shutil.copy2(sidecar, meta_path(base, prefix, n))
                    self._backup_quiet(meta_path(base, prefix, n), prefix, "_meta")
                self._backup_quiet(final, prefix)
                back.append((prefix, n))
            if changed:
                self.info(("" if prefix == self.prefix else f"{prefix}: ") + "Left as they are, because they were changed after re-detecting: page(s) "
                          + ", ".join(map(str, changed)) + ".", "check")
        self.forget_undo()
        return back

    def forget_undo(self):
        """The last cropping cannot be undone any more: remove the copies kept for it."""
        gone, self.redetect_undo = self.redetect_undo, {}
        for keep, _after in gone.values():
            shutil.rmtree(keep, ignore_errors=True)
            try:
                keep.parent.rmdir()
            except OSError:                                        # not empty, or not there
                pass

    def log(self, prefix, n, file, phone_name, verdict, sharp, notes, backup, replaced):
        """Add a line to the capture log. A log that is open in Excel cannot be written to: its lines wait in a file beside it, and
        saving pages goes on."""
        path = Path(self.cfg["base_dir"]) / "capture_log.csv"
        side = path.with_name("capture_log_waiting.csv")
        row = [datetime.now().isoformat(timespec="seconds"), prefix, n, file, phone_name, verdict, sharp, notes, backup, replaced]
        with self.log_lock:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "a", newline="", encoding="utf-8") as f:
                    w = csv.writer(f)
                    if f.tell() == 0:
                        w.writerow(LOG_COLS)
                    if side.exists():
                        with open(side, newline="", encoding="utf-8") as g:
                            w.writerows(csv.reader(g))
                    w.writerows(self._log_rows + [row])
                self._log_rows = []
                side.unlink(missing_ok=True)
                self._said["log"] = None
            except OSError as e:
                self._say_once("log", True, f"capture_log.csv cannot be written to just now ({e.strerror or e}). Is it open in Excel? Pages are saved as usual; "
                               "the log is brought up to date once it is closed.")
                self._log_rows.append(row)
                try:
                    with open(side, "a", newline="", encoding="utf-8") as f:
                        csv.writer(f).writerows(self._log_rows)
                    self._log_rows = []
                except OSError:
                    pass
