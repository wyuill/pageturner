"""Everything you add to a piece: page notes, tags and pins, your corrections to the text (see textfix.py), the items inside
it, extra words to highlight and the piece's own settings. One JSON file per piece, _notes/<piece>.json, saved atomically and copied to the backup.

Pages are identified by a "uid" kept in the page's _meta file, not by their number: it survives retake and re-crop,
and a new page that reuses the number of a discarded one does not inherit its notes. Pin positions are in pixels of
the original photo (see geometry.py), so they stay put when a page is re-cropped or turned.
"""
import copy, csv, json, os, shutil, threading, time, uuid
from contextlib import contextmanager
from pathlib import Path

from pages import load_meta, page_no, read_meta, replace_file, update_meta

STARTER_TAGS = ("cover", "war diary", "nominal roll", "follow up")
CSV_COLS = ["piece", "number", "kind", "text", "tags", "item"]
_lock = threading.RLock()
_cache = {}                     # path -> ((mtime_ns, size), document)
_blocked = set()                # files that could not be read: never written over


def new_uid():
    return uuid.uuid4().hex[:12]


def page_uid(base, prefix, n, create=True):
    """The permanent id of page n (given one now if it has none, e.g. a page saved by version 0.1). None if its record
    cannot be read just now: a new id would cut the page off from its notes."""
    if not create:
        return load_meta(base, prefix, n).get("uid")
    try:
        uid = read_meta(base, prefix, n).get("uid")
        if not uid:
            uid = new_uid()
            update_meta(base, prefix, n, uid=uid)
        return uid
    except OSError:
        return None


def _blank():
    return {"version": 1, "pages": {}, "text": {}, "items": [], "words": [], "settings": {}, "rejected_covers": [], "discarded": {}}


def clean_tags(tags):
    """Trimmed, without blanks or repeats (ignoring case), in the order given."""
    out, seen = [], set()
    for t in tags:
        t = " ".join(str(t).split())
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out


def _empty_entry(e):
    return not (e.get("note", "").strip() or e.get("tags") or e.get("pins"))


