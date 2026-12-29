"""The date of a finding, as you type it: exact, rough ("about 1944", "summer 1944", "6 June 1944?"), open ("before June
1944") or a range ("between 6 and 8 June 1944", "1943-45"). read() gives the days it can mean, how sure it is, and one way of
writing it, so that the table and the timeline show every date alike. What you typed is what is kept."""
import re
from datetime import date
from functools import lru_cache
from typing import NamedTuple

from pageturner import dates


class When(NamedTuple):
    first: int          # first and last day it can mean, as day numbers
    last: int
    label: str          # the one way of writing it
    rough: str = ""     # "" exact, "about", "unsure", "before", "after", "range"


_MONTH = {m: i for i, name in enumerate(dates.NAMES, 1) for m in (name.lower(), name[:3].lower())} | {"sept": 9}
_SEASONS = {"spring": (3, 5), "summer": (6, 8), "autumn": (9, 11), "fall": (9, 11), "winter": (12, 14)}
_YEAR = r"(1\d{3}|20\d\d)"
_DMY = re.compile(rf"(?:(\d{{1,2}})(?:st|nd|rd|th)?(?:\s+of)?[\s.\-]+)?([a-z]{{3,9}})\.?,?[\s.\-]+{_YEAR}")
_MDY = re.compile(rf"([a-z]{{3,9}})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+{_YEAR}")
_UNSURE = re.compile(r"\(\s*\?\s*\)|\?|\b(?:probably|possibly|perhaps|maybe)\b")
_ABOUT = re.compile(r"^(?:c\.|ca\.|circa\b|about\b|around\b|approx(?:\.|imately\b)?|c(?=\s*\d)|~)\s*")
_PART = re.compile(r"^(early|mid|late)[\s\-]+")


def _whole(y, m=0, d=0):
    """(first, last) day of a day, a month or a year."""
    if not m:
        return date(y, 1, 1).toordinal(), date(y, 12, 31).toordinal()
    return dates.span((y, m, d))


def _short(a, b):
    """One way of writing the days a to b."""
    x, y = date.fromordinal(a), date.fromordinal(b)
    if x.month == 1 and x.day == 1 and y.month == 12 and y.day == 31:
        return str(x.year) if x.year == y.year else f"{x.year}\u2013{y.year}"
    return dates._span_label(a, b)


def _one(text):
    """(first, last) day of one date, or None."""
    try:
        if re.fullmatch(_YEAR, text):
            return _whole(int(text))
        m = _DMY.fullmatch(text)
        if m and m[2] in _MONTH:
            return _whole(int(m[3]), _MONTH[m[2]], int(m[1] or 0))
        m = _MDY.fullmatch(text)
        if m and m[1] in _MONTH:
            return _whole(int(m[3]), _MONTH[m[1]], int(m[2]))
        if len({k for k, *_ in dates.find_dates(text)}) > 1:      # "6-8 June 1944" is not one date
            return None
        got = dates.parse(text)                              # figures, other languages, signals
        return (got[0], got[1]) if got else None
    except (ValueError, OverflowError):                      # 31 February
        return None


def _single(text):
    """A date with "early", "mid", "late", a season or "1940s": (first, last, label) or None."""
    part = _PART.match(text)
    if part:
        rest = _single(text[part.end():])
        if not rest:
            return None
        a, b = rest[0], rest[1]
        third = (b - a + 1) // 3
        if third:
            i = ("early", "mid", "late").index(part[1])
            a, b = a + i * third, b if i == 2 else a + (i + 1) * third - 1
        return a, b, f"{part[1]} {rest[2]}"
    season = re.fullmatch(rf"(spring|summer|autumn|fall|winter)\s+{_YEAR}", text)
    if season:
        (m1, m2), y = _SEASONS[season[1]], int(season[2])
        return date(y, m1, 1).toordinal(), _whole(y + (m2 > 12), (m2 - 1) % 12 + 1)[1], f"{season[1]} {y}"
    decade = re.fullmatch(r"(1\d\d0|20\d0)'?s", text)
    if decade:
        y = int(decade[1])
        return date(y, 1, 1).toordinal(), date(y + 9, 12, 31).toordinal(), f"{y}s"
    got = _one(text)
    return (*got, _short(*got)) if got else None


