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
import csv, math, os, queue, re, shutil, threading, time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

import page_detect as pd
from image_checks import imwrite, is_duplicate, shifted_diff, similarity, load_upright, make_thumb, sharpness, small_gray, thumb_diff, work_gray
from pages import load_meta, meta_path, page_path, save_meta, update_meta
from phone import PhoneError
from settings import CAPT, ERR, IDLE, LOG_COLS, RETAKE, SAVED, WAIT, next_number, safe_prefix, save_cfg

HOLD_SECONDS = 8.0      # auto: longest wait for a cut-off page to be moved or a page to be turned

# Plain-English messages. Every problem says what to do about it.
PROBLEM_TEXT = {
    "covered": "Something is covering the page - move your hand away and retake",
    "copy_failed": "The photo could not be copied from the phone - check the cable and retake",
    "unreadable": "The photo could not be opened - retake",
    "processing": "Something went wrong saving this page - retake",
    "spread_cut": "The facing page in this photo is cut off - retake both pages",
}
CHECK_TEXT = {
    "blurry": "Text looks blurry - hold still and retake, or keep it if it reads fine",
    "duplicate": "Looks the same as the last page - did the page turn? Retake or keep",
    "not_found": "Couldn't find the page edges - the whole photo was saved",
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
    for c in codes:
        if c in CHECK_TEXT:
            return CHECK_TEXT[c]
    return ""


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
        """Copy every saved photo that is missing from the backup folder. Returns (copied, failed), or None if no backup folder."""
        if not self.cfg.get("backup_dir"):
            return None
        base, copied, failed = Path(self.cfg["base_dir"]), 0, 0
        folders = sorted(d for d in base.iterdir() if d.is_dir() and not d.name.startswith("_")) if base.exists() else []
        for d in folders:
            pat = re.compile(rf"^{re.escape(d.name)}_\d+\.jpe?g$", re.I)
            files = [(f, "") for f in d.glob("*.jpg") if pat.match(f.name)]
            for sub in ("_spreads", "_originals", "_meta"):
                files += [(f, sub) for f in (d / sub).glob("*.*") if f.suffix.lower() in (".jpg", ".json")]
            for f, sub in files:
                dst = Path(self.cfg["backup_dir"]) / d.name / sub / f.name
                try:
                    if dst.exists() and dst.stat().st_size == f.stat().st_size:
                        continue
                    self._backup_copy(f, d.name, sub)
                    copied += 1
                except Exception:
                    failed += 1
        bd = Path(self.cfg["backup_dir"])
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
            update_meta(self.cfg["base_dir"], self.prefix, n, approved=True)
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
        shutil.move(str(final), str(moved))
        self._flag(n)
        if self.retake == n:
            self.retake, self.retake_pair = None, False
        if n == self.counter - 1:
            self.counter = n
            self.last_saved = n - 1
        self.log(self.prefix, n, final.name, "", "DISCARDED", "", f"moved to {moved.name}", "", str(moved))
        self.info(f"Page {n} discarded (moved to _discarded).")
        return moved

    def undo_discard(self, n, moved):
        final = self.folder() / f"{self.prefix}_{n:04d}.jpg"
        if final.exists() or not Path(moved).exists():
            return False
        shutil.move(str(moved), str(final))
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
                      cut=list(f.cut), covered=f.covered, confident=f.confident)
        else:
            ev.update(quad=None, cut=[], covered=False, confident=False)
        self.ev.put(ev)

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
                    and f.cut and 0.06 < f.area_frac < 0.95 and not f.covered)

    def live_unturned(self):
        """True when auto mode should wait: the live view still shows the page just photographed (moved, not turned)."""
        return bool(self.cfg.get("wait_for_turn", True) and not self.retake and self.live_same is not None
                    and similarity(self.live_same) >= int(self.cfg.get("live_same_percent", 60)))

    def loop(self):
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
                self.bar("cut_live", f"{pd.advice(f.cut)} - {left}", WAIT)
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

    # ------------------------------------------------------------ processing one photo
    def _report(self, prefix, n, codes, notes, path, original):
        level = page_level(codes)
        adv = advice_for(codes, self.rot())
        if level == "ok":
            self._flag(n)
        else:
            self._flag(n, {"level": level, "codes": codes, "advice": adv, "notes": notes})
            if (level == "problem" and self.cfg.get("pause_on_problem", True)) or \
               (level == "check" and self.cfg.get("pause_on_warning", False)):
                if self.running and not self.cfg.get("manual_mode"):
                    self.paused = True
                    self.pause_reason = f"page {n} - {adv.split(' - ')[0].lower()}"
        self.ev.put({"type": "page", "prefix": prefix, "n": n, "level": level, "codes": codes, "advice": adv,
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

    def process(self, prefix, n, orig, phone_name="", replacing=False, splitting=False, quad=None, crop=None, axis=None):
        """Flatten + check + save one original photo as page n (or n and n+1 for a spread).
        quad: a hand-adjusted outline (photo pixels) to use instead of detection. crop=False saves the whole photo."""
        folder = Path(self.cfg["base_dir"]) / prefix
        img = load_upright(orig)
        if img is None:
            self.info(f"Could not open the photo for page {n}. The original is kept as {Path(orig).name}.", "problem")
            self._report(prefix, n, ["unreadable"], "image unreadable", None, orig)
            return
        crop = self.cfg.get("auto_crop", True) if crop is None else crop
        codes, notes = [], []
        if quad is not None:
            find = pd.PageFind(quad=pd.order_quad(quad), size=(img.shape[1], img.shape[0]), confident=True)
        else:
            find = pd.find_page(img)
            if self.cfg.get("check_framing", True) and find.found and find.cut:
                codes += [f"cut_{s}" for s in find.cut]
            if self.cfg.get("check_obstruction", True) and find.covered:
                codes.append("covered")
                notes.append(f"outline solidity {find.solidity:.2f}")
            if crop and not find.found:
                codes.append("not_found")
        if crop and find.found:
            flat, _ = pd.flatten(img, find, self.cfg.get("crop_margin", 0.015) if quad is None else 0.0)
        else:
            flat = img
        g = work_gray(flat)
        thumb = make_thumb(g)
        if not replacing and quad is None and crop is not False:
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
        for page_n, im, side in pieces:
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
                pcodes = [c for c in pcodes if not c.startswith("cut_") or c[4:] in mine]
                if cuts and not any(c.startswith("cut_") for c in pcodes):
                    pcodes.append("spread_cut")
            sh = sharpness(work_gray(im))
            if self.cfg.get("check_blur", True) and sh < self.cfg["min_sharpness"]:
                pcodes.append("blurry")
                pnotes.append(f"sharpness {sh:.0f} (needs {self.cfg['min_sharpness']:.0f})")
            old_meta = load_meta(self.cfg["base_dir"], prefix, page_n)
            save_meta(self.cfg["base_dir"], prefix, page_n, {
                "original": str(Path(orig).relative_to(folder)) if Path(orig).is_relative_to(folder) else str(orig),
                "quad": quad_list, "cropped": bool(crop and find.found), "manual_quad": quad is not None,
                "side": side, "split_at": at, "pages": [n, n + 1] if splitting else None,
                "axis": axis if splitting else None,
                # a recrop (no phone photo) keeps the page's rotation; a new photo starts fresh
                "rotation": old_meta.get("rotation", "none") if not phone_name else "none",
                "rotation_set": bool(old_meta.get("rotation_set")) if not phone_name else False,
                "adjust": old_meta.get("adjust") if not phone_name else None,     # brightness / contrast from Review
                "verdicts": old_meta.get("verdicts") if not phone_name else None,  # accepted / removed matches
                "codes": pcodes, "approved": False, "sharpness": round(sh, 1)})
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
        self.jobs.put(("__recrop__", self.prefix, first, orig, quad, crop, axis))
        return True

    def _do_recrop(self, prefix, first, orig, quad, crop, axis):
        # the piece is fixed when the recrop is asked for: switching piece meanwhile must not write into the new one
        self.process(prefix, first, orig, "", True, axis is not None, quad=quad, crop=crop, axis=axis)
        self.log(prefix, first, f"{prefix}_{first:04d}.jpg", "", "RECROPPED", "",
                 "manual outline" if quad is not None else ("uncropped" if not crop else "re-detected"), "", "")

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
