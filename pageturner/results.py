"""Keeps every page's OCR text on disk (_ocr folder), so a changed word list re-matches instantly with
no re-scanning, and writes matches.csv / ocr_pages.csv next to the capture log.

The lock is only ever held for a moment (the window waits on it): reading files and matching are done outside it. The
matches found are kept in _ocr/_matches.json, so starting up does not match every page of every piece again."""
import csv, hashlib, json, logging, os, threading, time
from pathlib import Path

from pageturner import deep_read
from pageturner import textfix
from pageturner.excel import safe_row
from pageturner.pages import load_meta, page_no, replace_file
from pageturner.wordlist import RANK, match_page, word_term


def apply_verdicts(m, verdicts):
    """A page's matches after your decisions in Review: {term: "yes"} makes a possible match a definite one,
    {term: "no"} removes it. The terms removed are kept in m["removed"] (so they can be put back)."""
    if not verdicts or m["status"] == "NOLIST":
        return m
    hits, removed = [], []
    for h in m["hits"]:
        v = verdicts.get(h["term"])
        if v == "no":
            if h["term"] not in removed:
                removed.append(h["term"])
            continue
        if v == "yes" and h["strength"] == "MAYBE":
            h = {**h, "strength": "HIT", "notes": "; ".join(x for x in (h["notes"], "accepted by you") if x)}
        hits.append(h)
    status = "HIT" if any(h["strength"] == "HIT" for h in hits) else "MAYBE" if hits else "NONE"
    order = sorted(hits, key=lambda h: -RANK[h["strength"]])
    return {**m, "status": status, "hits": hits, "removed": removed,
            "summary": ", ".join(dict.fromkeys(h["term"] for h in order))}


def agreed(m, deep):
    """A page's matches, where a possible match that the deep read found for certain (deep: its matches) counts as a match: nobody is asked."""
    sure = {h["term"] for h in (deep or {}).get("hits", []) if h["strength"] == "HIT"}
    both = {h["term"] for h in m["hits"] if h["strength"] == "MAYBE"} & sure
    if not both:
        return m
    hits = [{**h, "strength": "HIT", "notes": "; ".join(x for x in (h["notes"], "the deep read found it too") if x)}
            if h["term"] in both and h["strength"] == "MAYBE" else h for h in m["hits"]]
    order = sorted(hits, key=lambda h: -RANK[h["strength"]])
    return {**m, "status": "HIT", "hits": hits, "summary": ", ".join(dict.fromkeys(h["term"] for h in order))}


def all_hits(pg):
    """The fast reader's matches, then the deep read's (each marked "deep": True, its "line" an index into
    pg["deep"]["lines"]). Indexes into this list are what the page text and photo use to focus a match."""
    if not pg:
        return []
    deep = [{**h, "deep": True} for h in (pg.get("deep_match") or {}).get("hits", [])]
    return list(pg["match"]["hits"]) + deep


def hit_line(pg, h):
    """The line a hit (from all_hits) is on: {"text", "box", ...}."""
    lines = pg["deep"]["lines"] if h.get("deep") else pg["ocr"]["lines"]
    return lines[h["line"]] if 0 <= h["line"] < len(lines) else {"text": "", "box": [0, 0, 0, 0]}


def only_fast(pg, deep, under):
    """The lines of the fast reader, of those the deep read stands for (under, see deep_read.in_place), with a match that the deep read
    of that part (its lines deep) does not have: they are shown all the same."""
    have = {(h["term"], h["strength"]) for h in (pg.get("deep_match") or {}).get("hits", []) if h["line"] in deep}
    return [i for i in under if any(h["line"] == i and not have & {(h["term"], "HIT"), (h["term"], h["strength"])} for h in pg["match"]["hits"])]


def new_deep_terms(pg, strength="HIT"):
    """Word-list terms the deep read found (at this strength) that the fast reader did not find at all."""
    fast = {h["term"] for h in pg["match"]["hits"]}
    return sorted({h["term"] for h in (pg.get("deep_match") or {}).get("hits", [])
                   if h["strength"] == strength and h["term"] not in fast}, key=str.lower)


def as_read(pg, reader="ocr"):
    """What a reader made of a page, before your corrections: {"lines": ...}, or None."""
    return pg.get("read", pg).get(reader)


