"""Keeps every page's OCR text on disk (_ocr folder), so a changed word list re-matches instantly with
no re-scanning, and writes matches.csv / ocr_pages.csv next to the capture log."""
import csv, json, os, threading, time
from pathlib import Path

from pages import load_meta
from wordlist import RANK, match_page, word_term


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
            h = {**h, "strength": "HIT", "notes": "; ".join(x for x in (h["notes"], "accepted in Review") if x)}
        hits.append(h)
    status = "HIT" if any(h["strength"] == "HIT" for h in hits) else "MAYBE" if hits else "NONE"
    order = sorted(hits, key=lambda h: -RANK[h["strength"]])
    return {**m, "status": status, "hits": hits, "removed": removed,
            "summary": ", ".join(dict.fromkeys(h["term"] for h in order))}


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


def new_deep_terms(pg, strength="HIT"):
    """Word-list terms the deep read found (at this strength) that the fast reader did not find at all."""
    fast = {h["term"] for h in pg["match"]["hits"]}
    return sorted({h["term"] for h in (pg.get("deep_match") or {}).get("hits", [])
                   if h["strength"] == strength and h["term"] not in fast}, key=str.lower)

class Results:
    def __init__(self, cfg, words_for=lambda prefix: []):
        self.words_for = words_for       # extra words highlighted while working on a piece
        self.cfg, self.terms, self.pages, self.lock = cfg, None, {}, threading.RLock()
        self._dirty, self._last_write, self._timer = False, 0.0, None
        self.verdicts = {}               # (prefix, n) -> {term: "yes" / "no"}, kept in the page's _meta file

    def _dir(self, prefix):
        return Path(self.cfg["base_dir"]) / "_ocr" / prefix

    def _match(self, ocr, prefix=None, n=None):
        terms = list(self.terms or [])
        if prefix is not None:
            known = {t["term"].lower() for t in terms}
            terms += [t for w in self.words_for(prefix) if w.lower() not in known and (t := word_term(w))]
        if not terms:
            return {"status": "NOLIST", "hits": [], "labels": [], "summary": ""}
        m = match_page(ocr["lines"], terms)
        return apply_verdicts(m, self.verdicts_for(prefix, n)) if prefix is not None else m

    def verdicts_for(self, prefix, n):
        key = (prefix, n)
        if key not in self.verdicts:
            self.verdicts[key] = load_meta(self.cfg["base_dir"], prefix, n).get("verdicts") or {}
        return self.verdicts[key]

    def set_verdicts(self, prefix, n, verdicts):
        """Use new decisions for a page (already saved in its _meta file by the caller) and match it again."""
        with self.lock:
            self.verdicts[(prefix, n)] = dict(verdicts or {})
            page = self.pages.get((prefix, n))
            if page:
                page["match"] = self._match(page["ocr"], prefix, n)
                if page.get("deep"):
                    page["deep_match"] = self._match(page["deep"], prefix, n)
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
                old = page.get("deep")
                if old:                          # more areas of a page already deep read: add them to it
                    k = len(old["chunks"])
                    deep = {**old, "chunks": old["chunks"] + deep["chunks"],
                            "lines": old["lines"] + [{**l, "chunk": l["chunk"] + k} for l in deep["lines"]],
                            "seconds": round(old.get("seconds", 0) + deep["seconds"], 1)}
                elif not deep["chunks"]:
                    return None                  # nothing to add, and no deep read to add it to
            d = self._deep_dir(prefix)
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{Path(page['file']).stem}.json").write_text(json.dumps(deep), encoding="utf-8")
            page["deep"], page["deep_match"] = deep, self._match(deep, prefix, n)
            self.write_soon()
            return page

    def add(self, prefix, n, path, ocr):
        with self.lock:
            d = self._dir(prefix)
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{Path(path).stem}.json").write_text(json.dumps({"prefix": prefix, "n": n, "file": Path(path).name, "ocr": ocr}), encoding="utf-8")
            stale = self._deep_dir(prefix) / f"{Path(path).stem}.json"      # read again: its deep read is out of date
            if stale.exists():
                stale.unlink()
            page = {"prefix": prefix, "n": n, "file": Path(path).name, "ocr": ocr, "match": self._match(ocr, prefix, n)}
            self.pages[(prefix, n)] = page
            self.write_soon()
            return page

    def get(self, prefix, n):
        return self.pages.get((prefix, n))

    def discard(self, prefix, n):
        """Forget a page's OCR (its photo was replaced)."""
        with self.lock:
            had = self.pages.pop((prefix, n), None)
            self.verdicts.pop((prefix, n), None)        # a new photo: the engine has cleared its decisions too
            for f in (self._dir(prefix) / f"{prefix}_{n:04d}.json", self._deep_dir(prefix) / f"{prefix}_{n:04d}.json"):
                if f.exists():
                    f.unlink()
            if had:
                self.write_soon()

    def load_saved(self):
        root = Path(self.cfg["base_dir"]) / "_ocr"
        with self.lock:
            for f in sorted(root.glob("*/*.json")) if root.exists() else []:
                try:
                    j = json.loads(f.read_text(encoding="utf-8"))
                    page = {**j, "match": self._match(j["ocr"], j["prefix"], j["n"])}
                    deep = self._deep_dir(j["prefix"]) / f.name
                    if deep.exists():
                        page["deep"] = json.loads(deep.read_text(encoding="utf-8"))
                        page["deep_match"] = self._match(page["deep"], j["prefix"], j["n"])
                    self.pages[(j["prefix"], j["n"])] = page
                except Exception:
                    pass

    def rematch_piece(self, prefix, notify=None):
        """Match one piece again (a word was added to or removed from it)."""
        with self.lock:
            for (pfx, n), p in self.pages.items():
                if pfx != prefix:
                    continue
                p["match"] = self._match(p["ocr"], pfx, n)
                if p.get("deep"):
                    p["deep_match"] = self._match(p["deep"], pfx, n)
                if notify:
                    notify(p)
            self.write_soon()

    def rematch(self, terms, notify=None):
        with self.lock:
            self.terms = terms
            for key, p in self.pages.items():
                p["match"] = self._match(p["ocr"], *key)
                if p.get("deep"):
                    p["deep_match"] = self._match(p["deep"], *key)
                if notify:
                    notify(p)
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
            if self._dirty:
                self.write_csvs()

    def flush(self):
        with self.lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if self._dirty:
                self.write_csvs()

    def for_prefix(self, prefix):
        with self.lock:
            return {n: p for (pfx, n), p in self.pages.items() if pfx == prefix}

    def write_csvs(self):
        self._dirty, self._last_write = False, time.time()
        base = Path(self.cfg["base_dir"])
        base.mkdir(parents=True, exist_ok=True)
        pr, mr = [], []
        for (prefix, n), p in sorted(self.pages.items()):
            m, o = p["match"], p["ocr"]
            pr.append([prefix, n, p["file"], m["status"], m["summary"], len(m["hits"]), "; ".join(m["labels"]),
                       "" if o.get("readable") is None else o["readable"], o.get("rated", True), o.get("engine", ""),
                       o.get("seconds", ""), o.get("rotation", "")])
            for h in all_hits(p):
                notes = "; ".join(x for x in (h["notes"], "deep read (check the photo)" if h.get("deep") else "") if x)
                mr.append([prefix, n, p["file"], m["status"], h["term"], h["group"], h["strength"], h["form"], notes, h["text"]])
        for name, header, rows in (("ocr_pages.csv", ["prefix", "number", "file", "status", "terms", "hit_count", "page_type", "legibility", "legibility_rated", "engine", "seconds", "rotation"], pr),
                                   ("matches.csv", ["prefix", "number", "file", "page_status", "term", "group", "strength", "matched_text", "notes", "line_text"], mr)):
            tmp = base / (name + ".tmp")
            with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f); w.writerow(header); w.writerows(rows)
            try:
                os.replace(tmp, base / name)
            except PermissionError:                     # file open in Excel: leave the old one, try again next time
                pass