def _pair(one, two):
    """Two ends of a range, the first of which may borrow the month and year of the second: "6-8 June 1944", "1943-45"."""
    one, two = one.strip(), two.strip()
    if re.fullmatch(r"\d\d", two) and re.search(rf"{_YEAR}$", one):
        two = re.search(rf"{_YEAR}$", one)[0][:2] + two
    end = _single(two)
    if not end:
        return None
    start = _single(one)
    if not start:
        month = re.search(rf"([a-z]{{3,9}})\.?,?\s+{_YEAR}$", two)
        year = re.search(rf"{_YEAR}$", two)
        if month and month[1] in _MONTH and re.fullmatch(r"\d{1,2}(?:st|nd|rd|th)?", one):
            start = _single(f"{one} {month[1]} {month[2]}")
        elif year:
            start = _single(f"{one} {year[0]}")
    if not start or start[0] > end[1]:
        return None
    return start[0], end[1]


@lru_cache(maxsize=4096)
def read(text):
    """When, or None if no date can be made out."""
    t = " ".join(str(text).split()).lower().replace("\u2013", "-").replace("\u2014", "-").rstrip(".,;")
    if not t:
        return None
    unsure = bool(_UNSURE.search(t))
    t = " ".join(_UNSURE.sub(" ", t).split()).strip(" ,")
    about = _ABOUT.match(t)
    if about:
        t = t[about.end():]
    q = "?" if unsure else ""

    def made(a, b, label, rough=""):
        if about:
            label, rough = f"c. {label}", rough or "about"
        return When(a, b, label + q, "unsure" if unsure and rough in ("", "about") else rough)

    side = re.match(r"(before|by|until|not later than|after|since|from|not before)\s+(.+)", t)
    if side:
        got = _single(side[2])
        if got:
            before = side[1] in ("before", "by", "until", "not later than")
            a, b = got[0], got[1]
            if before:
                b = a - 1 if side[1] == "before" else b
                return made(b - 365, b, f"{'before' if side[1] == 'before' else 'by'} {got[2]}", "before")
            a = b + 1 if side[1] == "after" else a
            return made(a, a + 365, f"{'after' if side[1] == 'after' else 'from'} {got[2]}", "after")
    got = _single(t)
    if got:
        early = got[2].split()[0] in ("early", "mid", "late", "spring", "summer", "autumn", "fall", "winter") or got[2].endswith("0s")
        return made(got[0], got[1], got[2], "about" if early else "")
    ranged = re.fullmatch(r"(?:between\s+(.+?)\s+(?:and|&)\s+(.+))|(?:(?:from\s+)?(.+?)\s*(?:\bto\b|\buntil\b|\s-\s)\s*(.+))", t)
    pairs = [(ranged[1] or ranged[3], ranged[2] or ranged[4])] if ranged else []
    pairs += [(t[:i], t[i + 1:]) for i, c in enumerate(t) if c in "-/"]            # "6-8 June 1944", "1943-45"
    for one, two in pairs:
        got = _pair(one, two)
        if got:
            return made(*got, _short(*got), "range")
    found = dates.find_dates(t)                              # a date among other words
    if found:
        spans = [dates.span(k) for k, *_ in found]           # "30 Apr/1 May 44" is both
        a, b = min(s[0] for s in spans), max(s[1] for s in spans)
        return made(a, b, _short(a, b), "range" if len(set(spans)) > 1 else "about")
    year = re.search(rf"(?<!\d){_YEAR}(?!\d)", t)
    if year:
        a, b = _whole(int(year[1]))
        return made(a, b, " ".join(str(text).split()).rstrip("?"), "about")
    return None


def shown(text):
    """A date in the one way of writing it; as you typed it if none can be made out."""
    got = read(text)
    return got.label if got else " ".join(str(text).split())
