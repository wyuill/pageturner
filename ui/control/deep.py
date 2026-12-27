"""The controller's part for the deep read (see deep_read.py): its queue, what it found, possible matches, and how far all the
background work has got."""
import time
from pathlib import Path

import deep_read
import results
from pages import load_meta, update_meta


class DeepReading:
    """Mixed into Controller."""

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
