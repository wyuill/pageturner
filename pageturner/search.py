"""Search the OCR text of saved pages: exact, fuzzy (spelling slips) and sounds-alike matches."""
import re
from functools import lru_cache

from rapidfuzz import fuzz


@lru_cache(maxsize=1 << 16)
def phonetic_key(word):
    """A rough sounds-alike key: Smyth ~ Smith, Phillips ~ Filips. "" if there is nothing to go by."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if len(w) <= 2:
        return w
    w = re.sub(r"s$", "", w)
    w = w.replace("ph", "f").replace("ck", "k").replace("c", "k").replace("q", "k")
    w = w.replace("y", "i").replace("z", "s").replace("gh", "")
    w = re.sub(r"([a-z])\1+", r"\1", w)
    return w[:1] + re.sub(r"[aeiou]", "", w[1:])


_WORD = re.compile(r"[^\W_]+")


class Query:
    """What was typed in a search box, looked for in one line after another. The same words come up again and again, so how
    alike each is to the words typed is worked out once."""

    def __init__(self, text, fuzzy=True):
        self.q = text.strip().lower()
        self.words = _WORD.findall(self.q) if fuzzy else []
        self.keys = [phonetic_key(w) if len(w) >= 3 else "" for w in self.words]
        self.known = {}                 # a word on the page -> how alike it is to each word typed: [(score, how)]

    def _alike(self, w):
        got = self.known.get(w)
        if got is None:
            got = []
            for q, key in zip(self.words, self.keys):
                score, how = 0, ""
                if q == w:
                    score = 100
                elif len(q) >= 3 or len(self.words) == 1:                # short words in a longer search must be the same
                    if abs(len(w) - len(q)) <= 3 and (r := fuzz.ratio(q, w)) >= 72:
                        score, how = int(r), f"~{int(r)}%"
                    if score < 85 and key and len(w) >= 3 and phonetic_key(w) == key:
                        score, how = 85, "sounds like"
                got.append((score, how))
            self.known[w] = got = got if any(s for s, _h in got) else ()
        return got

    def find(self, text):
        """(score 0-100, how, [(a, b)]) for one line. 100 only when it has exactly what was typed; else every word typed has
        to be there, or one like it, and the score is their average."""
        low = text.lower()
        spans, k = [], low.find(self.q)
        while k >= 0 and self.q:
            spans.append((k, k + len(self.q)))
            k = low.find(self.q, k + len(self.q))
        if spans:
            return 100, "exact", spans
        if not self.words:
            return 0, "", []
        best = [(0, "")] * len(self.words)
        for m in _WORD.finditer(low):
            got = self._alike(m.group())
            if got:
                spans.append(m.span())
                best = [max(b, g, key=lambda t: t[0]) for b, g in zip(best, got)]
        if not all(s for s, _h in best):
            return 0, "", []
        if len(best) == 1:
            return min(best[0][0], 99), best[0][1] or "same word", spans
        hows = {h for _s, h in best if h}
        score = min(97, sum(s for s, _h in best) // len(best))
        return score, "all the words" if not hows else hows.pop() if hows == {"sounds like"} else f"~{score}%", spans


def score_line(q, text, fuzzy=True):
    """(score 0-100, tag) for how well one OCR line matches the query."""
    return Query(q, fuzzy).find(text)[:2]


def line_spans(q, text, fuzzy=True):
    """[(a, b)] character ranges of a line that match the query: every exact occurrence, else the words that are spelled
    like it or sound alike."""
    return Query(q, fuzzy).find(text)[2]


def span_box(line, a, b):
    """The part of a line's box covering characters a:b (assuming even spacing)."""
    x0, y0, x1, y1 = line["box"]
    n = max(len(line["text"]), 1)
    fa, fb = a / n, b / n
    if (y1 - y0) > 1.5 * (x1 - x0):                      # vertical line (sideways page): split top to bottom
        return [x0, y0 + (y1 - y0) * fa, x1, y0 + (y1 - y0) * fb]
    return [x0 + (x1 - x0) * fa, y0, x0 + (x1 - x0) * fb, y1]


def in_order(parts):
    """{(reader, line): how manieth it is on the page} (parts: see deep_read.in_place)"""
    return {at: k for k, at in enumerate(("deep" if kind == "deep" else "ocr", i) for kind, idx in parts for i in idx)}


def same_lines(fast, deep, parts):
    """{place in fast: place in deep} of the lines that both readers read, known by their words (parts: see deep_read.in_place). The deep
    read's own places are rough: its lines are spread evenly over the area they were read in."""
    out = {}
    for (kind, js), (after, under) in zip(parts, parts[1:]):
        if (kind, after) != ("deep", "under"):
            continue
        js = [j for j in js if any(deep[j]["box"])]
        for i in under:
            words, spot = fast[i]["text"].lower(), sum(fast[i]["box"])
            found = [(fuzz.partial_ratio(words, deep[j]["text"].lower(), score_cutoff=75), -abs(sum(deep[j]["box"]) - spot), j)
                     for j in js if len(words) >= 4 and len(deep[j]["text"]) >= .6 * len(words)]
            if found and max(found)[0]:
                out[i] = max(found)[2]
    return out


