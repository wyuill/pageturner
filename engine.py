"""The capture engine: watches the phone, fires the shutter, saves, flattens and checks each page.

Runs on two background threads (loop: watch the screen; worker: copy + process photos) and talks to the
UI only through `events` (a queue of plain dicts):

  {"type": "bar", "state": ..., "text": ..., "color": ...}   transient status (see STATES)
  {"type": "live", "img": rgb, "quad": [[x,y]...] | None, "cut": [...], "covered": bool, "confident": bool}
  {"type": "motion", "value": float}
  {"type": "page", "prefix", "n", "level": ok|check|problem, "codes": [...], "advice": str, "notes": str,
                   "path": str | None, "original": str | None}
  {"type": "phone", "connected": bool, "camera": bool}
  {"type": "dev_stats", "stats": (battery %, temp C, free GB)}
  {"type": "info", "text": str, "level": "info"|"ok"|"check"|"problem"}
  {"type": "prefix", "prefix": str}
"""
import csv, hashlib, logging, math, os, queue, re, shutil, threading, time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

import backup
import geometry
import page_detect as pd
from image_checks import imwrite, is_duplicate, shifted_diff, similarity, load_upright, make_thumb, sharpness, small_gray, thumb_diff, work_gray
from notes import NotesStore, new_uid, page_uid
from pages import load_meta, read_meta, meta_path, page_path, save_meta, update_meta
from phone import PhoneError
from settings import CAPT, ERR, IDLE, LOG_COLS, RETAKE, SAVED, WAIT, next_number, safe_prefix, save_cfg

HOLD_SECONDS = 8.0      # auto: longest wait for a cut-off page to be moved or a page to be turned

