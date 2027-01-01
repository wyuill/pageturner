"""The controller's part for changing pages, one or all: retake, keep, discard, turn, crop, and finding the edges again."""
import ctypes
import os
import threading
import time

import cv2

from pageturner import results
from pageturner.page_rules import keeps_whole, piece_rules
from pageturner.pages import load_meta, next_rotation, page_path, update_meta
from pageturner.settings import redo_threads


class Changing:
    """Mixed into Controller."""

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
        try:
            moved, shots = self.eng.discard_page(n), []
        except OSError as e:
            self._log(f"Page {n} was not discarded: another program is using its picture ({e.strerror or e}). Try again in a moment.", "check")
            return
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

    def rotate(self, n=None, back=False):
        """A quarter turn clockwise; back: the other way."""
        if self._wait_for_redetect():
            return
        n = n or self.sel
        p = self.pages.get(n)
        if not p:
            return
        turned = next_rotation(p["rotation"], back)
        if not self._set_meta(n, rotation=turned, rotation_set=True):
            return
        p["rotation"], p["rotation_set"] = turned, True
        self.page_updated.emit(n)
        self.selected.emit(n)
        self.reread_after_edit(n)
        if self.sel == n:
            self.selected.emit(n)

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
        from pageturner import adjust as adj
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
            self.reread_after_edit(n)

    def recrop(self, n, quad=None, crop=True, whole_file=False):
        """quad: corner points in original-photo pixels (None = detect again). crop=False: use the whole photo.
        whole_file: find the edges, but don't crop down to one sheet."""
        if self._wait_for_redetect():
            return
        self._read_after_crop(n)
        if self.eng.recrop(n, quad=quad, crop=crop, whole_file=whole_file):
            self._log(f"Page {n}: " + ("using your outline" if quad is not None else "using the whole photo" if not crop else
                                       "cropping to the whole file" if whole_file else "finding the edges again") + "...")

    def _read_after_crop(self, n):
        """The crop of a page is being changed by hand. If it had been read, it is read again, also when pages are not read by
        themselves: its text is of the old picture. The same goes for the other page of the photo."""
        prefix = self.eng.prefix
        both = {n, *self.eng.made_from_same_photo(prefix, n, load_meta(self.cfg["base_dir"], prefix, n))}
        self.read_after |= {(prefix, k) for k in both if self.hub.get(prefix, k) or (prefix, k) in self.queued}
        self.hand_edits |= {(prefix, k) for k in both}
        for k in both:
            self.edit_wait.pop((prefix, k), None)          # its picture is about to change
            self.deep_as_before(k)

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
        if self._wait_for_redetect():
            return
        self._read_after_crop(n)
        if not self.eng.recrop(n, quad=quad, crop=crop, whole_file=bool(m.get("whole_file"))):
            return
        self.crop_wanted[n] = crop
        self._log(f"Page {n}: " + ("using the whole photo" if not crop else "using your outline" if quad else "finding the edges again") + "...")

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

    def redetect_preview(self, n, by_hand=False):
        """(current page path, proposed picture, current warnings, proposed warnings) for page n. by_hand: see redetect_all."""
        from pageturner.image_checks import load_upright
        meta = load_meta(self.cfg["base_dir"], self.eng.prefix, n)
        orig = self.eng.original_of(n, meta)
        img = load_upright(orig) if orig else None
        if img is None:
            return None
        was = {**meta, "whole_file": False} if by_hand else meta
        read = self.eng.read_says(n, was, img, self._as_read(self.eng.prefix, n)) or {}
        read.pop("again", None)
        found = self.eng.analyse(self.eng.prefix, img, crop=False if keeps_whole(meta) and not by_hand else None, **read)
        rules = self.eng.settings()
        return (str(page_path(self.cfg["base_dir"], self.eng.prefix, n)), found["flat"],
                piece_rules(meta.get("codes") or [], rules), piece_rules(found["codes"], rules))

    def _as_read(self, prefix, n):
        pg = self.hub.get(prefix, n)
        return results.as_read(pg) if pg else None

    def redetect_all(self, only=None, more=False, by_hand=False):
        """Find the edges again on every page of the piece, or on only = {piece: pages}, in the background. more: these are left over
        from the last time, and are undone together with that. by_hand: also replace the crops you made by hand."""
        todo = {k: ns for k, ns in ({self.eng.prefix: self.eng.redetect_candidates(self.pages, by_hand=by_hand)} if only is None else only).items() if ns}
        total = sum(map(len, todo.values()))
        if not total or self.redetecting:
            return
        if self.eng.working or not self.eng.jobs.empty():
            self._log("A photo is still being processed. Try cropping again in a moment.", "check")
            return
        if self.eng.running:
            self.stop_capture()
        if not more:
            self.eng.forget_undo()
        self.redid_by_hand = by_hand
        self.deep.make_room()
        self.no_deep([(piece, n) for piece, ns in todo.items() for n in ns])

        def go():
            done = tried = 0
            try:
                for prefix in sorted(todo, key=lambda k: (k != self.eng.prefix, k)):              # the open piece first
                    ns, before = todo[prefix], tried
                    tried += len(ns)
                    done += len(self.eng.redetect(ns, prefix=prefix, stop=lambda: self.stop_redetect or self._stopping,
                                                  text_of=lambda n, prefix=prefix: self._as_read(prefix, n),
                                                  progress=lambda d, _t, before=before: self.redoing.update(done=before + d), more=more, by_hand=by_hand))
                    if self.stop_redetect or self._stopping:
                        break
            finally:
                self.ev.put({"type": "call", "fn": lambda: self._redetected(done, total)})
        self._redetect_on("Cropping again", total, go, can_stop=True)
        self._log(f"Cropping {total} photo(s) again. To see how far it is, or stop it, choose Crop and read again in the settings menu.")
        self.redo_started.emit()

    def _redetect_on(self, text, total, go, can_stop=False):
        """Do something to many pages on another thread. Nothing else changes them meanwhile (see _wait_for_redetect)."""
        self.redetecting, self.stop_redetect = True, False
        self.redoing = {"text": text, "done": 0, "total": total, "since": time.time(), "can_stop": can_stop}
        self.work.emit(self.work_list())

        def run():
            if os.name == "nt":                                    # after the window (not lower: see name_index.py)
                ctypes.windll.kernel32.SetThreadPriority(ctypes.c_void_p(ctypes.windll.kernel32.GetCurrentThread()), -2)
            usual = cv2.getNumThreads()
            cv2.setNumThreads(redo_threads(self.cfg))
            try:
                go()
            finally:
                cv2.setNumThreads(usual)
        self._redetect_thread = threading.Thread(target=run, daemon=True, name="redetect")
        self._redetect_thread.start()

    def crop_left(self):
        """Seconds of cropping left, or None if it is too early to say."""
        r = self.redoing
        return (r["total"] - r["done"]) * (time.time() - r["since"]) / r["done"] if r and r["done"] else None

    def _redone(self):
        self.redetecting, self.redoing = False, None
        self.work.emit(self.work_list())

    def _redetected(self, count, total):
        self._redone()
        self._log(f"Edges found again on {count} photo(s)" + (f" of {total}. You stopped it: the others are as they were" if self.stop_redetect else "")
                  + ". To undo it: settings menu, Crop and read again.", "ok")
        self.redetect_done.emit(count)
        self._feed_again()
        self.work.emit(self.work_list())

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
        metas = {k: load_meta(base, *k) for k in back}
        self.read_again({k: m.get("rotation") if m.get("rotation_set") else None for k, m in metas.items()})
        self.pages_reset.emit()
        self.selected.emit(self.sel)
        self._log(f"Put back {len(back)} page(s) as they were before cropping again.", "ok")
