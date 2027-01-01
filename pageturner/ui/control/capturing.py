"""The controller's part for taking photos: starting and pausing, one at a time, those not saved yet, photos from elsewhere, and the
phone's tools."""
import threading
import time

from pageturner.page_rules import FAILED_CODES
from pageturner.pages import ranges
from pageturner.phone import PhoneError


class Capturing:
    """Mixed into Controller."""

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
                  else "Capturing. Press Space, or the green button, for each page.")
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
        from pageturner import page_detect
        try:
            scr = self.eng.phone.screen()
        except Exception as e:
            self._log(f"Could not read the phone screen: {e}", "problem")
            return None, None
        return page_detect.find_viewfinder(scr), scr
