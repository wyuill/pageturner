"""Word list (CSV) loading and fuzzy matching of its terms against a page's OCR lines.

Strengths: HIT (strong), MAYBE (weaker / fuzzy), INFO (labels the page type, never a hit).
See word_list_template.csv for the columns.
"""
import csv, io, os, re, unicodedata
from pathlib import Path

from rapidfuzz.distance import Levenshtein


def lev(a, b, cut):
    """Edit distance; anything above `cut` is returned as cut + 1."""
    return Levenshtein.distance(a, b, score_cutoff=cut)


# ---------------------------------------------------------------- text helpers
def compact_map(raw):
    """Lower-case letters and digits only, plus the raw index each one came from."""
    if raw.isascii():                                    # nearly every line, and much quicker
        idx = [i for i, ch in enumerate(raw) if ch.isalnum()]
        return "".join([raw[i] for i in idx]).lower(), idx
    out, idx = [], []
    for i, ch in enumerate(raw):
        for c in unicodedata.normalize("NFKD", ch):
            if not unicodedata.combining(c) and c.isalnum():
                out.append(c.lower()); idx.append(i)
    return "".join(out), idx


def compact(s):
    return compact_map(s)[0]


def tolerance(n):
    """Letters that may differ. Short terms must match exactly."""
    return 0 if n <= 4 else 1 if n <= 8 else 2


def _brk(raw, p, q):
    """True if there is a word break between raw[p] and raw[q] (case and digit/letter changes count)."""
    if not raw[p].isalnum() or not raw[q].isalnum():
        return True
    if raw[p].isdigit() != raw[q].isdigit():
        return True
    return raw[p].islower() and raw[q].isupper()


def _start_ok(raw, a):
    return a == 0 or _brk(raw, a - 1, a)


def _edge_ok(raw, a, b):
    """True if raw[a:b] stands alone as a word."""
    return _start_ok(raw, a) and (b >= len(raw) or _brk(raw, b - 1, b))


def _short_ok(span, form_raw):
    """Forms of 3 characters or fewer must match case exactly or be all capitals (stops 'me' matching M.E.)."""
    r, f = re.sub(r"[^0-9A-Za-z]", "", span), re.sub(r"[^0-9A-Za-z]", "", form_raw)
    return not f or r == f or r == r.upper()


# ---------------------------------------------------------------- word list
def _mkform(raw, bare=False, fuzzy=False):
    c = compact(raw)
    if not c:
        return None
    t = tolerance(len(c)) if fuzzy else 0
    # any match, however loose, contains one of these t + 1 pieces exactly: [(where it starts in the form, piece)]
    size = len(c) // (t + 1)
    pieces = [(m * size, c[m * size:(m + 1) * size if m < t else len(c)]) for m in range(t + 1)]
    return {"raw": raw, "c": c, "tol": t, "bare": bare, "pieces": pieces}


def load_word_list(path):
    """Returns (terms, problems). terms is None if the file cannot be used at all."""
    data = Path(path).read_bytes()
    text = None
    for enc in ("utf-8-sig", "cp1252"):
        try:
            text = data.decode(enc); break
        except UnicodeDecodeError:
            pass
    if text is None:
        return None, ["Could not read the file's text encoding."]
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [r for r in csv.reader(io.StringIO(text), dialect)]
    if not rows:
        return None, ["The file is empty."]
    header = [h.strip().lower() for h in rows[0]]
    col = lambda p: next((i for i, h in enumerate(header) if h.startswith(p)), None)
    ci = {k: col(k) for k in ("term", "group", "strength", "needs_context", "variants")}
    if ci["term"] is None or ci["strength"] is None:
        return None, ["Needs at least 'term' and 'strength' columns in the first row. Compare with word_list_template.csv."]
    get = lambda r, k: (r[ci[k]].strip() if ci[k] is not None and ci[k] < len(r) else "")
    terms, problems = [], []
    for n, r in enumerate(rows[1:], 2):
        if not any(c.strip() for c in r):
            continue
        term, strength = get(r, "term"), get(r, "strength").upper()
        if not term:
            problems.append(f"Row {n}: empty term, skipped."); continue
        if strength not in ("HIT", "MAYBE", "INFO"):
            problems.append(f"Row {n} ({term}): strength must be HIT, MAYBE or INFO, skipped."); continue
        forms, seen = [], set()
        for k, raw in enumerate([term] + [v.strip() for v in get(r, "variants").split("|") if v.strip()]):
            f = _mkform(raw, fuzzy=(k == 0))          # variants are listed spellings: exact only
            if f and f["c"] not in seen:
                seen.add(f["c"]); forms.append(f)
        ctx_raw = get(r, "needs_context")
        ctx, ctxforms = "", []
        if ctx_raw.lower().startswith("surname"):
            ctx = "surname"
        elif ctx_raw and ctx_raw.lower() not in ("no", "none", "n"):
            ctxforms = [f for f in (_mkform(w.strip(), fuzzy=True) for w in ctx_raw.split("|") if w.strip()) if f]
            ctx = "words" if ctxforms else ""
            lead = term.split()[0] if term.split() else ""
            if lead.isdigit() and len(lead) >= 2 and lead not in seen:        # bare "426" needs context words
                forms.append(_mkform(lead, bare=True))
        terms.append({"term": term, "group": get(r, "group"), "strength": strength, "ctx": ctx,
                      "ctxforms": ctxforms, "forms": forms, "note": ""})
    if not terms:
        problems.append("No usable terms found.")
    return (terms or None), problems