def without_repeats(deep, new=()):
    """A deep read with each area in it once, and without those read again now (new: the areas), unless you drew them. Up to 0.3.3 some
    areas were read again, and added again, at every start."""
    seen, keep = {tuple(c["band"]) for c in new if c["text"]}, []
    for i, c in enumerate(deep["chunks"]):
        if c.get("asked") or tuple(c["band"]) not in seen:
            keep.append(i)
            if not c.get("asked"):
                seen.add(tuple(c["band"]))
    at = {i: k for k, i in enumerate(keep)}
    return {**deep, "chunks": [deep["chunks"][i] for i in keep], "lines": [{**l, "chunk": at[l["chunk"]]} for l in deep["lines"] if l["chunk"] in at]}


def corrected(pg):
    """How many lines of a page you have corrected, added or removed."""
    return sum(textfix.changes(as_read(pg, r)["lines"], pg[r]["lines"], pg.get("left_out", ()) if r == "deep" else ()) for r in textfix.READERS if pg.get(r) and as_read(pg, r))


def best_status(pg):
    """The page's matches of both readers together: HIT, MAYBE, NONE or NOLIST."""
    found = {pg["match"]["status"], (pg.get("deep_match") or {}).get("status")}
    return next((s for s in ("HIT", "MAYBE") if s in found), pg["match"]["status"])


MATCH_VERSION = 1            # raise it when wordlist.match_page finds different things


def _load(path):
    """A saved file. A sync program or virus checker can hold it for a moment, so it is tried again for about a second."""
    for wait in (.05, .1, .2, .4, 0):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise
        except OSError:
            if not wait:
                raise
            time.sleep(wait)


