"""The controller's part for cropping and reading pages again, which can be hundreds at a time: first the cropping (see changing.py), then
the reading. Meanwhile the deep read waits, and both keep to their own number of processor threads (redo_threads). Pages wait here and
not with the reader, so new photos are read before them and the rest can be called off."""
import threading
import time
from collections import OrderedDict

import cv2

from pageturner.pages import page_path
from pageturner.settings import redo_threads, save_cfg

AHEAD = 2                # pages handed to the reader at a time


class Again:
    """Mixed into Controller."""

    def _again_start(self):
        self.again_lock = threading.RLock()
        self.again_wait = OrderedDict()      # (piece, n) -> which way it was turned by hand, or None: still to hand to the reader
        self.again_now = set()               # with the reader
        self.again_level = {}                # key -> when: read, and being cropped better for it, to be read once more after that
        self.again_total = 0
        self.short_tries = {}                # key -> how often there was no memory to read it
        self.again_held = set()              # not read as it was stopped: left alone until asked for, or the next start

    def set_redo_threads(self, n):
        """How many processor threads this may use. Also while it is going on."""
        self.cfg["redo_threads"] = int(n)
        save_cfg(self.cfg)
        if self.redetecting:
            cv2.setNumThreads(redo_threads(self.cfg))

    def read_again(self, keys):
        """Read these pages (a dict as again_wait) when there is time: after cropping, and after new photos."""
        with self.again_lock:
            left = self._again_left()
            if not left:
                self.again_total = 0
            self.again_total += len(set(keys) - left)          # one that was cropped better after it was read is still the same page
            self.again_wait.update(keys)
            for k in keys:
                self.again_level.pop(k, None)
            self.queued.update(keys)
            self.again_held.difference_update(keys)
        self.no_deep(keys)
        if len(self.again_wait) > 5 and not self.redetecting:     # the deep read waits until it is done: its memory (2 GB) is of more use here
            self.deep.make_room()
        self._feed_again()

    def no_deep(self, keys):
        """Their text is about to be replaced: the deep read need not bother. They come back to it once they have been read."""
        for prefix, n in keys:
            self.deep.cancel(prefix, n)
            self.deep_tried.discard((prefix, n))

    def _feed_again(self):
        with self.again_lock:
            while self.again_wait and not self.redetecting and not self._stopping and not self.svc.broken and self.svc.pending < AHEAD:
                (prefix, n), rot = self.again_wait.popitem(last=False)
                path = page_path(self.cfg["base_dir"], prefix, n)
                if path.exists():                              # it may have been discarded meanwhile
                    self.again_now.add((prefix, n))
                    self.submit_ocr(prefix, n, str(path), force_rot=rot, force=True, threads=redo_threads(self.cfg))
                else:
                    self.queued.discard((prefix, n))

    def _again_done(self, key):                                # reader thread: a page came back
        with self.again_lock:
            last = key in self.again_now and not self.again_wait and len(self.again_now) == 1 and not self._levelling()
            self.again_now.discard(key)
            total = self.again_total
        if last and total > 1:
            self.ev.put({"type": "info", "text": f"{total} pages have been read again.", "level": "ok"})
        self._feed_again()

    def _levelling(self):
        """The pages being cropped better. It takes seconds: one that is not back in a minute and a half was changed or discarded meanwhile."""
        with self.again_lock:
            for k in [k for k, since in self.again_level.items() if time.time() - since > 90]:
                self.again_level.pop(k, None)
            return set(self.again_level)

    def _again_left(self):
        """The pages that are not done yet: waiting, with the reader, or being cropped better."""
        with self.again_lock:
            return set(self.again_wait) | self.again_now | self._levelling()

    def _again_forget(self, key):
        """This page is not to be read again after all, or is being read now."""
        with self.again_lock:
            self.again_wait.pop(key, None)
            self.again_now.discard(key)

    def redo_state(self):
        """How far it is: {"step": "crop", "back" (being undone) or "read", "done", "total", "left" (seconds, or None), "can_stop",
        "stopping"}, or None if nothing is being done again."""
        r = self.redoing
        if r:
            return {"step": "crop" if r["can_stop"] else "back", "done": r["done"], "total": r["total"], "left": self.crop_left(),
                    "can_stop": r["can_stop"] and not self.stop_redetect, "stopping": r["can_stop"] and self.stop_redetect}
        with self.again_lock:
            wait, left = len(self.again_wait), len(self._again_left())
            if self.svc.broken or not left:
                return None
            return {"step": "read", "done": max(0, self.again_total - left), "total": self.again_total, "left": left * self.ocr_avg,
                    "can_stop": bool(wait), "stopping": not wait}

    def stop_redoing(self):
        """Stop cropping after the photo it is on (those done are still read), or stop reading after the page it is on."""
        if self.redetecting:
            self.stop_redetect = True
        else:
            with self.again_lock:
                left = list(self.again_wait)
                self.again_wait.clear()
                self.queued.difference_update(left)
                unread = [k for k in left if self.hub.get(*k) is None]
                self.again_held.update(unread)
                self.again_total -= len(left)
            if left:
                self._log(f"Stopped reading again. {len(left)} page{'s were' if len(left) != 1 else ' was'} not done" + (
                    f"; {len(unread)} of them ha{'ve' if len(unread) != 1 else 's'} no text now, and will be read when you next start PageTurner. To read them "
                    "now: settings menu, Crop and read again, Only the pages with no text." if unread else ": the text is as it was."))
            self.deep_backlog()
        self.work.emit(self.work_list())
