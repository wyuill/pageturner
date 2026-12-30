"""The controller's part for the fast reader: sending it pages, storing what it read, and the text test on the live picture."""
import threading
import time
from pathlib import Path

from pageturner import ocr
from pageturner import wordlist
from pageturner.pages import file_no, load_meta, page_path
from pageturner.settings import save_cfg


class Reading:
    """Mixed into Controller."""

    @property
    def ocr_waiting(self):
        """Pages waiting for the reader (not counting a live-picture text test)."""
        return max(0, self.svc.pending - (1 if self.live_ocr_busy else 0)) + len(self.again_wait)

    # ------------------------------------------------------------------ waiting until a page has been edited
    def read_later(self, prefix, n):
        """A page you are changing (turning, cropping, brightness) is read once you have stopped, or moved to another page, not
        after every change."""
        wait = float(self.cfg.get("edit_read_seconds", 6))
        key = (prefix, n)
        self.queued.discard(key)
        self.ocr_failed.discard(key)
        self._again_forget(key)
        if wait <= 0:
            self.edit_wait.pop(key, None)
            self._read_edited(key)
        else:
            self.edit_wait[key] = time.time() + wait
            self._edit_timer.start()

    def read_edited(self, now=False):
        """Send what is due to the reader. now: all of them."""
        here = (self.eng.prefix, self.sel)
        for key, due in list(self.edit_wait.items()):
            if now or key != here or time.time() >= due:
                del self.edit_wait[key]
                self._read_edited(key)
        if not self.edit_wait:
            self._edit_timer.stop()

    def _read_edited(self, key):
        path = page_path(self.cfg["base_dir"], *key)
        if not path.exists():                        # discarded meanwhile
            return
        m = load_meta(self.cfg["base_dir"], *key)
        self.submit_ocr(*key, str(path), force_rot=m.get("rotation") if m.get("rotation_set") else None, force=True)
        if key[0] == self.eng.prefix and key[1] in self.pages:
            self.page_updated.emit(key[1])

    # ------------------------------------------------------------------ OCR
    def _on_saved(self, prefix, n, path, level, codes):         # worker thread
        # many are being cropped again: they are read when that is done. Or one of them has been read, and levelled for it
        again = self.redetecting or (prefix, n) in self.again_level
        after = (prefix, n) in self.read_after
        self.read_after.discard((prefix, n))
        by_hand = (prefix, n) in self.hand_edits
        self.hand_edits.discard((prefix, n))
        if by_hand and not again and (self.cfg.get("auto_ocr", True) or after) and "blurry" not in codes:
            self.ev.put({"type": "call", "fn": lambda: self.read_later(prefix, n)})
            return
        if (self.cfg.get("auto_ocr", True) or again or after) and "blurry" not in codes:
            m = load_meta(self.cfg["base_dir"], prefix, n)
            rot = m.get("rotation") if m.get("rotation_set") else None
            self.read_again({(prefix, n): rot}) if again else self.submit_ocr(prefix, n, path, force_rot=rot, force=True)
        else:
            self.again_level.pop((prefix, n), None)

    def submit_ocr(self, prefix, n, path, force_rot=None, force=False, threads=0):
        if force:                                    # asked for by hand (or a new photo): always try again
            self.queued.discard((prefix, n))
            self.ocr_failed.discard((prefix, n))
            if not threads:                          # now, and not when its turn comes among those done again
                self._again_forget((prefix, n))
        if (prefix, n) not in self.queued:
            self.queued.add((prefix, n))
            self.photo_read[(prefix, n)] = self._taken(path)
            # the page's own brightness / contrast settings (from Review) are used for reading too
            adjust = load_meta(self.cfg["base_dir"], prefix, n).get("adjust") if prefix != "__live__" else None
            tidy = self.eng.to_tidy(prefix, n) if prefix != "__live__" else None
            whole = self.eng.may_uncrop(prefix, n) if prefix != "__live__" else None
            self.svc.submit(prefix, n, path, force_rot=force_rot, adjust=adjust, **({"tidy": tidy} if tidy else {}),
                            **({"whole": str(whole)} if whole else {}), **({"threads": threads} if threads else {}))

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
            self.ev.put({"type": "info", "text": err, "level": "problem" if self.svc.broken else "check", "stay": self.svc.broken})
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
        if (prefix, n) in self.edit_wait:                  # changed again while it was being read: this is of the old picture
            return
        with self.numbers_lock:
            self._store_ocr(prefix, n, path, taken, res, err)
        self._again_done((prefix, n))

    def _store_ocr(self, prefix, n, path, taken, res, err):
        now = self._taken(path)
        if now is None or taken not in (None, now):
            return                                       # discarded, taken again or split while it was being read
        if err:
            if err == ocr.GAVE_UP:
                self.ocr_failed.add((prefix, n))
                self.ev.put({"type": "info", "text": f"{self.eng.named(prefix, n)}: {err}", "level": "check"})
            elif ocr.short_of_memory(err) and self.short_tries.get((prefix, n), 0) < 3:       # later, when there may be some again
                self.short_tries[(prefix, n)] = self.short_tries.get((prefix, n), 0) + 1
                self.deep.make_room()
                self.again_level[(prefix, n)] = time.time()        # it is still to be done
                m = load_meta(self.cfg["base_dir"], prefix, n)
                rot = m.get("rotation") if m.get("rotation_set") else None
                self.ev.put({"type": "call", "fn": lambda: self.read_again({(prefix, n): rot})})
            elif err not in self.seen_errors:
                self.seen_errors.add(err)
                why = "the computer had no memory left. To try again: Check photos, \u2026 beside Pages, Read text on unread pages" if ocr.short_of_memory(err) else err
                self.ev.put({"type": "info", "text": f"{self.eng.named(prefix, n)}: its text could not be read: {why}", "level": "check"})
            return
        self.short_tries.pop((prefix, n), None)
        self.ocr_avg = 0.7 * self.ocr_avg + 0.3 * float(res.get("seconds") or self.ocr_avg)
        self.cfg["ocr_seconds"] = round(self.ocr_avg, 1)             # saved with the other settings
        better, elsewhere = res.pop("tidy", None), res.pop("text_outside", False)
        try:
            if better and better.get("error") and better["error"] not in self.seen_errors:
                self.seen_errors.add(better["error"])
                self.ev.put({"type": "info", "text": f"{self.eng.named(prefix, n)} could not be looked at for a better crop: {better['error']}", "level": "check"})
            if (prefix, n) in self.again_now:
                self.again_level[(prefix, n)] = time.time()        # before it is asked for: it is done on another thread
            self.read_after.add((prefix, n))                       # the same, for a page read because you asked
            if self.eng.tidy(prefix, n, res, better and better["sheet"]):
                return                                   # it is being cropped better, and read again after that
            if elsewhere and self.eng.uncrop(prefix, n):
                return                                   # the whole photo is used instead, and read
            self.read_after.discard((prefix, n))
            self.again_level.pop((prefix, n), None)
            self.hub.add(prefix, n, path, res)
            self.ev.put({"type": "match", "prefix": prefix, "n": n, "fresh": True})
        except Exception as ex:
            self.ev.put({"type": "info", "text": f"{self.eng.named(prefix, n)}: its text could not be stored: {ex}", "level": "check"})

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

    def ocr_backlog(self, quiet=False):
        if self.hub.loading:                         # pages whose text is still being loaded are not unread
            self._backlog_wanted = True
            return
        base, prefix, todo = Path(self.cfg["base_dir"]), self.eng.prefix, {}
        if not quiet:                                # asked for
            self.again_held.clear()
        busy = lambda key: key in self.edit_wait or key in self.queued or key in self.ocr_failed or key in self.again_held
        for n, p in list(self.pages.items()):          # this piece: pages read with the old % read measure
            pg = self.hub.get(prefix, n)
            if pg and not pg["ocr"].get("rv") and not busy((prefix, n)):
                todo[(prefix, n)] = p["path"], p["rotation"] if p["rotation_set"] else None
        for d in sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("_")) if base.exists() else []:
            for f in sorted(d.glob("*.jpg")):
                key = (d.name, file_no(d.name, f.name))
                if key[1] is not None and self.hub.get(*key) is None and not busy(key):
                    todo[key] = f, None
        count = len(todo)
        if count > 5:                                # so many that they should not hold up new photos, or take the whole computer
            self.read_again({key: rot for key, (_path, rot) in todo.items()})
        else:
            for key, (path, rot) in todo.items():
                self.submit_ocr(*key, path, force_rot=rot)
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
        paused = self.cfg.pop("deep_paused", False)           # a choice made here ends a pause
        if level == was:
            if paused:
                save_cfg(self.cfg)
                self.deep.held.clear()
            return
        self.cfg["auto_ocr"] = level != "off"
        self.cfg["deep_read"] = level == "deep"
        save_cfg(self.cfg)
        self._log({"off": "Reading is off: pages are not read.",
                   "light": "Quick reading: each page is read as it is saved.",
                   "deep": "Deep reading: each page is read as it is saved, and then the hard parts again."}[level])
        if level == "off" or (level == "light" and was == "deep"):
            self.deep.cancel_all()                           # nothing more for the deep read to do
            self.deep_tried.clear()
        if level != "off" and was == "off":
            threading.Thread(target=self.ocr_backlog, daemon=True).start()
        if level == "deep":
            self.deep_backlog()
        self.deep_queue.emit(self.deep.pending(), self.deep_state())

    def deep_switch(self):
        """The deep read's switch in the signs at the top: True (on), False (paused there), or None: no switch, as it
        was not chosen (Don't read or Quick read) or is not installed."""
        level = self.text_level()
        if level == "deep":
            return None if self.deep_state() == "not installed" else True
        return False if level == "light" and self.cfg.get("deep_paused") else None

    def pause_deep(self, pause):
        """Pause the deep read, or carry on. While paused, Take photos says Quick read."""
        if not pause:
            if self.deep_switch() is False:
                self.set_text_level("deep")
        elif self.deep_switch():
            self.cfg.update(deep_read=False, deep_paused=True)
            save_cfg(self.cfg)
            self.deep.hold()
            self.deep_tried.clear()                           # other pieces' pages are handed over again later
            self._log("Deep read paused. Pages are still read as they are saved.")
            self.deep_queue.emit(self.deep.pending(), self.deep_state())
        self.work.emit(self.work_list())

    def set_deep(self, on):
        """Switch only the deep read on or off: whether new pages are read by themselves stays as it is."""
        if self.cfg.get("auto_ocr", True):
            self.set_text_level("deep" if on else "light")
        elif bool(on) != self.cfg.get("deep_read", True):
            self.cfg.pop("deep_paused", None)
            self.cfg["deep_read"] = bool(on)
            save_cfg(self.cfg)
            self._log("Deep read is on: the hard parts of pages that have been read are read again." if on else "Deep read is off.")
            if on:
                self.deep_backlog()
            else:
                self.deep.cancel_all()
                self.deep_tried.clear()
            self.deep_queue.emit(self.deep.pending(), self.deep_state())

    def to_read(self, n):
        """Whether page n is waiting to be read, or being read, or will be as soon as its new crop is saved."""
        key = (self.eng.prefix, n)
        return key in self.queued or key in self.read_after or key in self.again_wait or key in self.edit_wait

    def reread(self, n=None):
        n = n or self.sel
        p = self.pages.get(n)
        if not p:
            return
        self.deep_as_before(n)
        self.hub.discard(self.eng.prefix, n)
        self.deep.cancel(self.eng.prefix, n)
        p.update(ocr_status=None, summary="", readable=None)
        self.submit_ocr(self.eng.prefix, n, p["path"], force_rot=p["rotation"] if p["rotation_set"] else None, force=True)
        self.page_updated.emit(n)
        self._log(f"Reading the text on page {n} again...")

    def reread_after_edit(self, n):
        """The same, for a page you have just changed: once you have finished with it."""
        p = self.pages.get(n)
        if not p:
            return
        self.deep_as_before(n)
        self.hub.discard(self.eng.prefix, n)
        self.deep.cancel(self.eng.prefix, n)
        p.update(ocr_status=None, summary="", readable=None)
        self.read_later(self.eng.prefix, n)
        self.page_updated.emit(n)