class NotesStore:
    def __init__(self, cfg, on_error=lambda text: None):
        self.cfg, self.on_error = cfg, on_error

    def path(self, prefix):
        return Path(self.cfg["base_dir"]) / "_notes" / f"{prefix}.json"

    # ------------------------------------------------------------ reading and writing
    def doc(self, prefix):
        """The piece's document. Treat it as read-only: change it through edit()."""
        p = self.path(prefix)
        with _lock:
            try:
                st = p.stat()
                stamp = (st.st_mtime_ns, st.st_size)
            except OSError:
                return _blank()
            hit = _cache.get(p)
            if hit and hit[0] == stamp:
                _blocked.discard(p)
                return hit[1]
            try:
                d = json.loads(self._read(p))
                if not isinstance(d, dict):
                    raise ValueError("not a notes file")
            except OSError as e:            # e.g. held by a cloud-sync program for a moment: the file is fine
                _blocked.add(p)
                self.on_error(f"Your notes for {prefix} cannot be read just now ({e}). Nothing was changed.")
                return hit[1] if hit else _blank()
            except ValueError:
                # never write over notes that cannot be read: set the file aside first
                bad = p.with_name(f"{p.name}.unreadable-{new_uid()[:6]}")
                try:
                    os.replace(p, bad)
                    self.on_error(f"The notes file for {prefix} could not be read and was kept as {bad.name}.")
                except OSError:
                    _blocked.add(p)
                    self.on_error(f"The notes file for {prefix} could not be read. Nothing was changed.")
                return _blank()
            _blocked.discard(p)
            d = {**_blank(), **d}
            for e in d["pages"].values():
                e["n"] = page_no(e.get("n")) or 0
            _cache[p] = (stamp, d)
            return d

    @staticmethod
    def _read(p):
        for attempt in range(4):
            try:
                return p.read_text(encoding="utf-8")
            except OSError:
                if attempt == 3:
                    raise
                time.sleep(0.1)

    @contextmanager
    def edit(self, prefix):
        """with store.edit(prefix) as doc: ...  - saved (atomically) when the block ends without an error."""
        with _lock:
            d = copy.deepcopy(self.doc(prefix))
            yield d
            if d == self.doc(prefix):
                return
            p = self.path(prefix)
            if p in _blocked:
                self.on_error(f"That change to your notes for {prefix} was NOT saved. Please try again in a moment.")
                return
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
            replace_file(tmp, p)
            _cache.pop(p, None)
            self._backup(p)

    def _backup(self, p):
        if not self.cfg.get("backup_dir"):
            return
        try:
            dst = Path(self.cfg["backup_dir"]) / "_notes"
            dst.mkdir(parents=True, exist_ok=True)
            if (dst / p.name).exists():                   # one earlier copy is kept
                os.replace(dst / p.name, dst / (p.name + ".previous"))
            shutil.copy2(p, dst / p.name)
        except OSError as e:
            self.on_error(f"Backup of your notes failed ({e}).")

    # ------------------------------------------------------------ pages
    def entry(self, prefix, uid):
        """{"note", "tags", "pins", "needs_review"} of a page (a copy; empty values if it has none)."""
        e = self.doc(prefix)["pages"].get(uid) if uid else None
        return {"note": "", "tags": [], "pins": [], "needs_review": False, **copy.deepcopy(e or {})}

    def update(self, prefix, uid, n, **changes):
        with self.edit(prefix) as d:
            e = {**self.entry(prefix, uid), **changes, "n": n}
            e["tags"] = clean_tags(e["tags"])
            if _empty_entry(e):
                d["pages"].pop(uid, None)
            else:
                d["pages"][uid] = e

    def add_pin(self, prefix, uid, n, x, y):
        """x, y: original-photo pixels. Returns the pin's id."""
        pin = {"id": new_uid()[:6], "x": round(float(x), 1), "y": round(float(y), 1), "note": ""}
        self.update(prefix, uid, n, pins=self.entry(prefix, uid)["pins"] + [pin])
        return pin["id"]

    def change_pin(self, prefix, uid, n, pin_id, **changes):
        pins = self.entry(prefix, uid)["pins"]
        for p in pins:
            if p["id"] == pin_id:
                p.update(changes)
        self.update(prefix, uid, n, pins=pins)

    def delete_pin(self, prefix, uid, n, pin_id):
        self.update(prefix, uid, n, pins=[p for p in self.entry(prefix, uid)["pins"] if p["id"] != pin_id])

    def add_tags(self, prefix, uids_and_numbers, tags):
        for uid, n in uids_and_numbers:
            self.update(prefix, uid, n, tags=self.entry(prefix, uid)["tags"] + list(tags))

    def pieces(self):
        """Every piece with notes, tags or items."""
        root = Path(self.cfg["base_dir"]) / "_notes"
        return sorted(f.stem for f in root.glob("*.json")) if root.exists() else []

    def all_tags(self):
        """Every tag used in any piece, plus the starters, for autocomplete."""
        used = [t for p in self.pieces() for e in self.doc(p)["pages"].values() for t in e.get("tags", [])]
        return sorted(clean_tags(used + list(STARTER_TAGS)), key=str.lower)

    def mark_retaken(self, prefix, uid):
        """A new photo: pins stay, but may no longer line up."""
        e = self.entry(prefix, uid)
        if e["pins"]:
            self.update(prefix, uid, e.get("n", 0), needs_review=True)

    # ------------------------------------------------------------ corrections to the text
    def text_fixes(self, prefix, uid):
        """Your corrections to a page's text: {"ocr": [...], "deep": [...]} (see textfix.py), or {}."""
        return self.doc(prefix)["text"].get(uid) or {} if uid else {}

    def set_text_fixes(self, prefix, uid, fixes):
        """Returns whether they were saved."""
        fixes = {k: v for k, v in fixes.items() if v}
        with self.edit(prefix) as d:
            if fixes:
                d["text"][uid] = fixes
            else:
                d["text"].pop(uid, None)
        return self.text_fixes(prefix, uid) == fixes

    # ------------------------------------------------------------ discard / undo
    def discard(self, prefix, uid, next_uid=None):
        """Set a discarded page's notes aside. An item that started there now starts on the next page (next_uid),
        unless that one starts an item of its own."""
        with self.edit(prefix) as d:
            stash = {"page": d["pages"].pop(uid, None), "text": d["text"].pop(uid, None), "items": [], "moved": []}
            taken = any(i["start_uid"] == next_uid for i in d["items"])
            for item in [i for i in d["items"] if i["start_uid"] == uid]:
                if next_uid and not taken:
                    item["start_uid"] = next_uid
                    stash["moved"].append(item["id"])
                else:
                    stash["items"].append(item)
                    d["items"].remove(item)
            if stash["page"] or stash["text"] or stash["items"] or stash["moved"]:
                d["discarded"][uid] = stash

    def restore(self, prefix, uid):
        with self.edit(prefix) as d:
            stash = d["discarded"].pop(uid, None)
            if stash:
                if stash["page"]:
                    d["pages"][uid] = stash["page"]
                if stash.get("text"):
                    d["text"][uid] = stash["text"]
                d["items"] += stash["items"]
                for item in d["items"]:
                    if item["id"] in stash.get("moved", []):
                        item["start_uid"] = uid

    # ------------------------------------------------------------ pages split and put together
    def rename(self, prefix, old, new):
        """A page has another number. Notes go by the page's id; its number is kept with them for lists."""
        with self.edit(prefix) as d:
            for e in d["pages"].values():
                if e.get("n") == old:
                    e["n"] = new

    def move_pins(self, prefix, uid, other, n, other_n, belongs):
        """Give the pins for which belongs(pin) is true to another page."""
        pins = self.entry(prefix, uid)["pins"]
        gone = [p for p in pins if belongs(p)]
        if gone and other:
            self.update(prefix, uid, n, pins=[p for p in pins if p not in gone])
            self.update(prefix, other, other_n, pins=self.entry(prefix, other)["pins"] + gone)

    def join(self, prefix, uid, into, n):
        """Page uid has become part of page `into` (number n): so has everything you added to it."""
        a, b = self.entry(prefix, into), self.entry(prefix, uid)
        self.update(prefix, into, n, note="\n\n".join(t for t in (a["note"].strip(), b["note"].strip()) if t), tags=a["tags"] + b["tags"],
                    pins=a["pins"] + b["pins"], needs_review=a["needs_review"] or b["needs_review"])
        items = {i["start_uid"]: i["title"] for i in self.items(prefix)}
        if uid in items and into in items:               # two items cannot start on one page: keep the title of the second
            self.update(prefix, into, n, note="\n\n".join(t for t in (self.entry(prefix, into)["note"], f"Item: {items[uid]}") if t))
        with self.edit(prefix) as d:
            d["pages"].pop(uid, None)
            text = d["text"].pop(uid, None) or {}
            if text:
                mine = d["text"].setdefault(into, {})
                for reader, fixes in text.items():
                    mine[reader] = mine.get(reader, []) + fixes
            taken = any(i["start_uid"] == into for i in d["items"])
            for item in [i for i in d["items"] if i["start_uid"] == uid]:
                if taken:
                    d["items"].remove(item)
                else:
                    item["start_uid"] = into

    # ------------------------------------------------------------ items within a piece
    def items(self, prefix):
        return self.doc(prefix)["items"]

    def start_item(self, prefix, uid, title):
        with self.edit(prefix) as d:
            item = next((i for i in d["items"] if i["start_uid"] == uid), None)
            if item:
                item["title"] = title
            else:
                d["items"].append({"id": new_uid()[:6], "title": title, "start_uid": uid})
            if uid in d["rejected_covers"]:
                d["rejected_covers"].remove(uid)

    def remove_item(self, prefix, uid):
        with self.edit(prefix) as d:
            d["items"] = [i for i in d["items"] if i["start_uid"] != uid]

    def reject_cover(self, prefix, uid):
        with self.edit(prefix) as d:
            if uid not in d["rejected_covers"]:
                d["rejected_covers"].append(uid)

    def item_ranges(self, prefix, uid_of_page):
        """[(item, [page numbers])] in page order. uid_of_page: {n: uid}. Pages before the first item are not listed."""
        starts = {i["start_uid"]: i for i in self.items(prefix)}
        out = []
        for n in sorted(uid_of_page):
            item = starts.get(uid_of_page[n])
            if item:
                out.append((item, [n]))
            elif out:
                out[-1][1].append(n)
        return out

    # ------------------------------------------------------------ words and settings of the piece
    def words(self, prefix):
        return self.doc(prefix)["words"]

    def add_word(self, prefix, word):
        with self.edit(prefix) as d:
            d["words"] = clean_tags(d["words"] + [word])

    def remove_word(self, prefix, word):
        with self.edit(prefix) as d:
            d["words"] = [w for w in d["words"] if w.lower() != word.lower()]

    def settings(self, prefix):
        return {"loose_sheets": False, "crop": "auto", "ignore": [], **self.doc(prefix)["settings"]}

    def set_setting(self, prefix, key, value):
        with self.edit(prefix) as d:
            d["settings"][key] = value

    # ------------------------------------------------------------ notes.csv
    def csv_rows(self, prefix, uid_of_page=None):
        """One row per note and per pin. uid_of_page gives current page numbers (else the number last saved)."""
        d = self.doc(prefix)
        numbers = {u: n for n, u in (uid_of_page or {}).items()}
        item_of = {}
        if uid_of_page:
            for item, ns in self.item_ranges(prefix, uid_of_page):
                item_of.update({n: item["title"] for n in ns})
        rows = []
        for uid, e in d["pages"].items():
            n = numbers.get(uid, e.get("n", 0))
            tags, item = "; ".join(e.get("tags", [])), item_of.get(n, "")
            if e.get("note", "").strip() or e.get("tags"):
                rows.append([prefix, n, "note", e.get("note", ""), tags, item])
            for k, p in enumerate(e.get("pins", []), 1):
                rows.append([prefix, n, f"pin {k}", p.get("note", ""), tags, item])
        return sorted(rows, key=lambda r: (r[1], r[2]))

    def write_csv(self, path, prefixes, uid_of_page=None):
        """Write notes.csv for these pieces. uid_of_page: {n: uid}, or a function giving that for a piece.
        Returns False if the file is open elsewhere (e.g. in Excel)."""
        tmp = Path(str(path) + ".tmp")
        with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(CSV_COLS)
            for prefix in prefixes:
                w.writerows(self.csv_rows(prefix, uid_of_page(prefix) if callable(uid_of_page) else uid_of_page))
        try:
            os.replace(tmp, path)
            return True
        except PermissionError:
            return False
