"""The controller's part for findings (see findings.py): saving them, finding the page of a source, and the pages about a subject."""
from pageturner import dates
from pageturner import entities
from pageturner import language_models
from pageturner import places
from pageturner import where
from pageturner.findings import FindingsStore, one_line
from pageturner.notes import clean_tags, new_uid
from pageturner.pages import load_meta, page_path


class Finding:
    """Mixed into Controller."""

    def place_finder(self):
        """For putting places on the map (where.py), or None until the list of places has been downloaded."""
        spots = language_models.path(self.cfg, "places")
        if not spots:
            return None
        if not self._places or self._places[0] != spots:
            self._places = spots, where.Finder(places.Gazetteer(spots))
        return self._places[1]

    def places_used(self):
        """Every place written in a finding."""
        return sorted({r.get("place", "") for s in self.findings.ids() for r in self.findings.get(s)["findings"]} - {""}, key=str.lower)

    def place_for(self, prefix, n, text=""):
        """The place to suggest for a finding: the one named in the words chosen, else the page's own if it has only one. Else ""."""
        found = [(name.label, m[6]) for name in self.names.names if name.kind == "place" for m in name.mentions if (m[0], m[1]) == (prefix, n)]
        words = text.casefold()
        chosen = {label for label, said in found if words and said.casefold() in words}
        found = chosen or {label for label, _said in found}
        return found.pop() if len(found) == 1 else ""

    def _findings_start(self):
        self._places = None
        self.findings = FindingsStore(self.cfg, on_error=lambda t: self._log(t, "problem", stay=True))
        self.findings_waiting = {}        # (save folder, subject) -> fields typed that could not be saved yet
        self._copies = set()              # subjects whose .md copy is out of date
        self._page_by_id = {}             # (piece, page id) -> its number now, looked up once

    # ------------------------------------------------------------ subjects
    def subject(self, sid):
        """A subject, with what you typed that could not be saved yet; None if there is none, or it cannot be read just now."""
        if not sid or not self.findings.path(sid).exists() or not self.findings.readable(sid):
            return None
        return {**self.findings.get(sid), **self.findings_waiting.get((self.cfg["base_dir"], sid), {})}

    def subjects(self):
        """[(id, subject)] by name."""
        found = [(s, d) for s in self.findings.ids() if (d := self.subject(s))]
        return sorted(found, key=lambda x: (x[1]["name"].casefold(), x[0]))

    def new_subject(self, name, kind="other", link=None):
        """Returns its id: that of the subject already called this, if there is one. None if it could not be saved."""
        sid = self.findings.find(name)
        if sid is None:
            try:
                sid = self.findings.create(name, kind, link)
            except OSError as e:
                self._log(f"The subject was not saved ({e}). Try again in a moment.", "problem")
                return None
            self._found(sid)
        return sid

    def set_subject(self, sid, **fields):
        """Save changes to a subject. As with notes, what cannot be saved just now is kept and tried again. Returns whether it is saved."""
        key = (self.cfg["base_dir"], sid)
        fields, why = {**self.findings_waiting.get(key, {}), **fields}, "the file cannot be read just now"
        try:
            ok = self.findings.update(sid, **fields)
        except OSError as e:
            ok, why = False, str(e)
        if ok:
            self.findings_waiting.pop(key, None)
        elif not self.findings.path(sid).exists():        # taken away, or another save folder: nowhere to keep it
            self.findings_waiting.pop(key, None)
            self._log(f"What you typed about the subject was not saved: {why}.", "problem", stay=True)
            return False
        else:
            if key not in self.findings_waiting:
                self._log(f"Your findings could not be saved yet ({why}). They are kept, and PageTurner goes on trying.", "problem", stay=True)
            self.findings_waiting[key] = fields
            self._notes_retry.start()
        self._found(sid, shown=set(fields) <= {"text"})
        return ok

    def _try(self, sid, do):
        """Do something to a subject's file. Returns whether it was done, and says so if it was not."""
        try:
            if do() is not False:
                self._found(sid)
                return True
            why = "its file cannot be read just now"
        except OSError as e:
            why = str(e)
        self._log(f"That was not saved ({why}). Try again in a moment.", "problem")
        return False

    def _found(self, sid, shown=False):
        """A subject has changed. shown: what changed is on the screen already, as it was typed there."""
        self._copies.add(sid)
        self._copy_timer.start()
        if not shown:
            self.findings_changed.emit(sid)

    def save_finding(self, sid, row):
        """Add a finding or change one. Returns its id, or None if it was not saved."""
        row = {**row, "id": row.get("id") or new_uid()[:8], "tags": clean_tags(row.get("tags", []))}
        return row["id"] if self._try(sid, lambda: self.findings.save_row(sid, row)) else None

    def remove_finding(self, sid, rid):
        return self._try(sid, lambda: self.findings.remove_row(sid, rid))

    def delete_subject(self, sid):
        done = self._try(sid, lambda: self.findings.delete(sid))
        if done:
            self.findings_waiting.pop((self.cfg["base_dir"], sid), None)
        return done

    def restore_subject(self, sid):
        return self._try(sid, lambda: self.findings.restore(sid))

    def write_copies(self):
        """Bring the copies to read (.md) up to date. One that is open in another program is written next time: it is only a copy."""
        for sid in list(self._copies):
            try:
                if self.findings.path(sid).exists():
                    self.findings.write_copy(sid, self.page_of)
                self._copies.discard(sid)
            except OSError:
                pass

    def all_tags(self):
        """Every tag used, on a page or on a finding."""
        return sorted(clean_tags(self.notes.all_tags() + self.findings.tags()), key=str.lower)

    # ------------------------------------------------------------ pages
    def page_of(self, source):
        """The number the page of a source has now, or None if it is not a page here (any more)."""
        prefix, uid = source.get("prefix"), source.get("uid")
        if not prefix or not uid:
            return None
        joined = self.notes.doc(prefix)["joined"]
        for _ in range(20):                                  # its page became part of another
            uid = joined.get(uid, uid)
        if prefix == self.eng.prefix:
            if self.pages.get(self._page_by_id.get((prefix, uid)), {}).get("uid") != uid:
                self._page_by_id.update({(prefix, p["uid"]): n for n, p in self.pages.items() if p.get("uid")})
            n = self._page_by_id.get((prefix, uid))
            return n if self.pages.get(n, {}).get("uid") == uid else None
        if (prefix, uid) not in self._page_by_id:
            base, n = self.cfg["base_dir"], source.get("n")
            if n is None or load_meta(base, prefix, n).get("uid") != uid or not page_path(base, prefix, n).exists():
                n = next((k for k, u in self._uids_of(prefix).items() if u == uid), None)
            self._page_by_id[(prefix, uid)] = n
        return self._page_by_id[(prefix, uid)]

    def as_source(self, prefix, n):
        """The source that is this page."""
        uid, cite = self._page_id(prefix, n, create=True), self.citation_for([n], prefix)
        return {"cite": cite, "prefix": prefix, "uid": uid, "n": n} if uid else {"cite": cite}      # its record cannot be read just now

    def date_for(self, prefix, n, text=""):
        """The date to suggest for a finding: the first in the words chosen, else the page's own if it has only one. Else ""."""
        found = dates.find_dates(text)
        if found:
            return dates.label(found[0][0])
        pg = self.hub.get(prefix, n)
        on_page = {d for d, *_ in dates.index([(prefix, n, pg["ocr"]["lines"])])} if pg else ()
        return dates.label(on_page.pop()) if len(on_page) == 1 else ""

    def pages_tagged(self, tag):
        """[(piece, n)] of the pages with a tag, in order."""
        tag = one_line(tag).lower()
        return sorted(k for k, tags in self.page_tags().items() if tag in (t.lower() for t in tags))

    # ------------------------------------------------------------ what a subject is linked to
    def link_to(self, name):
        """How a name found (or a tag) is remembered as what a subject is about: with its spellings, as it may be called something else later."""
        keys = sorted({entities.form_key(name.kind, f) for f in [name.label, *name.forms]})
        return {"kind": name.kind, "label": name.label, "keys": keys}

    def linked_names(self, link):
        """The names a subject is about: the one called the same, else those with any of its spellings, whatever they are called now."""
        if not link:
            return []
        names, label = self.names.names, entities.fold(link["label"])
        same = [n for n in names if n.kind == link["kind"] and entities.fold(n.label) == label]
        keys = set(link.get("keys", ()))
        return same or [n for n in names if n.kind != "date" and keys & {entities.form_key(link["kind"], f) for f in [n.label, *n.forms]}]

    def linked_mentions(self, link):
        """Every mention of what a subject is about. Tags are looked up as they are, so they need no search for names."""
        if link and link["kind"] == "tag":
            t = one_line(link["label"])
            tagged = [(p, n, "tag", 0, 0, len(t), t) for p, n in self.pages_tagged(t)]
            if tagged:
                return tagged
        return [m for name in self.linked_names(link) for m in name.mentions]

    def pages_used(self, subject):
        """{(piece, n)} of the pages that are in a subject's findings, or that you left out."""
        sources = [r["source"] for r in subject["findings"]] + subject["left_out"]
        return {(s["prefix"], n) for s in sources if (n := self.page_of(s)) is not None}
