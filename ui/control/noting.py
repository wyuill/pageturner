"""The controller's part for notes, tags, pins, citations, and items (the documents within a piece)."""
from pathlib import Path

import citation
import covers
import geometry
from notes import page_uid
from pages import half, load_meta, page_no, page_path


class Noting:
    """Mixed into Controller."""

    # ------------------------------------------------------------------ notes, tags and pins
    def uid(self, n, create=False):
        """The permanent id of page n of this piece (create=True gives one to a page saved by an older version)."""
        p = self.pages.get(n)
        if not p:
            return None
        if not p.get("uid") and create:
            p["uid"] = page_uid(self.cfg["base_dir"], self.eng.prefix, n)
        return p.get("uid")

    def uid_map(self):
        return {n: p["uid"] for n, p in self.pages.items() if p.get("uid")}

    def entry(self, n):
        return self.notes.entry(self.eng.prefix, self.uid(n))

    def has_notes(self, n):
        e = self.entry(n)
        return bool(e["note"].strip() or e["pins"])

    def _notes_saved(self, n):
        self.notes_changed.emit(n)
        self._notes_csv.start()

    def write_notes_csv(self):
        """notes.csv next to matches.csv: every piece's notes and pins."""
        root = Path(self.cfg["base_dir"]) / "_notes"
        if root.exists():
            self.notes.write_csv(Path(self.cfg["base_dir"]) / "notes.csv", sorted(f.stem for f in root.glob("*.json")),
                                 self._uids_of)

    def _uids_of(self, prefix):
        """{page number: uid} of any piece, from its files."""
        if prefix == self.eng.prefix:
            return self.uid_map()
        base = self.cfg["base_dir"]
        found = {}
        for f in (Path(base) / prefix / "_meta").glob(f"{prefix}_*.json"):
            n = page_no(f.stem[len(prefix) + 1:])
            if n is not None and page_path(base, prefix, n).exists():
                uid = load_meta(base, prefix, n).get("uid")
                if uid:
                    found[n] = uid
        return found

    def update_notes(self, n, uid=None, **changes):
        """Set a page's note, tags or needs_review. uid: the page it was typed for, in case the number has since
        been reused."""
        uid = uid or self.uid(n, create=True)
        if uid:
            self.notes.update(self.eng.prefix, uid, n, **changes)
            self._notes_saved(n)

    def tags_of(self, prefix, n):
        """The tags of a page of any piece."""
        if prefix == self.eng.prefix:
            return self.entry(n)["tags"]
        return self.notes.entry(prefix, load_meta(self.cfg["base_dir"], prefix, n).get("uid"))["tags"]

    def set_tags(self, prefix, n, tags):
        """Tag a page of any piece."""
        if prefix == self.eng.prefix:
            if n in self.pages:
                self.update_notes(n, tags=tags)
        else:
            self.notes.update(prefix, page_uid(self.cfg["base_dir"], prefix, n), n, tags=tags)
            self._notes_saved(0)

    def tag_pages(self, numbers, tags):
        self.notes.add_tags(self.eng.prefix, [(self.uid(n, create=True), n) for n in numbers if n in self.pages], tags)
        self._notes_saved(0)

    def page_geom(self, n):
        """How page n was made from its original photo, or None if there is no original to place pins on."""
        p = self.pages.get(n)
        if not p or not p.get("original") or not Path(p["original"]).exists():
            return None
        meta = load_meta(self.cfg["base_dir"], self.eng.prefix, n)
        if meta.get("geom"):
            return meta["geom"]
        from ui.widgets.image_view import upright_size
        return geometry.from_meta(meta, upright_size(p["original"]), self.cfg.get("crop_margin", 0.015),
                                  self.cfg.get("spread_overlap", 0.03))

    def pins_on_page(self, n):
        """[(id, number, x, y, note)] with x, y as fractions of the page as shown."""
        pins = self.entry(n)["pins"]
        geom = self.page_geom(n) if pins else None
        if not geom:
            return []
        rot = self.pages[n]["rotation"]
        return [(p["id"], k, *geometry.to_page(p["x"], p["y"], geom, rot), p.get("note", "")) for k, p in enumerate(pins, 1)]

    def add_pin(self, n, fx, fy):
        """A pin at (fx, fy), fractions of the page as shown. Returns its id, or None."""
        geom = self.page_geom(n)
        if not geom:
            self._log(f"Page {n} has no original photo, so pins can't be placed on it.", "check")
            return None
        x, y = geometry.to_original(fx, fy, geom, self.pages[n]["rotation"])
        pin = self.notes.add_pin(self.eng.prefix, self.uid(n, create=True), n, x, y)
        self._notes_saved(n)
        return pin

    def move_pin(self, n, pin_id, fx, fy):
        geom = self.page_geom(n)
        if geom:
            x, y = geometry.to_original(fx, fy, geom, self.pages[n]["rotation"])
            self.notes.change_pin(self.eng.prefix, self.uid(n), n, pin_id, x=round(x, 1), y=round(y, 1))
            self._notes_saved(n)

    def set_pin_note(self, n, pin_id, text, uid=None):
        self.notes.change_pin(self.eng.prefix, uid or self.uid(n), n, pin_id, note=text)
        self._notes_saved(n)

    def delete_pin(self, n, pin_id):
        self.notes.delete_pin(self.eng.prefix, self.uid(n), n, pin_id)
        self._notes_saved(n)

    # ------------------------------------------------------------------ items within a piece
    def citation_for(self, numbers, prefix=None):
        """A reference for these pages, ready to paste. prefix: the piece they are in (None = the open one)."""
        prefix = prefix or self.eng.prefix
        if prefix == self.eng.prefix:
            numbers = [n for n in numbers if n in self.pages]
        meta = self._listed(prefix or "") or {}
        ranges = self.notes.item_ranges(prefix, self._uids_of(prefix)) if prefix and self.notes.items(prefix) else []
        items = [next((item["title"] for item, ns in ranges if n in ns), "") for n in sorted(numbers)]
        reference = meta.get("ref") or self.notes.settings(prefix).get("reference") or prefix
        return citation.cite(numbers, reference,
                             self.cfg.get("citation_format") or citation.DEFAULT_FORMAT,
                             self.cfg.get("archive_name", ""), meta.get("title", ""), items)

    def item_at(self, n):
        """The item that starts on page n, or None."""
        uid = self.uid(n)
        return next((i for i in self.notes.items(self.eng.prefix) if i["start_uid"] == uid), None) if uid else None

    def item_ranges(self):
        return self.notes.item_ranges(self.eng.prefix, self.uid_map()) if self.eng.prefix else []

    def item_of(self, n):
        return next((item for item, ns in self.item_ranges() if n in ns), None)

    def start_item(self, n, title):
        uid = self.uid(n, create=True)
        if not uid:
            return
        self.notes.start_item(self.eng.prefix, uid, title.strip() or "Untitled item")
        self.pages[n]["suggest"] = None
        self._log(f"Page {n} starts a new item: {title.strip()}", "ok")
        self._notes_saved(0)

    def remove_item(self, n):
        self.notes.remove_item(self.eng.prefix, self.uid(n))
        self._notes_saved(0)

    def suggested_title(self, n):
        pg = self.hub.get(self.eng.prefix, n)
        return covers.title_for(pg["ocr"]["lines"]) if pg else f"Item starting on page {n}"

    def reject_cover(self, n):
        self.notes.reject_cover(self.eng.prefix, self.uid(n, create=True))
        self.pages[n]["suggest"] = None
        self.notes_changed.emit(n)

    def _suggest_cover(self, n):
        """Note on the page whether it looks like a cover (only a suggestion: the user decides)."""
        p, pg = self.pages.get(n), self.hub.get(self.eng.prefix, n)
        if not p:
            return
        p["suggest"] = None
        if not pg or not self.cfg.get("suggest_items", True) or self.item_at(n):
            return
        if p.get("uid") and p["uid"] in self.notes.doc(self.eng.prefix)["rejected_covers"]:
            return
        near = [self.pages[k]["colour"] for i in range(int(n) - 3, int(n) + 4) for k in (i, half(i, 1), half(i, 2)) if k != n and k in self.pages]
        p["suggest"] = covers.suggest(pg["ocr"]["lines"], p.get("colour"), near)
