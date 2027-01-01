"""The controller's part for what there is to review in the pieces that are not open. Their records are read in the background and kept, as
there can be many hundreds; what counts is the same as for the open piece (see pages.py)."""
import logging
import threading
from pathlib import Path

from pageturner import backup
from pageturner import covers
from pageturner.page_rules import page_level, piece_rules
from pageturner.pages import file_no, half, load_meta
from pageturner.ui.two_pages import WARNING

NEEDED = ("uid", "colour", "codes", "approved", "one_page", "pages", "original", "geom", "text_final")


class Elsewhere:
    """Mixed into Controller."""

    def _elsewhere_start(self):
        self.elsewhere_found = {}            # {piece: what _review_of says}, as it was last counted
        self.counted_elsewhere = False
        self._piece_records = {}             # {piece: (when its folders were changed, {page: what is needed of its record})}
        self._counting = False

    def count_elsewhere(self):
        """Look again, in the background; the signal elsewhere tells when it is done. False if it cannot be done just now."""
        if self._counting or self.hub.loading:
            return False
        self._counting = True

        def go():
            found = None
            try:
                found = {p: self._review_of(p) for p in backup.all_pieces(self.cfg["base_dir"])}
            except Exception:                    # e.g. a folder that went meanwhile: what was known stays
                logging.exception("counting what there is to review")
            self.ev.put({"type": "call", "fn": lambda: self._counted(found)})
        threading.Thread(target=go, daemon=True).start()
        return True

    def _counted(self, found):
        self._counting = False
        if found is not None:
            self.elsewhere_found, self.counted_elsewhere = found, True
        self.elsewhere.emit()

    def totals(self):
        """{piece: {"problem", "unread", "check", "maybe", "hit": [page], "pages", "read", "deep": how many}} of every piece. The open one is as it is now."""
        prefix, out = self.eng.prefix, {p: by for p, by in self.elsewhere_found.items() if p != self.eng.prefix}
        if prefix and self.pages:
            red, amber = self.issues()
            red = sorted({*red, *(s.n for s in self.eng.stuck(prefix))})
            pgs = [self.hub.get(prefix, n) for n in self.pages]
            out[prefix] = {"problem": red, "unread": sorted(n for n, p in self.pages.items() if self.unread(p)), "check": [n for n in amber if n not in red], "maybe": sorted(n for n, p in self.pages.items() if self.tile_level(p) == "maybe"),
                           "hit": sorted(n for n, p in self.pages.items() if p["ocr_status"] == "HIT"), **self._how_far(pgs)}
        return out

    def left_to_retake(self):
        """{piece: [page]} of the pages to take again in the pieces photographed since PageTurner was started."""
        out = {}
        for piece in sorted(self.eng.shot_in):
            if piece == self.eng.prefix:
                red = self.issues()[0]
            else:
                red = self._review_of(piece)["problem"] if (Path(self.cfg["base_dir"]) / piece).exists() else []
            if red:
                out[piece] = red
        return out

    def _how_far(self, pgs):
        return {"pages": len(pgs), "read": sum(bool(pg and pg["ocr"].get("rv")) for pg in pgs), "deep": sum(bool(pg and not self.not_deep_read(pg)) for pg in pgs)}

    def _records(self, prefix):
        folder = Path(self.cfg["base_dir"]) / prefix
        stamp = tuple(d.stat().st_mtime_ns if d.exists() else 0 for d in (folder, folder / "_meta"))
        if self._piece_records.get(prefix, (None,))[0] != stamp:
            numbers = [n for f in folder.iterdir() if (n := file_no(prefix, f.name)) is not None]
            self._piece_records[prefix] = stamp, {n: {k: m[k] for k in NEEDED if k in m} for n in numbers for m in (load_meta(self.cfg["base_dir"], prefix, n),)}
        return self._piece_records[prefix][1]

    def _review_of(self, prefix):
        records, settings, doc = self._records(prefix), self.notes.settings(prefix), self.notes.doc(prefix)
        items, no_cover = {i["start_uid"] for i in doc["items"]}, set(doc["rejected_covers"])
        out = {"problem": [], "unread": [], "check": [], "maybe": [], "hit": [], **self._how_far([self.hub.get(prefix, n) for n in records])}
        for n, m in sorted(records.items()):
            pg = self.hub.get(prefix, n)
            if pg and "HIT" in (pg["match"]["status"], (pg.get("deep_match") or {}).get("status")):
                out["hit"].append(n)
            unread = False
            if pg and not m.get("text_final"):
                ocr, uid = pg["ocr"], m.get("uid")
                r = ocr.get("readable") if ocr.get("rv") else None
                if r is not None and r < float(self.cfg.get("min_readable", 0.5)) and not (uid and uid in items):
                    near = [records[k].get("colour") for i in range(int(n) - 3, int(n) + 4) for k in (i, half(i, 1), half(i, 2)) if k != n and k in records]
                    unread = not (self.cfg.get("suggest_items", True) and uid not in no_cover and covers.suggest(ocr["lines"], m.get("colour"), near))
            if unread:
                out["unread"].append(n)
            if m.get("approved"):
                continue
            codes = list(m.get("codes") or [])
            if "covered" in codes and not m.get("geom"):         # as in _load_pages
                codes = ["uneven" if c == "covered" else c for c in codes]
            if pg and pg["ocr"].get("two") and self.cfg.get("two_pages", "warn") != "off" and not m.get("one_page") and not m.get("pages") and m.get("original"):
                codes.append(WARNING)
            level = page_level(piece_rules(codes, settings))
            if level == "ok" and pg:
                level = "check" if unread else "ok"
                if level == "ok" and "HIT" not in (st := (pg["match"]["status"], (pg.get("deep_match") or {}).get("status"))) and "MAYBE" in st:
                    level = "maybe"
            if level != "ok":
                out[level].append(n)
        out["problem"] = sorted({*out["problem"], *(s.n for s in self.eng.stuck(prefix))})        # taken, but still only on the phone
        for level in ("check", "maybe"):
            out[level] = [n for n in out[level] if n not in out["problem"]]
        return out
