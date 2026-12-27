"""The controller's part for the fast reader: sending it pages, storing what it read, and the text test on the live picture."""
import threading
import time
from pathlib import Path

import ocr
import wordlist
from pages import file_no, load_meta
from settings import save_cfg


class Reading:
    """Mixed into Controller."""

    @property
    def ocr_waiting(self):
        """Pages waiting for the reader (not counting a live-picture text test)."""
        return max(0, self.svc.pending - (1 if self.live_ocr_busy else 0))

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