def _save(path, data):
    """Written whole or not at all."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    replace_file(tmp, path)


class Results:
    def __init__(self, cfg, words_for=lambda prefix: [], fixes_for=lambda prefix, uid: {}):
        self.words_for = words_for       # extra words highlighted while working on a piece
        self.fixes_for = fixes_for       # your corrections to a page's text, by its permanent id (see textfix.py)
        self.uids = {}                   # (prefix, n) -> that id
        self.cfg, self.terms, self.pages, self.lock = cfg, None, {}, threading.RLock()
        self._dirty, self._last_write, self._timer = False, 0.0, None
        self.verdicts = {}               # (prefix, n) -> {term: "yes" / "no"}, kept in the page's _meta file
        self.loading, self.loaded = False, set()     # while load_saved is at work: the pieces it has finished
        self.pieces = 0                  # pieces with saved text, for "3 of 10"
        self._known, self._known_new = {}, False     # matches by page: see _match_saved
        self._csv_lock = threading.Lock()
        self._words = None, ""           # the word list, and how it is written in the keys of _known
        self.unreadable = {}             # piece -> pages whose saved text could not be opened: they are read again

    def _dir(self, prefix):
        return Path(self.cfg["base_dir"]) / "_ocr" / prefix

    def _match(self, ocr, prefix=None, n=None):
        m = self._match_plain(ocr, prefix)
        return apply_verdicts(m, self.verdicts_for(prefix, n)) if prefix is not None else m

    def _match_plain(self, ocr, prefix):
        """The matches before your decisions in Review."""
        terms = list(self.terms or [])
        if prefix is not None:
            known = {t["term"].lower() for t in terms}
            terms += [t for w in self.words_for(prefix) if w.lower() not in known and (t := word_term(w))]
        if not terms:
            return {"status": "NOLIST", "hits": [], "labels": [], "summary": ""}
        return match_page(ocr["lines"], terms)

    # ------------------------------------------------------------ matches kept between runs
    def _known_path(self):
        return Path(self.cfg["base_dir"]) / "_ocr" / "_matches.json"

    def _match_saved(self, prefix, n, ocr, deep):
        """(match, deep_match) of a page, from what was found last time if its text, the word list and the piece's own
        words are all the same."""
        page = json.dumps([list(self.words_for(prefix)), ocr["lines"], deep["lines"] if deep else None])
        key = hashlib.md5(f"[{MATCH_VERSION}, {self._words_text()}, {page[1:]}".encode()).hexdigest()
        have = self._known.get(f"{prefix}/{n}")
        if not have or have[0] != key:
            have = [key, self._match_plain(ocr, prefix), self._match_plain(deep, prefix) if deep else None]
            self._known[f"{prefix}/{n}"], self._known_new = have, True
        verdicts = self.verdicts_for(prefix, n)
        deep_match = apply_verdicts(have[2], verdicts) if deep else None
        return agreed(apply_verdicts(have[1], verdicts), deep_match), deep_match

    def _match_page(self, page):
        """Match a page's text, as it is now, of both readers."""
        prefix, n = page["prefix"], page["n"]
        if page.get("deep"):
            page["deep_match"] = self._match(page["deep"], prefix, n)
        page["match"] = agreed(self._match(page["ocr"], prefix, n), page.get("deep_match"))

    def _words_text(self):
        """The word list as text. The same for every page, and long: it is written out once."""
        terms = self.terms
        if self._words[0] is not terms or not self._words[1]:
            self._words = terms, json.dumps([[t["term"], t["group"], t["strength"], t["ctx"], [f["raw"] for f in t["ctxforms"]],
                                              [[f["raw"], f["tol"]] for f in t["forms"]]] for t in terms or []])
        return self._words[1]

    def _save_known(self):
        if not self._known_new:
            return
        self._known_new = False
        self._known = {k: v for k, v in self._known.copy().items() if (k.rpartition("/")[0], page_no(k.rpartition("/")[2])) in self.pages}
        try:
            path = self._known_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._known), encoding="utf-8")
            replace_file(tmp, path)
        except OSError:                              # only saves time: found again at the next start
            pass

    def verdicts_for(self, prefix, n):
        key = (prefix, n)
        if key not in self.verdicts:
            meta = load_meta(self.cfg["base_dir"], prefix, n)
            self.verdicts[key], self.uids[key] = meta.get("verdicts") or {}, meta.get("uid")
        return self.verdicts[key]

    # ------------------------------------------------------------ your corrections
    def _corrected(self, prefix, n, ocr, deep):
        """What was read with your corrections laid over it: {"ocr", "deep", "read" (as read), "lost" (corrections that no
        longer fit the text)}."""
        self.verdicts_for(prefix, n)                             # looks up the page's id too
        fixes = self.fixes_for(prefix, self.uids.get((prefix, n)))
        out = {"ocr": ocr, "read": {"ocr": ocr, "deep": deep}, "lost": {}}
        if deep:
            out["deep"] = deep
        for reader in textfix.READERS:
            if fixes.get(reader) and out.get(reader):
                lines, lost = textfix.apply(out[reader]["lines"], fixes[reader], reader)
                out[reader] = {**out[reader], "lines": lines}
                if lost:
                    out["lost"][reader] = lost
        guessed = deep_read.guesses(deep, ocr) if deep and self.cfg.get("deep_leave_out", True) else {}
        if guessed:                                              # unless you have said what the line should be
            lines = [{"src": i, **l} for i, l in enumerate(out["deep"]["lines"])]
            left = [l["src"] for l in lines if l["src"] in guessed and not l.get("yours")]
            out["deep"] = {**out["deep"], "lines": [l for l in lines if l["src"] not in left]}
            out["left_out"] = {i: guessed[i] for i in left}      # line as read -> why
        return out

    def correct(self, prefix, n, uid):
        """Use a page's corrections as they are now (already saved with the notes by the caller). Returns the page."""
        with self.lock:
            page = self.pages.get((prefix, n))
            if not page:
                return None
            self.uids[(prefix, n)] = uid
            new = {k: v for k, v in page.items() if k not in ("deep", "deep_match", "left_out")}
            new.update(self._corrected(prefix, n, as_read(page), as_read(page, "deep")))
            self._match_page(new)
            self.pages[(prefix, n)] = new                        # a new one, so nobody sees half of the change
            self.write_soon()
            return new

    def set_verdicts(self, prefix, n, verdicts):
        """Use new decisions for a page (already saved in its _meta file by the caller) and match it again."""
        with self.lock:
            self.verdicts[(prefix, n)] = dict(verdicts or {})
            page = self.pages.get((prefix, n))
            if page:
                self._match_page(page)
                self.write_soon()
            return page

    def _deep_dir(self, prefix):
        return Path(self.cfg["base_dir"]) / "_deep" / prefix

    def add_deep(self, prefix, n, deep):
        """Store a page's deep read (see deep_read.DeepReader). Returns the page, or None if its text is gone."""
        with self.lock:
            page = self.pages.get((prefix, n))
            if not page:
                return None
            if deep.pop("extra", False):
                old = as_read(page, "deep")
                if old:                          # more areas of a page already deep read: add them to it
                    old = without_repeats(old, deep["chunks"])
                    k = len(old["chunks"])
                    deep = {**old, "chunks": old["chunks"] + deep["chunks"],
                            "lines": old["lines"] + [{**l, "chunk": l["chunk"] + k} for l in deep["lines"]],
                            "seconds": round(old.get("seconds", 0) + deep["seconds"], 1)}
                elif not deep["chunks"]:
                    return None                  # nothing to add, and no deep read to add it to
                else:
                    deep["part"] = True          # only what you asked for: the page itself has not been deep read
            elif (as_read(page, "deep") or {}).get("chunks"):
                old, k = as_read(page, "deep"), len(deep["chunks"])       # the areas you asked for are kept beside what is read now
                mine = {i: k + j for j, i in enumerate(i for i, c in enumerate(old["chunks"]) if c.get("asked"))}
                deep = {**deep, "chunks": deep["chunks"] + [old["chunks"][i] for i in mine],
                        "lines": deep["lines"] + [{**l, "chunk": mine[l["chunk"]]} for l in old["lines"] if l["chunk"] in mine]}
            d = self._deep_dir(prefix)
            d.mkdir(parents=True, exist_ok=True)
            _save(d / f"{Path(page['file']).stem}.json", deep)
            page["deep_before"] = {h["term"] for h in (page.get("deep_match") or {}).get("hits", [])}
            page.pop("left_out", None)
            page.update(self._corrected(prefix, n, as_read(page), deep))
            self._match_page(page)
            self.write_soon()
            return page

    def _drawn(self, saved, picture, ocr):
        """What is left of a saved deep read when the page has been read again: the areas you drew, if its picture is still the same."""
        try:
            deep = self._saved_deep(saved)
            keep = [i for i, c in enumerate(deep["chunks"]) if c.get("asked")] if deep else []
            if not keep or Path(picture).stat().st_mtime > saved.stat().st_mtime:
                return None
        except (OSError, KeyError):
            return None
        was, now = deep.get("rotation", "none"), ocr.get("rotation", "none")
        turned = lambda b: [round(float(v), 4) for v in deep_read.to_upright(deep_read._unrotate(*b, was), now)]
        return {**deep, "part": True, "rotation": now, "chunks": [{**deep["chunks"][i], "band": turned(deep["chunks"][i]["band"])} for i in keep],
                "lines": [{**l, "chunk": keep.index(l["chunk"])} for l in deep["lines"] if l["chunk"] in keep]}

    def add(self, prefix, n, path, ocr):
        with self.lock:
            d = self._dir(prefix)
            d.mkdir(parents=True, exist_ok=True)
            _save(d / f"{Path(path).stem}.json", {"prefix": prefix, "n": n, "file": Path(path).name, "ocr": ocr})
            before, deep = self._deep_dir(prefix) / f"{Path(path).stem}.json", None
            if n in self.unreadable.get(prefix, ()):             # read again only because its text could not be opened: the photo is the same
                self.unreadable[prefix].discard(n)
                deep = self._saved_deep(before)
            elif before.exists():                                # read again: its deep read is out of date
                deep = self._drawn(before, path, ocr)
                if deep:
                    _save(before, deep)
                else:
                    before.unlink()
            page = {"prefix": prefix, "n": n, "file": Path(path).name, **self._corrected(prefix, n, ocr, deep)}
            self._match_page(page)
            self.pages[(prefix, n)] = page
            self.write_soon()
            return page

    def get(self, prefix, n):
        return self.pages.get((prefix, n))

    def discard(self, prefix, n):
        """Forget a page's OCR (its photo was replaced)."""
        with self.lock:
            had = self.pages.pop((prefix, n), None)
            self.unreadable.get(prefix, set()).discard(n)
            self.uids.pop((prefix, n), None)
            self.verdicts.pop((prefix, n), None)        # a new photo: the engine has cleared its decisions too
            for f in (self._dir(prefix) / f"{prefix}_{n:04d}.json", self._deep_dir(prefix) / f"{prefix}_{n:04d}.json"):
                if f.exists():
                    f.unlink()
            if had:
                self.write_soon()

    def rename(self, prefix, old, new):
        """A page has another number, and so have its files (see rename_page.py)."""
        with self.lock:
            for d in (self.pages, self.uids, self.verdicts):
                d.pop((prefix, new), None)
                if (prefix, old) in d:
                    d[(prefix, new)] = d.pop((prefix, old))
            page = self.pages.get((prefix, new))
            if page:
                self.pages[(prefix, new)] = {**page, "n": new, "file": f"{prefix}_{new:04d}{Path(page['file']).suffix}"}
            self.write_soon()

    def set_two(self, prefix, n, two):
        """Whether a page read earlier looks like two pages (see page_detect.two_pages)."""
        with self.lock:
            page = self.pages[(prefix, n)]
            read = as_read(page)
            read["two"] = page["ocr"]["two"] = two
            _save(self._dir(prefix) / f"{Path(page['file']).stem}.json", {"prefix": prefix, "n": n, "file": page["file"], "ocr": read})

    def is_loaded(self, prefix):
        """Whether the saved text of a piece ("" = of all of them) has been read from disk."""
        return not self.loading or prefix in self.loaded

    def load_saved(self, first=lambda: None, on_piece=lambda prefix: None):
        """Read the saved text of every piece. first() names the piece wanted soonest, and is asked again before each one, as
        another piece may have been opened meanwhile. on_piece(prefix) is called as each one is ready."""
        root = Path(self.cfg["base_dir"]) / "_ocr"
        self.loading = True
        try:
            try:
                self._known = json.loads(self._known_path().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._known = {}
            todo = sorted(d.name for d in root.iterdir() if d.is_dir()) if root.exists() else []
            self.pieces = len(todo)
            wanted = first()
            if wanted and wanted not in todo:                    # nothing saved for it: it is ready as it is
                self.loaded.add(wanted)
                on_piece(wanted)
            while todo:
                prefix = first()
                prefix = prefix if prefix in todo else todo[0]
                todo.remove(prefix)
                self._load_piece(root / prefix)
                self.loaded.add(prefix)
                on_piece(prefix)
            self._save_known()
        finally:
            self.loading = False
            with self.lock:
                if self._dirty:
                    self.write_soon()

    def _load_piece(self, folder):
        try:
            photos = {f.name for f in os.scandir(Path(self.cfg["base_dir"]) / folder.name)}
        except OSError:                                          # all the photos are elsewhere: the text can still be searched
            photos = None
        for i, f in enumerate(sorted(folder.glob("*.json"))):
            try:
                j = _load(f)
                prefix, n = j["prefix"], page_no(f.stem[len(folder.name) + 1:])      # the file's name counts: a page split later has another number
                if n is None:
                    continue
                j.update(n=n, file=f.stem + Path(j["file"]).suffix)
                if photos is not None and j["file"] not in photos:
                    continue                                     # its photo was discarded
                deep_file = self._deep_dir(prefix) / f.name
                deep = self._saved_deep(deep_file)
                page = {**j, **self._corrected(prefix, n, j["ocr"], deep)}
                page["match"], deep_match = self._match_saved(prefix, n, page["ocr"], page.get("deep"))
                if deep:
                    page["deep_match"] = deep_match
                with self.lock:                                  # unless it was read again, or discarded, meanwhile
                    if (prefix, n) not in self.pages and f.exists():
                        self.pages[(prefix, n)] = page
            except Exception:                                    # damaged, or held by another program all this time
                logging.getLogger("pageturner").exception("opening the saved text %s", f)
                n = page_no(f.stem[len(folder.name) + 1:])
                if n is not None and (photos is None or f"{f.stem}.jpg" in photos):
                    self.unreadable.setdefault(folder.name, set()).add(n)
            if i % 4 == 3:
                time.sleep(0.001)                                # let the window have a turn

    @staticmethod
    def _saved_deep(path):
        """A page's deep read, or None if it has none or it cannot be opened: the page's text is there all the same."""
        try:
            return _load(path) if path.exists() else None
        except (OSError, ValueError):
            logging.getLogger("pageturner").exception("opening the deep read %s", path)
            return None

    def _rematch_pages(self, wanted, notify, still=lambda: True):
        with self.lock:
            pages = [p for key, p in self.pages.items() if wanted(key)]
        for p in pages:
            if not still():
                return False
            ocr, deep = p["ocr"], p.get("deep")
            match, deep_match = self._match_saved(p["prefix"], p["n"], ocr, deep)
            with self.lock:
                p["match"] = match
                if deep and p.get("deep") is deep:
                    p["deep_match"] = deep_match
            if notify:
                notify(p)
        self._save_known()
        return True

    def leave_out_again(self, notify=None):
        """What the deep read seems to have made up is now to be left out, or shown (cfg deep_leave_out)."""
        with self.lock:
            keys = [k for k, p in self.pages.items() if as_read(p, "deep")]
        for key in keys:
            page = self.correct(*key, self.uids.get(key))
            if page and notify:
                notify(page)

    def rematch_piece(self, prefix, notify=None):
        """Match one piece again (a word was added to or removed from it)."""
        self._rematch_pages(lambda key: key[0] == prefix, notify)
        self.write_soon()

    def rematch(self, terms, notify=None):
        self.terms = terms
        if self._rematch_pages(lambda _key: True, notify, still=lambda: self.terms is terms):
            self.write_csvs()

    def write_soon(self, delay=2.0):
        """Rewrite the CSVs at most once every `delay` seconds (rewriting them per page is slow on big archives)."""
        with self.lock:
            self._dirty = True
            if self._timer is None:
                wait = max(0.0, delay - (time.time() - self._last_write))
                self._timer = threading.Timer(wait, self._timed_write)
                self._timer.daemon = True
                self._timer.start()

    def _timed_write(self):
        with self.lock:
            self._timer = None
            if not self._dirty or self.loading:                  # half the pages would be missing: written afterwards
                return
        self.write_csvs()

    def flush(self):
        with self.lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            write = self._dirty and not self.loading
        if write:
            self.write_csvs()
        if not self.loading:
            self._save_known()

    def for_prefix(self, prefix):
        with self.lock:
            return {n: p for (pfx, n), p in self.pages.items() if pfx == prefix}

    def write_csvs(self):
        with self._csv_lock:
            with self.lock:
                self._dirty, self._last_write = False, time.time()
                pages = [(key, dict(p)) for key, p in self.pages.items()]
            self._write_csvs(sorted(pages, key=lambda x: x[0]))

    def _write_csvs(self, pages):
        base = Path(self.cfg["base_dir"])
        base.mkdir(parents=True, exist_ok=True)
        pr, mr = [], []
        for (prefix, n), p in pages:
            m, o = p["match"], p["ocr"]
            hits, status = all_hits(p), best_status(p)
            terms = [h["term"] for h in sorted(hits, key=lambda h: -RANK[h["strength"]])]
            pr.append([prefix, n, p["file"], status, ", ".join(dict.fromkeys(terms)), len(hits), "; ".join(m["labels"]),
                       "" if o.get("readable") is None else o["readable"], o.get("rated", True), o.get("engine", ""),
                       o.get("seconds", ""), o.get("rotation", ""), ", ".join(dict.fromkeys(h["term"] for h in hits if h.get("deep"))),
                       corrected(p)])
            for h in hits:
                notes = "; ".join(x for x in (h["notes"], "deep read (check the photo)" if h.get("deep") else "") if x)
                mr.append([prefix, n, p["file"], status, h["term"], h["group"], h["strength"], h["form"], notes, h["text"]])
        for name, header, rows in (("ocr_pages.csv", ["prefix", "number", "file", "status", "terms", "hit_count", "page_type", "legibility", "legibility_rated", "engine", "seconds", "rotation", "found_by_deep_read", "lines_corrected"], pr),
                                   ("matches.csv", ["prefix", "number", "file", "page_status", "term", "group", "strength", "matched_text", "notes", "line_text"], mr)):
            tmp = base / (name + ".tmp")
            with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f); w.writerow(header); w.writerows(map(safe_row, rows))
            try:
                os.replace(tmp, base / name)
            except PermissionError:                     # file open in Excel: leave the old one, try again next time
                pass