def word_term(word):
    """A term for a word highlighted while working (not from the CSV): a strong, exact-or-close match."""
    form = _mkform(word, fuzzy=True)
    if not form:
        return None
    return {"term": word, "group": "added", "strength": "HIT", "ctx": "", "ctxforms": [], "forms": [form], "note": ""}


def append_term(path, word, group="added", strength="HIT"):
    """Add one term to the CSV word list, keeping its encoding, delimiter, column layout and line endings.
    Returns False if the term is already there. Raises OSError (e.g. the file is open in Excel) or ValueError."""
    path = Path(path)
    data = path.read_bytes()
    bom = data.startswith(b"\xef\xbb\xbf")
    enc = "utf-8"
    try:
        text = data[3 if bom else 0:].decode("utf-8")
    except UnicodeDecodeError:
        enc, text = "cp1252", data.decode("cp1252")
    try:
        dialect = csv.Sniffer().sniff(text[:4000], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    header = [h.strip().lower() for h in rows[0]] if rows else []
    col = lambda p: next((i for i, h in enumerate(header) if h.startswith(p)), None)
    ti, si, gi = col("term"), col("strength"), col("group")
    if ti is None or si is None:
        raise ValueError("the word list needs 'term' and 'strength' columns")
    if any(len(r) > ti and compact(r[ti]) == compact(word) for r in rows[1:]):
        return False
    row = [""] * len(header)
    row[ti], row[si] = word, strength
    if gi is not None:
        row[gi] = group
    newline = "\r\n" if "\r\n" in text or "\n" not in text else "\n"
    out = io.StringIO()
    csv.writer(out, delimiter=dialect.delimiter, lineterminator=newline).writerow(row)
    add = ("" if text.endswith(("\n", "\r")) else newline) + out.getvalue()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data + add.encode(enc, errors="replace"))
    try:
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
    return True


def typed_path(base):
    """Where the words are kept that were typed in, rather than in a list of your own."""
    return Path(base) / "_notes" / "words to look for.csv"


