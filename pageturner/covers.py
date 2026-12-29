"""Guess which pages are covers (the start of a new item within a piece), and a title for the item.

This only ever suggests: the user accepts or rejects, and can mark any page as the start of an item by hand.
Several weak signs are added up: the words "War Diary", a month and year, very little text, large lettering and
paper of a different colour from the pages around it. Printed form headings ("Intelligence Summary", "C.2118")
repeat on ordinary diary pages, so they count for little on their own.
"""
import re

import numpy as np

THRESHOLD = 3.0
_MONTH = r"(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?"
_DATE = re.compile(rf"\b{_MONTH}[\s,./-]*(?:19)?(?:3[89]|4\d)\b|\b{_MONTH}[\s,./-]*19\d\d\b", re.I)


def _colour_gap(colour, others):
    """How different a page's paper is from the pages around it (Lab distance, colour counting more than light)."""
    if not colour or not others:
        return 0.0
    d = (np.array(colour, float) - np.median(np.array(others, float), axis=0)) * [0.4, 1.5, 1.5]
    return float(np.linalg.norm(d))


def _height(line):
    x0, y0, x1, y1 = line["box"]
    return min(x1 - x0, y1 - y0)


def score(lines, colour=None, neighbours=()):
    """(score, [reasons]) for a page. lines: OCR lines; colour / neighbours: median Lab paper colours."""
    text = " ".join(l["text"] for l in lines)
    squashed = re.sub(r"[^a-z0-9]", "", text.lower())
    words = len(re.findall(r"[A-Za-z0-9]{2,}", text))
    total, why = 0.0, []

    def add(points, reason):
        nonlocal total
        total += points
        why.append(reason)
    if "wardiary" in squashed:
        add(2.0, 'says "War Diary"')
    if "intelligencesummary" in squashed or "c2118" in squashed:
        add(0.5, "diary form heading")
    if _DATE.search(text):
        add(0.5, "has a month and year")
    if words <= 25:
        add(1.0, "very little text")
    elif words <= 60:
        add(0.5, "not much text")
    elif words > 150:
        add(-1.5, "full of text")
    heights = [_height(l) for l in lines if len(l["text"].strip()) > 2]
    if len(heights) >= 3 and max(heights) >= 1.8 * float(np.median(heights)):
        add(1.0, "large lettering")
    if _colour_gap(colour, [c for c in neighbours if c]) > 14:
        add(1.5, "different paper colour")
    return total, why


def title_for(lines):
    """A starting title from the page's text, for the user to edit: e.g. "War Diary, March 1945"."""
    text = " ".join(l["text"] for l in lines)
    squashed = re.sub(r"[^a-z]", "", text.lower())
    name = "War Diary" if "wardiary" in squashed else \
        "Intelligence Summary" if "intelligencesummary" in squashed else ""
    m = _DATE.search(text)
    date = " ".join(m.group().replace(".", " ").split()).title() if m else ""
    if not name:
        big = max((l for l in lines if len(l["text"].strip()) > 3), key=_height, default=None)
        name = big["text"].strip()[:60].title() if big else "Untitled item"
    return f"{name}, {date}" if date else name


def suggest(lines, colour=None, neighbours=()):
    """{"title", "why"} if the page looks like a cover, else None."""
    total, why = score(lines, colour, neighbours)
    return {"title": title_for(lines), "why": why} if total >= THRESHOLD else None
