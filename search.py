"""Search the OCR text of saved pages: exact, fuzzy (spelling slips) and sounds-alike matches."""
import re

try:
    from rapidfuzz import fuzz
except ImportError:                     # fuzzy matching is skipped without rapidfuzz
    fuzz = None


def phonetic_key(word):
    """A rough sounds-alike key: Smyth ~ Smith, Phillips ~ Filips."""
    w = re.sub(r"[^a-z]", "", word.lower())
    if len(w) <= 2:
        return w
    w = re.sub(r"s$", "", w)
    w = w.replace("ph", "f").replace("ck", "k").replace("c", "k").replace("q", "k")
    w = w.replace("y", "i").replace("z", "s").replace("gh", "")
    w = re.sub(r"([a-z])\1+", r"\1", w)
    return w[0] + re.sub(r"[aeiou]", "", w[1:])


def score_line(q, text, fuzzy=True):
    """(score 0-100, tag) for how well one OCR line matches the query."""
    low = text.lower()
    if q in low:
        return 100, "exact"
    if not fuzzy:
        return 0, ""
    q_words = re.findall(r"[a-z0-9]+", q)
    if not q_words:
        return 0, ""
    best, tag = 0, ""
    line_words = re.findall(r"[a-z0-9]+", low)
    if fuzz is not None:
        for lw in line_words:
            if abs(len(lw) - len(q_words[0])) > 3:
                continue
            sc = fuzz.ratio(q_words[0], lw)
            if sc >= 72 and sc > best:
                best, tag = int(sc), f"~{int(sc)}%"
    if best < 85 and len(q_words[0]) >= 3:
        qk = phonetic_key(q_words[0])
        if any(len(lw) >= 3 and phonetic_key(lw) == qk for lw in line_words):
            best, tag = 85, "sounds like"
    return best, tag


_WORD = re.compile(r"[^\W_]+")


def line_spans(q, text, fuzzy=True):
    """[(a, b)] character ranges of a line that match the query (lower case): every exact occurrence, else the
    words that are spelled like it or sound alike."""
    low = text.lower()
    spans, k = [], low.find(q)
    while k >= 0:
        spans.append((k, k + len(q)))
        k = low.find(q, k + len(q))
    if spans or not fuzzy:
        return spans
    sc, _ = score_line(q, text, fuzzy)
    q_words = re.findall(r"[a-z0-9]+", q)
    if not sc or not q_words:
        return []
    first, key = q_words[0], phonetic_key(q_words[0])
    for m in _WORD.finditer(low):
        w = m.group()
        alike = fuzz is not None and abs(len(w) - len(first)) <= 3 and fuzz.ratio(first, w) >= 72
        if alike or (len(first) >= 3 and len(w) >= 3 and phonetic_key(w) == key):
            spans.append((m.start(), m.end()))
    return spans


def span_box(line, a, b):
    """The part of a line's box covering characters a:b (assuming even spacing)."""
    x0, y0, x1, y1 = line["box"]
    n = max(len(line["text"]), 1)
    fa, fb = a / n, b / n
    if (y1 - y0) > 1.5 * (x1 - x0):                      # vertical line (sideways page): split top to bottom
        return [x0, y0 + (y1 - y0) * fa, x1, y0 + (y1 - y0) * fb]
    return [x0 + (x1 - x0) * fa, y0, x0 + (x1 - x0) * fb, y1]


def find_hits(query, pages, fuzzy=True):
    """Every place the query is found, in reading order, for "3 of 7" style stepping.
    pages: iterable of (prefix, n, {"ocr": lines, "deep": lines, "notes": [text]}).
    Returns [{"prefix", "n", "source": "ocr"/"deep"/"note", "line", "a", "b", "box" or None}]."""
    q = query.strip().lower()
    out = []
    if not q:
        return out
    for prefix, n, parts in sorted(pages, key=lambda p: (p[0], p[1])):
        for source in ("ocr", "deep"):
            for i, line in enumerate(parts.get(source) or []):
                out += [{"prefix": prefix, "n": n, "source": source, "line": i, "a": a, "b": b,
                         "box": span_box(line, a, b)} for a, b in line_spans(q, line["text"], fuzzy)]
        for i, text in enumerate(parts.get("notes") or []):
            out += [{"prefix": prefix, "n": n, "source": "note", "line": i, "a": a, "b": b, "box": None}
                    for a, b in line_spans(q, text, False)]
    return out


def search_pages(query, pages, fuzzy=True):
    """pages: iterable of (prefix, n, ocr dict). Returns results sorted best first:
    [{"prefix", "n", "score", "tag", "line", "boxes": [{"box", "strength": "SEARCH"}], "source", "sources"}]. A line can have
    a "source" ("note", "tag"...): that of the best line, and those of every line found, are given back."""
    q = query.strip().lower()
    if not q:
        return []
    out = []
    for prefix, n, ocr in pages:
        best, best_line, best_tag, boxes, matched, source, sources = 0, "", "", [], 0, "", []
        for l in ocr.get("lines", []):
            sc, tag = score_line(q, l["text"], fuzzy)
            if sc:
                matched += 1
                sources.append(l.get("source", ""))
                boxes += [{"box": span_box(l, a, b), "strength": "SEARCH"} for a, b in line_spans(q, l["text"], fuzzy)] \
                    or [{"box": l["box"], "strength": "SEARCH"}]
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