def typed(path):
    """The words in a list that was typed in, in order."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            return [r[0] for r in list(csv.reader(f))[1:] if r and r[0].strip()]
    except OSError:
        return []


def save_typed(path, words):
    """Make the list from words typed in. Each counts as a match when it is found, also if a letter or two was read wrongly."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows([("term", "strength"), *((w, "HIT") for w in words)])
    try:
        os.replace(tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


# ---------------------------------------------------------------- matching
class Line:
    def __init__(self, i, text, box):
        self.i, self.text, self.box = i, text, box
        self.J, self.idx = compact_map(text)
        x0, y0, x1, y1 = box
        self.cx, self.cy, self.h = (x0 + x1) / 2, (y0 + y1) / 2, max(y1 - y0, 1e-6)


def find_all(line, form):
    """All (raw_start, raw_end, letters_different) where the form occurs in the line."""
    J, c, t = line.J, form["c"], form["tol"]
    if not J:
        return []
    res = {}
    k = J.find(c)
    while k >= 0:
        res[(k, k + len(c))] = 0
        k = J.find(c, k + 1)
    if t:                                               # fuzzy: any match must contain one of t+1 exact pieces
        L = len(c)
        for off, piece in form["pieces"]:
            p = J.find(piece)
            while p >= 0:
                for s in range(max(0, p - off - t), p - off + t + 1):
                    for ln in range(L - t, L + t + 1):
                        e = s + ln
                        if e <= len(J) and (s, e) not in res and J[s] == c[0]:
                            d = lev(c, J[s:e], t)
                            if 0 < d <= t:
                                res[(s, e)] = d
                p = J.find(piece, p + 1)
    if not res:
        return []
    out = []
    spaced = bool(re.search(r"\s", form["raw"].strip()))
    for (s, e), d in res.items():
        a, b = line.idx[s], line.idx[e - 1] + 1
        raw = line.text[a:b]
        if d:                                           # loose matches must be whole words, no first-letter loss
            if not _edge_ok(line.text, a, b) or (not spaced and re.search(r"\s", raw)):
                continue
        elif len(c) <= 3:
            if not (_edge_ok(line.text, a, b) and _short_ok(raw, form["raw"])):
                continue
        elif len(c) <= 6 and not _start_ok(line.text, a):
            continue
        out.append((a, b, d))
    return out


RANK = {"HIT": 2, "MAYBE": 1}


def match_page(ocr_lines, terms):
    lines = [Line(i, l["text"], l["box"]) for i, l in enumerate(ocr_lines)]
    nbs, memo = {}, {}
    whole = "\n".join(line.J for line in lines)          # a form with no piece anywhere on the page is not looked for

    def nb(i):
        if i not in nbs:
            li = lines[i]
            nbs[i] = [i] + [j for j, l in enumerate(lines) if j != i and abs(l.cy - li.cy) <= 2.0 * max(l.h, li.h)
                            and abs(l.cx - li.cx) <= 0.45]
        return nbs[i]

    def found(j, form):
        k = (j, id(form))
        if k not in memo:
            memo[k] = bool(find_all(lines[j], form))
        return memo[k]

    cand, labels, surname_lines = [], [], set()
    for t in sorted(terms, key=lambda t: t["group"].lower() != "surname"):
        forms = [f for f in t["forms"] if any(piece in whole for _off, piece in f["pieces"])]
        for li, line in enumerate(lines if forms else ()):
            for form in forms:
                for a, b, d in find_all(line, form):
                    if t["strength"] == "INFO":
                        if t["term"] not in labels:
                            labels.append(t["term"])
                        continue
                    strength, notes = t["strength"], []
                    if d:
                        notes.append(f"fuzzy: {d} letter(s) differ")
                        strength = "MAYBE"
                    if t["ctx"] == "surname":
                        if not any(j in surname_lines for j in nb(li)):
                            continue
                        notes.append("surname nearby")
                    elif t["ctx"] == "words":
                        if any(found(j, cf) for j in nb(li) for cf in t["ctxforms"]):
                            notes.append("context found")
                        elif strength == "HIT":
                            strength = "MAYBE"; notes.append("no context nearby")
                        else:
                            continue
                    if t["group"].lower() == "surname":
                        surname_lines.add(li)
                    cand.append({"term": t["term"], "group": t["group"], "strength": strength, "form": line.text[a:b],
                                 "line": li, "a": a, "b": b, "d": d, "notes": "; ".join(notes)})
    cand.sort(key=lambda h: (-RANK[h["strength"]], h["d"], -(h["b"] - h["a"])))
    kept, used = [], {}
    for h in cand:
        sp = used.setdefault(h["line"], [])
        if any(h["a"] < b and h["b"] > a for a, b in sp):
            continue
        sp.append((h["a"], h["b"])); kept.append(h)
    kept.sort(key=lambda h: (h["line"], h["a"]))
    for h in kept:
        line = lines[h["line"]]
        n, (x0, y0, x1, y1) = max(len(line.text), 1), line.box
        fa, fb = h["a"] / n, h["b"] / n
        if (y1 - y0) > 1.5 * (x1 - x0):                  # vertical line (sideways page): split top to bottom
            h["box"] = [x0, y0 + (y1 - y0) * fa, x1, y0 + (y1 - y0) * fb]
        else:
            h["box"] = [x0 + (x1 - x0) * fa, y0, x0 + (x1 - x0) * fb, y1]
        h["text"] = line.text
    status = "HIT" if any(h["strength"] == "HIT" for h in kept) else "MAYBE" if kept else "NONE"
    order = sorted(kept, key=lambda h: -RANK[h["strength"]])
    return {"status": status, "hits": kept, "labels": labels,
            "summary": ", ".join(dict.fromkeys(h["term"] for h in order))}
