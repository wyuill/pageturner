"""The controller's part for the deep read (see deep_read.py): its queue, what it found, possible matches, and how far all the
background work has got."""
import time
from pathlib import Path

from pageturner import deep_read
from pageturner import ocr
from pageturner import results
from pageturner.pages import load_meta, update_meta


class DeepReading:
    """Mixed into Controller."""

    # ------------------------------------------------------------------ deep read (see deep_read.py)
    def _deep_can_run(self):
        """The deep read only works while the fast reader has nothing to do, so new pages are read first, and not while pages are
        being cropped or read again."""
        return self.svc.pending == 0 and not self.redetecting and not self.again_wait and not self.exporting and not self.hub.loading and time.time() >= self.settled

    def _deep_can_ask(self):
        """An area you drew on the photo doesn't wait for the fast reader, only for what needs all of the memory."""
        return not self.redetecting and not self.exporting and not self.hub.loading

    @staticmethod
    def not_deep_read(pg):
        """The page has not been deep read (apart from areas you asked for)."""
        return "deep" not in pg or bool(pg["deep"].get("part"))

    def ask_area(self, prefix, n, box):
        """Deep read the area drawn on the photo of a page. box: fractions of the page as it is shown. Returns whether it will be."""
        pg, ref = self.hub.get(prefix, n), self.page_ref(prefix, n)
        page = f"page {n}" if prefix == self.eng.prefix else f"page {n} of {prefix}"
        why = ("the text of the page has to be read first: in Check photos, press \u00b7\u00b7\u00b7 under the photo, Read the text again" if not pg or not pg["ocr"].get("rv") else
               "the deep reader is not installed. See Settings, Reading the text" if not self._deep_installed() else
               "the deep reader has stopped. Restart PageTurner to try again" if self.deep.broken else "")
        if why:
            self._log(f"The area of {page} was not read: {why}.", "check")
            return False
        rot = pg["ocr"].get("rotation", "none")
        # the page is shown turned as ref says, which is how it was read unless it has just been turned
        band = deep_read.to_upright(ocr._unrotate(*box, ref["rotation"]), rot)
        self.deep.ask(prefix, n, ref["path"], pg["ocr"], [min(max(float(v), 0.0), 1.0) for v in band], adjust=ref.get("adjust"))
        self._log(f"Reading the area you chose on {page}" + (", as soon as the cropping is done." if self.redetecting else "..."))
        self.deep_queue.emit(self.deep.pending(), self.deep_state())
        if prefix == self.eng.prefix:
            self.page_updated.emit(n)
        else:
            self.text_changed.emit(prefix, n)
        return True

    def asked_boxes(self, prefix, n):
        """The areas asked for on a page and not read yet, as fractions of the unturned page."""
        bands = self.deep.asked(prefix, n)
        rot = (self.hub.get(prefix, n) or {"ocr": {}})["ocr"].get("rotation", "none") if bands else "none"
        return [ocr._unrotate(*b, rot) for b in bands]

    def deep_as_before(self, n):
        """Page n is about to be read again because you changed it. If it had been deep read, that is done again too."""
        pg = self.hub.get(self.eng.prefix, n)
        if pg and not self.not_deep_read(pg):
            self.deep_after.add((self.eng.prefix, n))

    def then_deep(self, n):
        """Whether page n is deep read once it has been read (again)."""
        key, state = (self.eng.prefix, n), self.deep_state()
        pg = self.hub.get(*key)
        return not state or state == "off" and (key in self.deep_after or bool(pg) and not self.not_deep_read(pg))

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
        again = (self.eng.prefix, n) in self.deep_after and self.deep_state() == "off"
        if not p or not pg or not pg["ocr"].get("rv") or self.deep_state() and not again:
            return
        self.deep_after.discard((self.eng.prefix, n))
        self.deep.submit(self.eng.prefix, n, p["path"], pg["ocr"], adjust=p.get("adjust"), first=first,
                         must=self.maybe_boxes(pg), extra=extra, anyway=again)

    @staticmethod
    def maybe_boxes(pg):
        """The lines with a possible (undecided) match: the deep read always reads these, to confirm or not."""
        return [results.hit_line(pg, h)["box"] for h in pg["match"]["hits"] if h["strength"] == "MAYBE"]

    def maybes_unread(self, pg):
        """A page deep read before its possible matches were known (a new word list, or read by an older version)."""
        rot = pg["ocr"].get("rotation", "none")
        return any(not deep_read.covers(pg.get("deep"), b, rot) for b in self.maybe_boxes(pg))

    def set_verdict(self, n, term, verdict, prefix=None):
        """Your decision on a possible match on page n: "yes" (it is a match), "no" (remove it) or None (undo).
        prefix: of another piece than the open one."""
        here = not prefix or prefix == self.eng.prefix
        prefix = prefix or self.eng.prefix
        p = self.pages.get(n) if here else None
        if not (p if here else self.hub.get(prefix, n)) or self._wait_for_redetect():
            return
        vs = dict(load_meta(self.cfg["base_dir"], prefix, n).get("verdicts") or {})
        if verdict:
            vs[term] = verdict
        else:
            vs.pop(term, None)
        page = f"Page {n}" if here else f"In {prefix}, page {n}"
        try:
            update_meta(self.cfg["base_dir"], prefix, n, verdicts=vs)
        except Exception as ex:
            self._log(f"{page}: could not save your decision ({ex})", "check")
            return
        pg = self.hub.set_verdicts(prefix, n, vs)
        if here:
            self._apply_ocr(p, pg)
        self._log({"yes": f"{page}: {term} accepted as a match.", "no": f"{page}: {term} removed (not a match).",
                   None: f"{page}: {term} is a possible match again."}[verdict], "hit" if verdict == "yes" else "info")
        self.text_changed.emit(prefix, n)
        if here:
            self.page_updated.emit(n)
            if self.sel == n:
                self.selected.emit(n)

    def work_list(self):
        """What is going on in the background, for the signs at the top of the window: [{"key", "on" (at work now),
        "off" (turned off, or not working), "text", "stop" (it can be stopped)}]. The times are rough."""
        from pageturner.ui.widgets.common import eta_text
        out = []

        def add(key, on, text, off=False, stop=False):
            out.append({"key": key, "on": bool(on), "off": off, "text": text, "stop": stop})
        r = self.redoing
        if r:
            left = "" if not r["done"] else ", " + eta_text(self.crop_left())
            stopping = r["can_stop"] and self.stop_redetect
            add("crop", True, f"{r['text']}: {r['done']} of {r['total']} done" + (". Stopping after this one" if stopping else left),
                stop=r["can_stop"] and not stopping)
        else:
            add("crop", False, "Cropping again: nothing waiting")
        wait, again = self.ocr_waiting, self.redo_state()
        again = again and again["step"] == "read" and again
        if self.hub.loading:
            add("read", True, f"Reading text: loading the text saved earlier ({len(self.hub.loaded)} of {self.hub.pieces} pieces)")
        elif self.redetecting and self.again_wait:       # more with each page cropped: no number to go by yet
            add("read", self.svc.pending, "Reading again: when the cropping is done")
        elif not self.cfg.get("auto_ocr", True) and not again:
            add("read", wait, "Reading text: turned off", off=True)
        elif again:                                      # in the same words as the window for it (redo_window.py)
            other = max(0, wait - len(self.again_wait) - len(self.again_now))
            add("read", True, f"Reading again: {again['done']} of {again['total']} pages done, {eta_text(again['left'])} left"
                + (f". Also {other} other page{'s' if other != 1 else ''} to read" if other else ""), stop=again["can_stop"])
        else:
            add("read", wait, f"Reading text: {wait} page{'s' if wait != 1 else ''} to go, {eta_text(wait * self.ocr_avg)}" if wait
                else "Reading text: nothing waiting")
        state, areas, others = self.deep_state(), self.deep.pending(), self.deep_elsewhere()
        here = self.deep.pending(self.eng.prefix)
        areas += others[0] if others else 0
        if self.deep_switch() is False and not areas:
            add("deep", False, "Deep read: paused", off=True)
        elif state and not areas:                        # what you asked for is read all the same
            add("deep", False, {"off": "Deep read: turned off", "not installed": "Deep read: not installed"}.get(
                state, "Deep read: stopped. See the activity list; restart PageTurner to try again"), off=True)
        elif areas or others is None and not self.hub.loading:
            now = self.deep.current
            text = f"Deep read: {areas} hard part{'s' if areas != 1 else ''} to go, {eta_text(wait * self.ocr_avg + self.deep.seconds_left() + others[1])}" \
                if others else "Deep read: counting the hard parts"
            if others and here and here != areas:
                text += f" ({here} in the open piece)"
            text += f". Now on {now[0]}, page {now[1]}" if now else ". Waiting for the fast reader, which can add more" if wait else ""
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
        add("translate", t, f"Translating {t[0]}: {t[1]} of {t[2]} sentences" if t and t[2] else f"Translating {t[0]}" if t else
            "Translation: nothing waiting")
        return out

    def page_queue(self, n):
        """Where page n of this piece is in the reading queues, for the line under its photo."""
        prefix = self.eng.prefix
        fast = self.svc.position(prefix, n)
        if fast is None and (prefix, n) in self.again_wait:
            fast = self.svc.pending + list(self.again_wait.copy()).index((prefix, n))
        out = {"fast": fast, "fast_eta": None if fast is None else (fast + 1) * self.ocr_avg, "deep": None}
        if self.deep_state() in ("", "off"):             # off: areas you asked for
            d = self.deep.position(prefix, n)
            if d:
                busy = 0 if self.deep.asked(prefix, n) else self.ocr_waiting * self.ocr_avg
                d["eta"] = busy + d["seconds"]
                out["deep"] = d
        return out

    def can_deep_now(self, n):
        """Whether "Deep read now" has something to do for page n: it has been read, not deep read, and is not on its way already."""
        prefix = self.eng.prefix
        pg = self.hub.get(prefix, n) if n in self.pages else None
        if not pg or not pg["ocr"].get("rv") or not self.not_deep_read(pg) or self.deep_state() not in ("", "off") or not self._deep_installed():
            return False
        return self.deep.current != (prefix, n) and not self.deep.hurried(prefix, n)

    def deep_now(self, n):
        """Deep read page n straight away, also while the deep read is off or paused."""
        if not self.can_deep_now(n):
            return
        prefix, p, pg = self.eng.prefix, self.pages[n], self.hub.get(self.eng.prefix, n)
        if not self.deep.hurry(prefix, n):
            self.deep.submit(prefix, n, p["path"], pg["ocr"], adjust=p.get("adjust"), must=self.maybe_boxes(pg), anyway=True)
            self.deep.hurry(prefix, n)                 # one with nothing hard on it is done already
        self._log(f"Deep reading page {n} now.")
        self.deep_queue.emit(self.deep.pending(), self.deep_state())
        self.page_updated.emit(n)

    def deep_backlog(self):
        """Pages of this piece that have been read but not deep read yet (e.g. after a restart). Pages of other
        pieces already queued stay queued, behind these."""
        self.deep.set_focus(self.eng.prefix)
        for n in sorted(self.pages, key=lambda n: (self.deep_outdated(self.hub.get(self.eng.prefix, n)), n)):
            pg = self.hub.get(self.eng.prefix, n)
            if not pg or self.deep.waiting(self.eng.prefix, n) is not None:
                continue
            if self.not_deep_read(pg) or self.deep_outdated(pg):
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
                    and (self.not_deep_read(pg) or self.deep_outdated(pg) or self.maybes_unread(pg))]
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
                                 must=self.maybe_boxes(pg), extra=not self.not_deep_read(pg) and not self.deep_outdated(pg))
                if self.deep.pending() or time.time() > until:
                    break

    def deep_elsewhere(self):
        """(hard parts, seconds) of the pages of other pieces that deep_other_pieces has still to hand over, or None while they are being
        counted: a little at a time, as there can be hundreds of pages."""
        if self.deep_state() or not self.cfg.get("deep_read_other", True):
            return 0, 0.0
        if self.hub.loading:
            return None
        with self.hub.lock:
            pages = [(k, pg) for k, pg in self.hub.pages.items() if k[0] != self.eng.prefix and k not in self.deep_tried and pg["ocr"].get("rv")]
        with self.deep.lock:
            queued = set(self.deep.jobs)
        parts, seconds, until, known, all_known = 0, 0.0, time.time() + .03, {}, True
        for k, pg in pages:
            now, was = (pg["ocr"], pg.get("deep"), pg["match"]), self._parts_known.get(k)
            if not was or any(a is not b for a, b in zip(now, was)):
                if time.time() > until:
                    all_known = False
                    continue
                whole = self.not_deep_read(pg) or self.deep_outdated(pg)
                bands = deep_read.plan_chunks(pg["ocr"], float(self.cfg.get("deep_read_conf", deep_read.POOR_CONF)), must=self.maybe_boxes(pg),
                                              poor_lines=whole) if whole or self.maybes_unread(pg) else []
                h = deep_read.line_height(pg["ocr"]) if bands else 0
                was = *now, len(bands), sum(deep_read.usual_seconds(b, h) for b in bands)
            known[k] = was
            if k not in queued:
                parts, seconds = parts + was[3], seconds + was[4]
        self._parts_known = known
        return (parts, seconds * self.deep.speed) if all_known else None

    def _on_deep(self, prefix, n, res):                         # deep-read thread
        try:
            with self.numbers_lock:
                asked = {i for i, c in enumerate(res["chunks"]) if c.get("asked")}
                extra, new = res.get("extra"), len(res["chunks"])
                pg = self.hub.add_deep(prefix, n, res)
                if pg:
                    was = len(results.as_read(pg, "deep")["chunks"]) - new if extra else 0       # they come after what was there
                    self.ev.put({"type": "deep", "prefix": prefix, "n": n, "asked": {i + was for i in asked}})
        except Exception as ex:
            self.ev.put({"type": "info", "text": f"{self.eng.named(prefix, n)}: its deep read could not be stored: {ex}", "level": "check"})

    def _on_deep_done(self, e):
        prefix, n = e["prefix"], e["n"]
        pg = self.hub.get(prefix, n)
        here = prefix == self.eng.prefix
        if not pg or (here and n not in self.pages):
            return
        if here:
            self._apply_ocr(self.pages[n], pg)
        page = f"Page {n}" if here else f"In {prefix}, page {n}"      # the activity list opens the right piece from this
        if e.get("asked"):
            read = [l["text"] for l in pg["deep"]["lines"] if l["chunk"] in e["asked"]]
            text = " ".join(read)
            self._log(f"{page}: the area you chose was read: " + (f"\u201c{text[:60]}{'\u2026' if len(text) > 60 else ''}\u201d" if read else
                      "nothing in it could be read with any certainty") + ". It is in the page text, marked \u25c6.", "ok" if read else "check")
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
            self._log(f"{page}: the deep read backs up the possible match {', '.join(sure)} - accept it in Check photos", "hit")
        self.text_changed.emit(prefix, n)
        if here:                                     # page numbers in the other signals are of the open piece
            self.page_updated.emit(n)
            if self.sel == n:
                self.selected.emit(n)
