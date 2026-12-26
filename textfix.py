"""Your corrections to the text of a page.

What the readers read is never changed on disk (_ocr and _deep). A correction is kept beside your notes and laid over it, so
everything that uses the text (search, matches, dates, names, translation, the CSV files, the PDF) sees the corrected text, and
what was read can always be brought back. One correction is about one line as it was read:

    {"was": the line as read, "now": [the lines instead of it], "box": where it is}

now is [] for a line that was removed, and has more than one line when lines were added after it. was is None for lines
typed on a page where nothing was read. "kept": True says that a line the deep read seemed to be guessing is right as it is.
As it says what the line was, and where, a correction finds its line again when the page is read again. If it cannot, it is
not guessed at: it is kept and shown as not placed (see apply)."""
import difflib

try:
    from rapidfuzz import fuzz

    def _alike(a, b):
        return fuzz.ratio(a, b) / 100
except ImportError:
    def _alike(a, b):
        return difflib.SequenceMatcher(None, a, b).ratio()

READERS = ("ocr", "deep")
NEAR = {"ocr": 0.04, "deep": 0.08}       # how far a line may have moved (of the page); the deep read's places are rougher
DISTINCT = 12                            # a line of this many letters is known by its words, wherever it is now


def _far(a, b):
    return max(abs(a[0] + a[2] - b[0] - b[2]), abs(a[1] + a[3] - b[1] - b[3])) / 2


def _place(lines, fixes, near):
    """({line index: its correction}, [corrections that have no line here])."""
    spot, waiting = {}, []

    def take(fix, ok):
        found = [i for i, l in enumerate(lines) if i not in spot and ok(l, _far(l["box"], fix["box"]))]
        if found:
            spot[min(found, key=lambda i: _far(lines[i]["box"], fix["box"]))] = fix
        return bool(found)

    for fix in fixes:                    # the same line, word for word
        if fix["was"] is None or not take(fix, lambda l, far, w=fix["was"]: l["text"] == w and (far <= near or len(w) >= DISTINCT)):
            waiting.append(fix)
    lost = []
    for fix in waiting:                  # read a little differently this time, or read rightly
        if fix["was"] is None or not take(fix, lambda l, far, f=fix: far <= near and (
                _alike(l["text"], f["was"]) >= 0.75 or f["now"] == [l["text"]])):
            lost.append(fix)
    return spot, lost


def apply(lines, fixes, reader="ocr"):
    """(the lines with your corrections, [corrections that could not be placed]). Each line gets "src", the index of the line
    as read that it comes from; the ones you changed or added also get "edited", and every line you have said something about gets
    "yours" (and "kept", if that was that it is right)."""
    if not fixes:
        return lines, []
    spot, lost = _place(lines, fixes, NEAR[reader])
    out = []
    for i, l in enumerate(lines):
        now = spot[i]["now"] if i in spot else [l["text"]]
        for text in [l["text"]] if i in spot and spot[i].get("kept") else now:
            new = {**l, "text": text, "src": i, **({"yours": True} if i in spot else {}),
                   **({"kept": True} if i in spot and spot[i].get("kept") else {})}
            if text != l["text"]:
                new["edited"] = True
                if "conf" in new:
                    new["conf"] = 1.0
            out.append(new)
    if not lines:
        for fix in [f for f in lost if f["was"] is None]:
            lost.remove(fix)
            out += [{"text": t, "conf": 1.0, "box": [0.0, 0.0, 0.0, 0.0], "src": 0, "edited": True} for t in fix["now"]]
    return out, lost


def changes(read, lines, hidden=()):
    """How many lines were corrected, added or removed. hidden: see compare."""
    if lines is read:
        return 0
    return sum(bool(l.get("edited")) for l in lines) + len(set(range(len(read))) - {l.get("src", i) for i, l in enumerate(lines)} - set(hidden))


def align(old, new):
    """For each new line, the index of the old line it is an edit of, or None if it was added."""
    out = [None] * len(new)
    for op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op == "equal" or op == "replace" and a1 - a0 == b1 - b0:
            out[b0:b1] = range(a0, a1)
        elif op == "replace":            # lines were also added or removed here: pair the ones most alike, in order
            best = {}

            def pair(i, j):
                if i == a1 or j == b1:
                    return 0.0, None
                if (i, j) not in best:
                    same = _alike(old[i], new[j])
                    best[i, j] = max((pair(i + 1, j)[0], "removed"), (pair(i, j + 1)[0], "added"),
                                     (same + pair(i + 1, j + 1)[0] if same >= 0.3 else -1.0, "same"))
                return best[i, j]
            for i in range(a1, a0 - 1, -1):              # from the end, so that it never goes deep
                for j in range(b1, b0 - 1, -1):
                    pair(i, j)
            i, j = a0, b0
            while i < a1 and j < b1:
                step = pair(i, j)[1]
                if step == "same":
                    out[j] = i
                i, j = i + (step != "added"), j + (step != "removed")
    return out


def compare(read, shown, texts, hidden=()):
    """The corrections that turn the lines as read into these texts. shown: the lines the person was editing (from apply).
    hidden: indexes of lines as read that were not among them, so nothing is said about those."""
    texts = [t for t in (" ".join(t.split()) for t in texts) if t]
    if not read:
        return [{"was": None, "now": texts, "box": [0.0, 0.0, 0.0, 0.0]}] if texts else []
    if texts == [" ".join(l["text"].split()) for i, l in enumerate(read) if i not in hidden]:         # all put back as it was read
        return [fix(read[l["src"]], [l["text"]], kept=True) for l in shown if l.get("kept") and l["text"] == read[l["src"]]["text"]]
    came = [l.get("src", i) for i, l in enumerate(shown)]
    now, before, at = {}, [], None
    for text, i in zip(texts, align([l["text"] for l in shown], texts)):
        if i is not None:
            at = came[i]
        if at is None:
            before.append(text)          # typed above the first line
        else:
            now.setdefault(at, []).append(text)
    if before:
        first = min(now, default=0)
        now[first] = before + now.get(first, [])
    kept, out = {i for i, l in zip(came, shown) if l.get("kept")}, []
    for i, l in enumerate(read):
        same = now.get(i, []) == [" ".join(l["text"].split())]
        if i not in hidden and (not same or i in kept):
            out.append(fix(l, now.get(i, []), kept=same))
    return out


def fix(line, now, kept=False):
    """One correction: these lines instead of a line as read."""
    return {"was": line["text"], "now": now, "box": [round(float(v), 4) for v in line["box"]], **({"kept": True} if kept else {})}
