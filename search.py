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


def search_pages(query, pages, fuzzy=True):
    """pages: iterable of (prefix, n, ocr dict). Returns results sorted best first:
    [{"prefix", "n", "score", "tag", "line", "boxes": [{"box", "strength": "SEARCH"}]}]"""
    q = query.strip().lower()
    if not q:
        return []
    out = []
    for prefix, n, ocr in pages:
        best, best_line, best_tag, boxes = 0, "", "", []
        for l in ocr.get("lines", []):
            sc, tag = score_line(q, l["text"], fuzzy)
            if sc:
                boxes.append({"box": l["box"], "strength": "SEARCH"})
                if sc > best:
                    best, best_line, best_tag = sc, l["text"], tag
        if best:
            out.append({"prefix": prefix, "n": n, "score": best, "tag": best_tag, "line": best_line, "boxes": boxes})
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