def place_of(fast, deep, same, j):
    """Where line j of the deep read is: where the fast reader saw its words (same: see same_lines), or else roughly."""
    mine, box = [fast[i] for i, k in same.items() if k == j], deep[j]["box"]
    if not mine:
        return box
    long = max(mine, key=lambda l: len(l["text"]))["box"]
    up = 0 if long[3] - long[1] > 1.5 * (long[2] - long[0]) else 1             # sideways page: the lines are beside each other
    row = [l for l in mine if long[up] <= (l["box"][up] + l["box"][up + 2]) / 2 <= long[up + 2]]
    out = [f(l["box"][k] for l in row) for k, f in enumerate((min, min, max, max))]
    if sum(len(l["text"]) for l in row) < .6 * len(deep[j]["text"]):          # it saw only part of the line
        out[1 - up], out[3 - up] = min(out[1 - up], box[1 - up]), max(out[3 - up], box[3 - up])
    return out


def find_hits(query, pages, fuzzy=True):
    """Every place the query is found, in reading order, for "3 of 7" style stepping.
    pages: iterable of (prefix, n, {"ocr": lines, "deep": lines, "notes": [text], "parts": the order they are in, see deep_read.in_place}).
    Returns [{"prefix", "n", "source": "ocr"/"deep"/"note", "line", "a", "b", "box" or None}]."""
    q, plain, out = Query(query, fuzzy), Query(query, False), []
    if not q.q:
        return out
    for prefix, n, parts in sorted(pages, key=lambda p: (p[0], p[1])):
        here = []
        for source in ("ocr", "deep"):
            for i, line in enumerate(parts.get(source) or []):
                here += [{"prefix": prefix, "n": n, "source": source, "line": i, "a": a, "b": b,
                         "box": span_box(line, a, b)} for a, b in q.find(line["text"])[2]]
        if here and parts.get("deep") and "parts" in parts:
            order = in_order(parts["parts"]())
            here.sort(key=lambda h: (order.get((h["source"], h["line"]), len(order)), h["a"]))
        out += here
        for i, text in enumerate(parts.get("notes") or []):
            out += [{"prefix": prefix, "n": n, "source": "note", "line": i, "a": a, "b": b, "box": None}
                    for a, b in plain.find(text)[2]]
    return out


def search_pages(query, pages, fuzzy=True):
    """pages: iterable of (prefix, n, ocr dict). Returns results sorted best first:
    [{"prefix", "n", "score", "tag", "line", "boxes": [{"box", "strength": "SEARCH"}], "source", "sources"}]. A line can have
    a "source" ("deep", "note", "tag"...): that of the best line, and those of every line found, are given back."""
    q = Query(query, fuzzy)
    if not q.q:
        return []
    out = []
    for prefix, n, ocr in pages:
        best, best_line, best_tag, boxes, matched, source, sources = 0, "", "", [], 0, "", []
        for l in ocr.get("lines", []):
            sc, tag, spans = q.find(l["text"])
            if sc:
                matched += 1
                sources.append(l.get("source", ""))
                boxes += [{"box": span_box(l, a, b), "strength": "SEARCH"} for a, b in spans]
                if sc > best:
                    best, best_line, best_tag, source = sc, l["text"], tag, sources[-1]
        if best:
            out.append({"prefix": prefix, "n": n, "score": best, "tag": best_tag, "line": best_line, "boxes": boxes,
                        "lines": matched, "source": source, "sources": list(dict.fromkeys(sources))})
    out.sort(key=lambda r: (-r["score"], r["prefix"], r["n"]))
    return out


# ---------------------------------------------------------------- running text and match context
def page_text(lines):
    """Join a page's OCR lines (already in reading order) into running text.
    Returns (text, starts): starts[i] is where line i begins in text. A big gap above a line starts a new paragraph."""
    parts, starts, pos = [], [], 0
    prev = None
    for l in lines:
        if prev is None:
            sep = ""
        else:
            h = max(prev["box"][3] - prev["box"][1], 1e-6)
            sep = "\n" if l["box"][1] - prev["box"][3] > 1.2 * h else " "
        parts.append(sep)
        pos += len(sep)
        starts.append(pos)
        parts.append(l["text"])
        pos += len(l["text"])
        prev = l
    return "".join(parts), starts


_END = re.compile(r"[.!?](?=\s|$)|\n")


def sentence_context(lines, line_i, a, b, max_len=260):
    """The sentence around characters a:b of line line_i, as (before, match, after). Sentences end at . ! ? or a
    paragraph break; very long ones are trimmed around the match with '...'."""
    text, starts = page_text(lines)
    if not (0 <= line_i < len(starts)):
        return "", "", ""
    s, e = starts[line_i] + a, starts[line_i] + b
    begin = 0
    for m in _END.finditer(text, 0, s):
        begin = m.end()
    m = _END.search(text, e)
    end = m.end() if m and m.group() != "\n" else (m.start() if m else len(text))
    before, match, after = text[begin:s].lstrip(), text[s:e], text[e:end].rstrip()
    room = max(max_len - len(match), 40)
    if len(before) > room // 2:
        before = "\u2026" + before[-(room // 2):].lstrip()
    if len(after) > room - len(before):
        after = after[:max(room - len(before), 20)].rstrip() + "\u2026"
    return before.replace("\n", " "), match, after.replace("\n", " ")