# Plain-English messages. Every problem says what to do about it.
PROBLEM_TEXT = {
    "covered": "A hand is over the page - move it away and retake",
    "copy_failed": "The photo could not be copied from the phone - check the cable and retake",
    "unreadable": "The photo could not be opened - retake",
    "processing": "Something went wrong saving this page - retake",
    "spread_cut": "The facing page in this photo is cut off - retake both pages",
}
CHECK_TEXT = {
    "blurry": "Text looks blurry - hold still and retake, or keep it if it reads fine",
    "duplicate": "Looks the same as the last page - did the page turn? Retake or keep",
    "not_found": "Couldn't find the page edges - the whole photo was saved",
    "uneven": "The page outline is very ragged - check nothing is covering it",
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


FAILED_CODES = ("copy_failed", "unreadable", "processing")    # the new photo did not become a page


def keeps_whole(meta):
    """True if this page is uncropped on purpose. Pages from 0.1 do not say: an uncropped page whose edges were
    not found was not a choice, any other uncropped one is left as it is."""
    return meta.get("whole", not meta.get("cropped", True) and "not_found" not in (meta.get("codes") or []))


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


class Engine:
    def __init__(self, cfg, phone, events):
        self.cfg, self.phone, self.ev = cfg, phone, events
        self.prefix, self.counter, self.paused, self.editing = "", 1, False, False
        self.running = False
        self.pause_reason = ""
        self.armed, self.capture_now, self.retake, self.last_saved = False, False, None, 0
        self.known, self.prev_thumb = set(), None
        self._flagged, self.flag_lock = {}, threading.Lock()    # n -> {"level", "codes", "advice", "notes"}
        self.stop, self.flash, self._last_bar = False, ("", IDLE, 0.0, ""), None
        self.jobs, self.log_lock = queue.Queue(), threading.Lock()
        self.working = False             # a photo is being processed right now
        self.on_saved = None
        self.live_big = False
        self.retake_pair = False        # the pending retake replaces both halves of a spread
        self.backup_todo = set()        # (prefix, page) whose backup copy failed; retried automatically
        self.backup_lock = threading.Lock()
        self.phone_ok = None            # None = not checked yet
        self.camera_ok = None
        self.live_find = None           # last PageFind from the live view (view orientation)
        self.vf = None                  # auto-detected viewfinder rectangle for this session
        self.capture_lock = threading.Lock()   # one photo at a time (Space pressed twice, loop + button)
        self.live_snap = False          # set by the UI: save the next live picture for a text test
        self._snap_thumb = None
        self.live_light = (None, None)  # (brightness 0-255, share of glare) of the page in the live picture
        # "did the page turn?": the live page compared with how it looked when the last photo was taken
        self.live_thumb = None          # the page in the live picture now (flattened thumbnail)
        self.live_ref, self.live_ref_n = None, 0
        self.live_same = None           # difference from live_ref (as for duplicates: lower = more alike)
        self.notes = NotesStore(cfg, on_error=lambda t: self.info(t, "problem"))
        self.outlines = []              # boxes of recent trustworthy outlines of this piece (see usual_box)
        self.redetect_undo = None       # (prefix, folder of copies) of the last "re-detect all"

    # ------------------------------------------------------------ small helpers
    def info(self, text, level="info"):
        self.ev.put({"type": "info", "text": f"{datetime.now():%H:%M:%S}  {text}", "level": level})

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
        self.prefix = safe_prefix(text)
        self.counter = next_number(self.folder(), self.prefix) if self.prefix else 1
        with self.flag_lock:
            self._flagged = {}
        self.retake, self.retake_pair, self.armed, self.last_saved = None, False, False, self.counter - 1
        self.prev_thumb = None
        self.live_ref, self.live_same = None, None
        self.outlines = []
        self.ev.put({"type": "prefix", "prefix": self.prefix})
        if self.prefix:
            self.cfg["last_prefix"] = text
            save_cfg(self.cfg)
            self.info(f"Piece {self.prefix}: next page is {self.counter} (saved in {self.folder()})")
        return self.prefix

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
                return                                     # still failing: try again later
            self.backup_todo.discard((prefix, n))
            self.log(prefix, n, src.name, "", "BACKED_UP", "", "backup retried OK", "yes", "")
            self.info(f"Backup of page {n} is now done.", "ok")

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
            self.info(f"Backup of {Path(path).name} failed ({e}). 'Back up now' in the menu will retry it.", "check")

    # ------------------------------------------------------------ retake / approve / discard
    def spread_pair(self, n):
        """(left, right) page numbers if page n came from a split spread, else None."""
        m = load_meta(self.cfg["base_dir"], self.prefix, n)
        if m.get("pages") and len(m["pages"]) == 2:
            return tuple(m["pages"])
        log = Path(self.cfg["base_dir"]) / "capture_log.csv"          # older pages: read the capture log
        if not log.exists():
            return None
        by_phone = {}
        try:
            with open(log, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    if row.get("prefix") == self.prefix and row.get("phone_file") and row.get("number", "").isdigit():
                        by_phone.setdefault(row["phone_file"], set()).add(int(row["number"]))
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
            n = pair[0]
        if self.retake == n:
            self.cancel_retake()
            return None
        self.retake, self.retake_pair = n, bool(pair)
        self.armed = ((pair[1] if pair else n) == self.last_saved)
        if self.paused and self.pause_reason:
            self.paused, self.pause_reason = False, ""
        label = f"pages {n} and {pair[1]}" if pair else f"page {n}"
        self.info(f"Next photo replaces {label}" + ("" if self.armed else " - turn back to it first."))
        return n

    def cancel_retake(self):
        if self.retake:
            self.info(f"Retake of page {self.retake} cancelled.")
        self.retake, self.retake_pair = None, False

    def resume(self):
        self.paused, self.pause_reason = False, ""

    def approve_page(self, n):
        if not self.prefix or not n:
            return False
        self._flag(n)
        if self.retake == n:
            self.retake, self.retake_pair = None, False
        if self.paused and self.pause_reason:
            self.paused, self.pause_reason = False, ""
        if meta_path(self.cfg["base_dir"], self.prefix, n).exists():
            try:
                update_meta(self.cfg["base_dir"], self.prefix, n, approved=True)
            except OSError as e:
                self.info(f"Page {n}: not kept, as {e}. Try again in a moment.", "check")
                return False
        self.log(self.prefix, n, f"{self.prefix}_{n:04d}.jpg", "", "APPROVED", "", "kept by user", "", "")
        self.info(f"Page {n}: kept as it is.", "ok")
        return True

    def discard_page(self, n):
        """Move a page to _discarded. Returns the moved path (for undo) or None."""
        if not self.prefix or not n:
            return None
        folder = self.folder()
        final = folder / f"{self.prefix}_{n:04d}.jpg"
        if not final.exists():
            return None
        disc = folder / "_discarded"
        disc.mkdir(exist_ok=True)
        moved = disc / f"{final.stem}_discarded_{datetime.now():%H%M%S}.jpg"
        uid = load_meta(self.cfg["base_dir"], self.prefix, n).get("uid")
        shutil.move(str(final), str(moved))
        sidecar = meta_path(self.cfg["base_dir"], self.prefix, n)
        if sidecar.exists():
            os.replace(sidecar, moved.with_suffix(".json"))
        if uid:
            self.notes.discard(self.prefix, uid, self._next_uid(n))
        self._flag(n)
        if self.retake == n:
            self.retake, self.retake_pair = None, False
        if n == self.counter - 1:
            self.counter = n
            self.last_saved = n - 1
        self.log(self.prefix, n, final.name, "", "DISCARDED", "", f"moved to {moved.name}", "", str(moved))
        self.info(f"Page {n} discarded (moved to _discarded).")
        return moved

    def _next_uid(self, n):
        """The id of the next page after n, if there is one."""
        later = [int(m[1]) for f in self.folder().glob("*.jpg")
                 if (m := re.fullmatch(rf"{re.escape(self.prefix)}_(\d+)\.jpg", f.name)) and int(m[1]) > n]
        return page_uid(self.cfg["base_dir"], self.prefix, min(later)) if later else None

    def undo_discard(self, n, moved):
        final = self.folder() / f"{self.prefix}_{n:04d}.jpg"
        if final.exists() or not Path(moved).exists():
            return False
        shutil.move(str(moved), str(final))
        kept = Path(moved).with_suffix(".json")
        if kept.exists():
            sidecar = meta_path(self.cfg["base_dir"], self.prefix, n)
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            os.replace(kept, sidecar)
            uid = load_meta(self.cfg["base_dir"], self.prefix, n).get("uid")
            if uid:
                self.notes.restore(self.prefix, uid)
        self.counter = max(self.counter, n + 1)
        self.last_saved = max(self.last_saved, n)
        self.log(self.prefix, n, final.name, "", "RESTORED", "", "discard undone", "", "")
        self.info(f"Page {n} restored.", "ok")
        return True

    # ------------------------------------------------------------ threads
    def start(self):
        threading.Thread(target=self.loop, daemon=True).start()
        threading.Thread(target=self.worker, daemon=True).start()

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
            self.info("No phone found. Connect the USB cable, unlock the phone and allow USB debugging.", "check")
        if ok and not cam and self.camera_ok is not False:
            app = "Pixel Camera" if self.cfg.get("camera_app") == "pixel" else "Open Camera"
            self.info(f"{app} does not seem to be open on the phone.", "check")
        self.phone_ok, self.camera_ok = ok, cam
        self.ev.put({"type": "phone", "connected": ok, "camera": cam})
        if was is None and not self.cfg.get("backup_dir"):
            self.info("Tip: choose a backup folder in Settings for a second copy of every page.")

    def _poll_stats(self):
        stats = self.phone.device_stats()
        if stats:
            self.ev.put({"type": "dev_stats", "stats": stats})
            if stats[0] is not None and stats[0] <= 15:
                self.info(f"Phone battery low ({stats[0]}%).", "check")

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

    def usual_box(self):
        """The area pages of this piece usually fill (photo pixels), or None until a few have been seen."""
        if len(self.outlines) < 3:
            return None
        return tuple(float(v) for v in np.median(np.array(self.outlines), axis=0))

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
        while not self.stop:
            time.sleep(self.cfg["poll_seconds"])
            now = time.time()
            if now - last_stats >= 30.0:
                last_stats = now
                threading.Thread(target=self._poll_stats, daemon=True).start()
                if self.backup_todo:
                    threading.Thread(target=self.retry_backups, daemon=True).start()
            # re-check the phone and camera app: often while idle (for the checklist), rarely while capturing
            if now - last_check >= (30.0 if self.running else 5.0) or (not self.phone_ok and now - last_check >= 3.0):
                last_check = now
                threading.Thread(target=self.preflight, daemon=True).start()
            detect = now - last_detect >= 0.33
            if detect:
                last_detect = now
            if not self.prefix:
                self.bar("no_book", "Type or pick the piece reference to begin", IDLE)
            if not self.running or self.paused or self.editing:
                prev, still_since, self.capture_now = None, None, self.capture_now if self.running else False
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
                self.info(str(e), "problem")
                self.phone_ok = False
                time.sleep(1.5); prev = None; continue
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
            g = small_gray(frame, self.cfg.get("viewfinder_rect") or self.vf or self.cfg["motion_crop"])
            if g.mean() < 3:
                self.bar("screen_off", "The phone screen is off - wake it up", ERR, force=True); prev = None; continue
            if prev is not None:
                diff = cv2.absdiff(prev, g)
                diff[diff < 8] = 0
                m = float(np.mean(diff))
            else:
                m = 0.0
            prev = g
            self.ev.put({"type": "motion", "value": m})
            if now < cooldown_until:
                still_since = None
            elif m > self.cfg["motion_threshold"]:
                self.armed, still_since = True, None
            elif m < self.cfg["still_threshold"]:
                still_since = still_since or now
            else:
                still_since = None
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
                self.armed = not self.capture()
                prev, still_since, cooldown_until = None, None, time.time() + self.cfg["cooldown"]

    def capture(self):
        """Take one photo and queue it. Returns False if it failed, or if a photo is already being taken."""
        if not self.capture_lock.acquire(blocking=False):
            return False
        try:
            return self._capture()
        finally:
            self.capture_lock.release()

    def _capture(self):
        n = self.retake or self.counter
        seen = self.live_thumb                  # the page as the live view showed it when the shot was taken
        self.bar("capturing", f"Taking page {n} - hold still", CAPT, force=True)
        try:
            name = self.phone.shoot_and_wait(self.known)
        except PhoneError as e:
            self.bar("shutter_failed", "The camera did not take the photo", ERR, force=True)
            self.info(f"Shutter failed: {e}. Check the camera app is open, unlocked and in front.", "problem")
            time.sleep(2)
            return False
        replacing = self.retake is not None
        # a retake redoes the page the way it was taken (one page, or both halves of a spread), whatever the
        # layout setting is now; a new page follows the setting
        splitting = self.retake_pair if replacing else bool(self.cfg.get("split_spread"))
        if replacing:
            self.retake, self.retake_pair = None, False
        else:
            self.counter += 2 if splitting else 1
            self.live_ref, self.live_ref_n, self.live_same = seen, (n + 1) if splitting else n, None
        end = (n + 1) if splitting else n
        self.last_saved = max(self.last_saved, end) if replacing else end     # a retake of an old page must not move "last" back
        self.jobs.put((self.prefix, n, name, replacing, splitting))
        return True

    def worker(self):
        while not self.stop:
            try:
                job = self.jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                self.working = True
                if job[0] == "__recrop__":
                    self._do_recrop(*job[1:])
                    continue
                self.finish(*job)
            except Exception as e:
                if job[0] == "__recrop__":
                    prefix, n = job[1], job[2]
                    self.info(f"Could not redo the crop of page {n}: {e}. The page is unchanged.", "problem")
                    continue
                prefix, n = job[0], job[1]
                self.info(f"Error finishing page {n}: {e}. The photo is still on the phone ({job[2]}).", "problem")
                self._report(prefix, n, ["processing"], f"processing error: {e}", None, None)
                self.log(prefix, n, f"{prefix}_{n:04d}.jpg", job[2], "ERROR", "", str(e), "", "")
            finally:
                self.working = False

    # ------------------------------------------------------------ processing one photo
    def _report(self, prefix, n, codes, notes, path, original):
        settings = self.settings(prefix)
        raw, codes = codes, piece_rules(codes, settings)
        if set(raw) & set(FAILED_CODES) and meta_path(self.cfg["base_dir"], prefix, n).exists():
            try:
                update_meta(self.cfg["base_dir"], prefix, n, approved=False)
            except OSError as e:                           # the warning is still shown; only "kept" could not be taken back
                self.info(f"Page {n}: {e}.", "check")
        level = page_level(codes)
        adv = advice_for(codes, self.rot())
        if level == "ok":
            self._flag(n)
        else:
            self._flag(n, {"level": level, "codes": codes, "advice": adv, "notes": notes})
            if (level == "problem" and self.cfg.get("pause_on_problem", True)) or (
                    level == "check" and self.cfg.get("pause_on_warning", False) and not settings.get("loose_sheets")):
                if self.running and not self.cfg.get("manual_mode"):
                    self.paused = True
                    self.pause_reason = f"page {n} - {adv.split(' - ')[0].lower()}"
        self.ev.put({"type": "page", "prefix": prefix, "n": n, "level": level, "codes": codes, "raw_codes": raw, "advice": adv,
                     "notes": notes, "path": str(path) if path else None, "original": str(original) if original else None})

    def _keep_original(self, raw_tmp, folder, prefix, n, splitting):
        sub = "_spreads" if splitting else "_originals"
        d = folder / sub
        d.mkdir(exist_ok=True)
        stem = f"{prefix}_{n:04d}_spread" if splitting else f"{prefix}_{n:04d}"
        orig = d / f"{stem}.jpg"
        if orig.exists():
            old = folder / "_replaced"
            old.mkdir(exist_ok=True)
            shutil.move(str(orig), str(old / f"{stem}_original_{datetime.now():%H%M%S}.jpg"))
        shutil.move(str(raw_tmp), str(orig))
        self._backup_quiet(orig, prefix, sub)
        return orig

    def finish(self, prefix, n, phone_name, replacing, splitting=False):
        folder = Path(self.cfg["base_dir"]) / prefix
        folder.mkdir(parents=True, exist_ok=True)
        raw_tmp = folder / f"{prefix}_{n:04d}.raw.jpg"
        err = ""
        for _ in range(3):
            try:
                self.phone.pull(phone_name, raw_tmp); err = ""; break
            except PhoneError as e:
                err = str(e); time.sleep(1)
        if err:
            self.log(prefix, n, f"{prefix}_{n:04d}.jpg", phone_name, "PULL_FAILED", "", err, "", "")
            self.info(f"Page {n} could not be copied. It is still on the phone as {phone_name}.", "problem")
            self._report(prefix, n, ["copy_failed"], err, None, None)
            return
        orig = self._keep_original(raw_tmp, folder, prefix, n, splitting)
        self.process(prefix, n, orig, phone_name, replacing, splitting)

    def analyse(self, prefix, img, quad=None, crop=None):
        """Outline, warnings and flattened picture for one original photo (nothing is saved).
        quad: a hand-adjusted outline; crop=False: use the whole photo."""
        crop = self.cfg.get("auto_crop", True) if crop is None else crop
        mode = self.settings(prefix)["crop"] if crop else "off"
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
        src, how = pd.source_quad(find, mode, self.cfg.get("crop_margin", 0.015), self.usual_box(), quad is not None)
        flat = img if how == "none" else pd.warp(img, src)
        if how == "box" and quad is None:
            notes.append("outline not certain: cropped loosely")
        return {"flat": flat, "find": find, "codes": codes, "notes": notes, "src": src, "how": how}

    def process(self, prefix, n, orig, phone_name="", replacing=False, splitting=False, quad=None, crop=None, axis=None,
                only=None):
        """Flatten + check + save one original photo as page n (or n and n+1 for a spread).
        quad: a hand-adjusted outline (photo pixels) to use instead of detection. crop=False saves the whole photo.
        only: of a spread, write just these page numbers (the other half has been discarded or replaced)."""
        folder = Path(self.cfg["base_dir"]) / prefix
        img = load_upright(orig)
        if img is None:
            self.info(f"Could not open the photo for page {n}. The original is kept as {Path(orig).name}.", "problem")
            self._report(prefix, n, ["unreadable"], "image unreadable", None, orig)
            return
        found = self.analyse(prefix, img, quad=quad, crop=crop)
        flat, find, codes, notes = found["flat"], found["find"], found["codes"], found["notes"]
        if quad is None and find.found and find.confident and not find.weak:    # any size: the usual one may change
            self.outlines = (self.outlines + [pd.bounds(find.quad)])[-9:]
        g = work_gray(flat)
        thumb = make_thumb(g)
        if not replacing and quad is None and crop is not False and phone_name is not None:
            dup, d = is_duplicate(thumb, self.prev_thumb, self.cfg)
            if dup:
                codes.append("duplicate")
                notes.append(f"duplicate diff {d:.2f}")
            self.prev_thumb = thumb
        if splitting:
            axis = axis or self.cfg.get("spread_axis", "lr")
            a, b, at = pd.split_spread(flat, axis, self.cfg.get("spread_overlap", 0.03))
            pieces = [(n, a, "first"), (n + 1, b, "second")]
        else:
            at, pieces = None, [(n, flat, None)]
        quad_list = find.quad.tolist() if find.found else None
        size, src = (img.shape[1], img.shape[0]), found["src"]
        if found["how"] == "none":
            src = pd.box_quad(0, 0, *size)
        flat_size = (flat.shape[1], flat.shape[0])
        boxes = pd.split_boxes(flat_size, axis, self.cfg.get("spread_overlap", 0.03), at) if splitting else (None, None)
        for page_n, im, side in pieces:
            if only is not None and page_n not in only:
                continue
            old_meta = read_meta(self.cfg["base_dir"], prefix, page_n)     # first: without it nothing is replaced
            final = folder / f"{prefix}_{page_n:04d}.jpg"
            tmp = folder / f"{prefix}_{page_n:04d}.part.jpg"
            imwrite(tmp, im, [cv2.IMWRITE_JPEG_QUALITY, 95])
            replaced = ""
            if final.exists():
                old = folder / "_replaced"
                old.mkdir(exist_ok=True)
                replaced = old / f"{final.stem}_{datetime.now():%H%M%S}.jpg"
                shutil.move(str(final), str(replaced))
            os.replace(tmp, final)
            pcodes, pnotes = list(codes), list(notes)
            if side:                                       # a spread: only the edges this half touches count
                axis_ = axis or "lr"
                mine = {"first": ("left", "top", "bottom") if axis_ == "lr" else ("top", "left", "right"),
                        "second": ("right", "top", "bottom") if axis_ == "lr" else ("bottom", "left", "right")}[side]
                cuts = [c for c in pcodes if c.startswith("cut_")]
                pcodes = [c for c in pcodes if not c.startswith(("cut_", "edge_")) or c.split("_")[1] in mine]
                if cuts and not any(c.startswith("cut_") for c in pcodes):
                    pcodes.append("spread_cut")
            sh = sharpness(work_gray(im))
            if self.cfg.get("check_blur", True) and sh < self.cfg["min_sharpness"]:
                pcodes.append("blurry")
                pnotes.append(f"sharpness {sh:.0f} (needs {self.cfg['min_sharpness']:.0f})")
            same_page = replacing or not phone_name            # a retake or re-crop keeps the page's id
            uid = old_meta.get("uid") if same_page else None
            if uid and phone_name:
                self.notes.mark_retaken(prefix, uid)
            colour = cv2.cvtColor(cv2.resize(im, (64, 64), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2LAB)
            save_meta(self.cfg["base_dir"], prefix, page_n, {
                "original": str(Path(orig).relative_to(folder)) if Path(orig).is_relative_to(folder) else str(orig),
                "uid": uid or new_uid(), "colour": [int(v) for v in np.median(colour.reshape(-1, 3), axis=0)],
                "geom": geometry.make_geom(size, src, flat_size, boxes[0 if side != "second" else 1]),
                "quad": quad_list, "cropped": found["how"] != "none", "manual_quad": quad is not None,
                # corners set by hand, kept while the whole photo is shown so that cropping again brings them back
                "hand_quad": (old_meta.get("quad") if old_meta.get("manual_quad") else old_meta.get("hand_quad"))
                if crop is False and not phone_name else None,
                "side": side, "split_at": at, "how": found["how"], "whole": crop is False, "pages": [n, n + 1] if splitting else None,
                "axis": axis if splitting else None,
                # a recrop (no phone photo) keeps the page's rotation; a new photo starts fresh
                "rotation": old_meta.get("rotation", "none") if not phone_name else "none",
                "rotation_set": bool(old_meta.get("rotation_set")) if not phone_name else False,
                "adjust": old_meta.get("adjust") if not phone_name else None,     # brightness / contrast from Review
                "verdicts": old_meta.get("verdicts") if same_page else None,       # accepted / removed matches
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
                    self.info(f"Backup of page {page_n} failed ({e}). The photo is saved here and the copy will be retried.", "check")
            level = page_level(pcodes)
            all_notes = "; ".join([advice_for(pcodes)] + pnotes if pcodes else pnotes)
            verdict = {"ok": "OK", "check": "CHECK", "problem": "RETAKE"}[level]
            if phone_name:
                self.log(prefix, page_n, final.name, phone_name, verdict, f"{sh:.0f}", all_notes, backup, replaced)
            self._report(prefix, page_n, pcodes, all_notes, final, orig)
            if self.on_saved:
                self.on_saved(prefix, page_n, final, level, pcodes)

    def recrop(self, n, quad=None, crop=True):
        """Redo page n from its original photo: with a hand-adjusted outline, re-detected (quad None), or uncropped."""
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
        first = m["pages"][0] if m.get("pages") else n
        axis = (m.get("axis") or self.cfg.get("spread_axis", "lr")) if m.get("pages") else None
        only = set(self.made_from_same_photo(self.prefix, n, m))
        self.jobs.put(("__recrop__", self.prefix, first, orig, quad, crop, axis, only))
        return True

    def made_from_same_photo(self, prefix, n, meta):
        """Page n and, for a spread, its other half - but only those that still exist and come from the same photo
        (a number may since have been discarded and used again)."""
        base = self.cfg["base_dir"]
        return [k for k in meta.get("pages") or [n] if page_path(base, prefix, k).exists()
                and load_meta(base, prefix, k).get("original") == meta.get("original")]

    def _do_recrop(self, prefix, first, orig, quad, crop, axis, only=None):
        # the piece is fixed when the recrop is asked for: switching piece meanwhile must not write into the new one
        self.process(prefix, first, orig, "", True, axis is not None, quad=quad, crop=crop, axis=axis, only=only)
        self.log(prefix, first, f"{prefix}_{first:04d}.jpg", "", "RECROPPED", "",
                 "manual outline" if quad is not None else ("uncropped" if not crop else "re-detected"), "", "")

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

    def redetect_candidates(self, numbers):
        """The pages that "re-detect all" would redo: those with an original photo and no hand-set corners.
        A spread is listed once, by its first page still there."""
        out, seen = [], set()
        for n in sorted(numbers):
            m = load_meta(self.cfg["base_dir"], self.prefix, n)
            if not m.get("manual_quad") and self.original_of(n, m) and m["original"] not in seen:
                out.append(n)
                seen.add(m["original"])
        return out

    def _state(self, prefix, n):
        """A fingerprint of a page's picture and settings, to see whether it has changed since."""
        h = hashlib.sha1()
        for f in (page_path(self.cfg["base_dir"], prefix, n), meta_path(self.cfg["base_dir"], prefix, n)):
            h.update(f.read_bytes() if f.exists() else b"-")
        return h.hexdigest()

    def redetect(self, numbers, progress=None):
        """Find the edges again on these pages (see redetect_candidates), keeping notes, tags, pins, rotation,
        picture adjustments, match decisions and "kept". The old pages are copied aside so it can be undone.
        Returns the pages redone."""
        prefix = self.prefix
        folder = Path(self.cfg["base_dir"]) / prefix
        keep = folder / "_redetect_undo" / f"{datetime.now():%Y%m%d_%H%M%S_%f}"
        keep.mkdir(parents=True, exist_ok=True)
        done, after = [], {}
        for i, n in enumerate(numbers, 1):
            m = load_meta(self.cfg["base_dir"], prefix, n)
            orig = self.original_of(n, m, prefix)
            only = self.made_from_same_photo(prefix, n, m)
            for k in only:
                for src in (page_path(self.cfg["base_dir"], prefix, k), meta_path(self.cfg["base_dir"], prefix, k)):
                    if src.exists():
                        shutil.copy2(src, keep / src.name)
            try:
                first = m["pages"][0] if m.get("pages") else n
                axis = (m.get("axis") or self.cfg.get("spread_axis", "lr")) if m.get("pages") else None
                self.process(prefix, first, orig, None, True, axis is not None, axis=axis,
                             crop=False if keeps_whole(m) else None, only=set(only))
                after.update({k: self._state(prefix, k) for k in only})
                done.append(n)
                self.log(prefix, n, f"{prefix}_{n:04d}.jpg", "", "RECROPPED", "", "re-detected (whole piece)", "", "")
            except Exception as e:
                self.info(f"Page {n} could not be re-detected ({e}). It is unchanged.", "problem")
            if progress:
                progress(i, len(numbers))
        self.redetect_undo = (prefix, keep, after)
        return done

    def undo_redetect(self):
        """Put back the pages as they were before the last re-detect, leaving alone any changed since (retaken,
        turned, decided on, discarded...). Returns how many pages were restored."""
        if not self.redetect_undo:
            return 0
        prefix, keep, after = self.redetect_undo
        folder, count, changed = Path(self.cfg["base_dir"]) / prefix, 0, []
        for n, state in sorted(after.items()):
            old = keep / page_path(self.cfg["base_dir"], prefix, n).name
            if not old.exists():
                continue
            if self._state(prefix, n) != state:
                changed.append(n)
                continue
            shutil.copy2(old, folder / old.name)
            sidecar = keep / f"{old.stem}.json"
            if sidecar.exists():
                shutil.copy2(sidecar, meta_path(self.cfg["base_dir"], prefix, n))
                self._backup_quiet(meta_path(self.cfg["base_dir"], prefix, n), prefix, "_meta")
            self._backup_quiet(folder / old.name, prefix)
            count += 1
        if changed:
            self.info("Left as they are, because they were changed after re-detecting: page(s) "
                      + ", ".join(map(str, changed)) + ".", "check")
        self.redetect_undo = None
        return count

    def log(self, prefix, n, file, phone_name, verdict, sharp, notes, backup, replaced):
        path = Path(self.cfg["base_dir"]) / "capture_log.csv"
        with self.log_lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            new = not path.exists()
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(LOG_COLS)
                w.writerow([datetime.now().isoformat(timespec="seconds"), prefix, n, file, phone_name, verdict, sharp, notes, backup, replaced])
