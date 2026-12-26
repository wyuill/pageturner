"""Find the dates written on pages, for a chronological index (e.g. of a war diary).

British order (day first), and also "June 6th, 1944". A day and month without a year ("12 Mar", as in diary entries)
is listed only if the page gives exactly one year elsewhere, and is marked as assumed. Two-digit years are taken as
1914-19 or 1937-49; other figures there are usually not years at all. French, German and Italian months are known, and so
are the date-time groups of signals ("121900A DEC 44") and common misreadings of a month between a day and a year ("3 hug 45").
"""
import heapq
import re
from datetime import date
from functools import lru_cache

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
         "November", "December")
_FOREIGN = {word: i for i, words in enumerate((
    "janvier januar gennaio", "février fevrier februar febbraio", "mars märz maerz marzo", "avril aprile", "mai maggio",
    "juin juni giugno", "juillet juli luglio", "août aout agosto", "septembre settembre", "octobre oktober okt ottobre",
    "novembre", "décembre decembre dezember dez dicembre"), 1) for word in words.split()}
_MISREAD = {word: i for i, words in enumerate((
    "jen jon", "fob fcb feh", "nar mer", "anr apl", "hay nay kay", "juno junc", "jui jnl", "hug auc ang aug aus", "sop scp",
    "oot oet 0ct", "nev hov nov", "doc dcc deo dee dec"), 1) for word in words.split()}
_ANY = "|".join(sorted(_FOREIGN, key=len, reverse=True))
_M = (rf"(?P<mon>{_ANY}|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|"
      r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?![^\W\d_])\.?")
_LOOSE = _M.replace("(?P<mon>", "(?P<mon>" + "|".join(_MISREAD) + "|")      # only between a day and a year
_DAY = r"(?P<day>[0-3]?\d)(?:\s?(?:st|nd|rd|th))?"
_YEAR = r"(?P<year>(?:18|19|20)\d\d|'?\d\d)(?!\d)"
_OF = r"(?:[\s.\-]*|\s+of\s+(?:the\s+month\s+of\s+)?)"                       # "5 June", "5-Jun", "the 5th of June"
_RANGE = re.compile(rf"(?<![\w/]){_DAY}\s?(?:-|\u2013|to)\s?(?P<day2>[0-3]?\d)(?:\s?(?:st|nd|rd|th))?{_OF}{_M}"
                    rf"[\s,.\-]*{_YEAR}", re.I)
_WORDS = re.compile(rf"(?<![\w/]){_DAY}{_OF}{_LOOSE}[\s,.\-]*{_YEAR}", re.I)
# two days in different months with the year only once: "30 Apr/1 May 44", "28th of May to 3rd of June 1944"
_TWO = re.compile(rf"(?<![\w/]){_DAY}{_OF}{_M}\s?(?:[-\u2013/&]|to|and|until)\s?" + rf"{_DAY}{_OF}{_M}".replace("day>", "day2>").replace(
    "mon>", "mon2>") + rf"[\s,.\-]*{_YEAR}", re.I)
_SIGNAL = re.compile(rf"(?<![\w/])(?P<day>[0-3]\d)[0-2]\d[0-5]\d\s?[A-Z]?\s?{_LOOSE}\s?{_YEAR}", re.I)      # day, hour, minute, zone
_MONTH_FIRST = re.compile(rf"(?<![a-z]){_M}\s*{_DAY}(?!\d)[\s,.]*(?P<year>(?:18|19|20)\d\d|'\d\d)(?!\d)", re.I)
_MONTH_YEAR = re.compile(rf"(?<![a-z]){_M}[\s,.\-]*{_YEAR}", re.I)
_NUMBERS = re.compile(r"(?<![\w/.\-])(?P<day>[0-3]?\d)(?P<sep>[/.\-])(?P<mon>[01]?\d)(?P=sep)"
                      r"(?P<year>(?:18|19|20)\d\d|\d\d)(?![\w/]|[.\-]\d)")
_BARE = re.compile(rf"(?<![\w/.]){_DAY}{_OF}{_M}(?!\s*'?\d)", re.I)
_DASH_BETWEEN_DATES = re.compile(r"(?<=\d[/.]\d\d)\s?[-\u2013]\s?(?=\d{1,2}[/.]\d)|(?<=[a-z][\s.\-]\d\d)\s?/\s?(?=\d{1,2}\s?[a-z]{3})", re.I)
_UNIT = re.compile(r"\s*(?:miles?|yards?|yds?|hrs|hours|men|ors|offrs|rounds|tons|feet|ft)\b", re.I)


def _make(year, month, day, after=""):
    short = len(year.lstrip("'")) == 2
    y = int(year.lstrip("'")) + (1900 if short else 0)
    if short and (not (1914 <= y <= 1919 or 1937 <= y <= 1949) or _UNIT.match(after)):
        return None
    try:
        date(y, month, day or 1)
    except ValueError:
        return None
    return (y, month, day)


def _month(text):
    if text.isdigit():
        return int(text)
    word = text.lower()
    return _FOREIGN.get(word) or _MISREAD.get(word) or _MONTHS.index(word[:3]) + 1


def find_dates(text):
    """[((year, month, day), a, b)] in the order written; day is 0 for "March 1944"."""
    return list(_find_dates(text)) if _FIGURE.search(text) else []


_FIGURE = re.compile(r"\d")                              # most lines have no figure in them, so no date


@lru_cache(maxsize=1 << 15)                              # the same lines are looked at each time the Dates tab is shown
def _find_dates(text):
    text = _DASH_BETWEEN_DATES.sub(lambda m: " " * len(m.group()), text)     # "1.4.44-30.4.44" and "31 Dec 44/1 Jan 45" are two dates
    out, taken = [], []
    for m in _TWO.finditer(text):
        first, last = _month(m["mon"]), _month(m["mon2"])
        end = _make(m["year"], last, int(m["day2"]), text[m.end():]) if int(m["day2"]) else None
        start = _make(str(end[0] - (first > last)), first, int(m["day"])) if end and int(m["day"]) else None      # 31 Dec/1 Jan 45
        if start:
            taken.append(m.span())
            out += [(start, m.start(), m.end()), (end, m.start(), m.end())]
    for pattern in (_RANGE, _SIGNAL, _WORDS, _NUMBERS, _MONTH_FIRST, _MONTH_YEAR):
        for m in pattern.finditer(text):
            if any(m.start() < b and m.end() > a for a, b in taken):
                continue
            g = m.groupdict()
            days = [int(g[k]) for k in ("day", "day2") if k in g] or [0]
            if "day" in g and 0 in days:
                continue
            keys = [_make(m["year"], _month(m["mon"]), d, text[m.end():]) for d in days]
            if all(keys):
                taken.append(m.span())
                out += [(k, m.start(), m.end()) for k in keys]
    return sorted(out, key=lambda d: (d[1], d[0]))


def find_without_year(text, taken=()):
    """[((month, day), a, b)] for "12 Mar" style entries. The month must be capitalised ("march 2 miles" is not one)."""
    out = []
    for m in _BARE.finditer(text) if _FIGURE.search(text) else ():
        if m["mon"][0].isupper() and int(m["day"]) and not _UNIT.match(text[m.end():]) \
                and not any(m.start() < b and m.end() > a for a, b in taken):
            out.append(((_month(m["mon"]), int(m["day"])), m.start(), m.end()))
    return out


# How near two dates must be to count together, in days. Not calendar weeks or years: 28 December 1944 is a week from
# 3 January 1945, and nearly a year from 3 January 1944.
WITHIN = {"day": 0, "week": 7, "month": 31, "quarter": 92, "year": 366}
PERIODS = tuple(WITHIN)


def span(key):
    """(first, last) day a date can mean, as day numbers: "March 1944" is any day of that March."""
    y, m, d = key
    first = date(y, m, d or 1).toordinal()
    return first, first if d else date(y + m // 12, m % 12 + 1, 1).toordinal() - 1


def near(key, first, last):
    """Whether a date certainly falls in these days: for "March 1944", all of March must."""
    a, b = span(key)
    return first <= a and b <= last


def parse(text):
    """(first day, last day, label) of a date you type: "6 June 1944", "6/6/44", "1944-06-06", "June 1944" or "1944". Else None."""
    text = " ".join(text.split())
    if re.fullmatch(r"(?:18|19|20)\d\d", text):
        return date(int(text), 1, 1).toordinal(), date(int(text), 12, 31).toordinal(), text
    iso = re.fullmatch(r"((?:18|19|20)\d\d)-(\d\d?)(?:-(\d\d?))?", text)
    key = _make(iso[1], int(iso[2]), int(iso[3] or 0)) if iso else next(
        (k for k, a, b in find_dates(text) if b - a >= 0.8 * len(text) and not re.search(r"\d", text[:a] + text[b:])), None)
    return (*span(key), label(key)) if key else None


# the ways to choose dates in the Dates tab
FILTERS = (("all", "All dates"), ("year", "In the year"), ("on", "On"), ("before", "Before"), ("until", "On or before"), ("after", "After"),
           ("from", "On or after"), ("between", "Between"), ("around", "Around"))
EVER = (1, date.max.toordinal())


def window(how, one=None, two=None, give=0):
    """(first, last) day wanted, for a way in FILTERS and the dates typed, each (first, last, ...) or None if left blank.
    A month or year typed is all of it: before June 1944 is up to 31 May, and between includes both ends."""
    if how == "between":
        if one and two and one[0] > two[0]:
            one, two = two, one
        return one[0] if one else EVER[0], two[1] if two else EVER[1]
    if how == "all" or not one:
        return EVER
    return {"before": (EVER[0], one[0] - 1), "until": (EVER[0], one[1]), "after": (one[1] + 1, EVER[1]), "from": (one[0], EVER[1]),
            "around": (one[0] - give, one[1] + give)}.get(how, (one[0], one[1]))


def might(key, first, last):
    """Whether a date could fall in these days, though it need not: "June 1944" might be before 6 June 1944."""
    a, b = span(key)
    return a <= last and b >= first and not near(key, first, last)


def _span_label(first, last):
    a, b = date.fromordinal(first), date.fromordinal(last)
    if a.day == 1 and date.fromordinal(last + 1).day == 1:                      # whole months
        if (a.year, a.month) == (b.year, b.month):
            return f"{NAMES[a.month - 1]} {a.year}"
        return f"{NAMES[a.month - 1][:3]}{f' {a.year}' if a.year != b.year else ''} \u2013 {NAMES[b.month - 1][:3]} {b.year}"
    if a == b:
        return label((a.year, a.month, a.day))
    if (a.year, a.month) == (b.year, b.month):
        return f"{a.day}\u2013{b.day} {NAMES[a.month - 1]} {a.year}"
    return (f"{a.day} {NAMES[a.month - 1][:3]}{f' {a.year}' if a.year != b.year else ''} \u2013 "
            f"{b.day} {NAMES[b.month - 1][:3]} {b.year}")


def groups(keys, size):
    """{date: (group id, label)}. The nearest dates are put together first, and no group is longer than the size, so any
    two dates in one are within it of each other. A date without a day stays by itself below "month"."""
    limit, keys = WITHIN[size], sorted(set(keys))
    runs = {}                                    # number -> [first, last, dates], in order of time
    for i, (ends, key) in enumerate(sorted((span(k), k) for k in keys)):
        runs[i] = [*ends, [key]]
    order = [i for i in runs if limit and (runs[i][2][0][2] or limit >= WITHIN["month"])]
    after, before = dict(zip(order, order[1:])), dict(zip(order[1:], order))

    def together(i, j):
        return max(runs[i][1], runs[j][1]) - runs[i][0]
    heap = [(together(i, j), i, j) for i, j in after.items()]
    heapq.heapify(heap)
    while heap:
        length, i, j = heapq.heappop(heap)
        if length > limit:
            break
        if i not in runs or after.get(i) != j or together(i, j) != length:
            continue                             # one of them has been joined to another since
        _first, last, more = runs.pop(j)
        runs[i] = [runs[i][0], max(runs[i][1], last), runs[i][2] + more]
        k = after.pop(j, None)
        after.pop(i)
        if k is not None:
            after[i], before[k] = k, i
            heapq.heappush(heap, (together(i, k), i, k))
        if i in before:
            heapq.heappush(heap, (together(before[i], i), before[i], i))
    out = {}
    for first, last, ks in runs.values():
        name = label(ks[0]) if len(ks) == 1 else _span_label(first, last)
        for k in ks:
            out[k] = (f"{first}-{last}", name)
    return out


def label(key):
    y, m, d = key
    return f"{d} {NAMES[m - 1]} {y}" if d else f"{NAMES[m - 1]} {y}"


def index(pages):
    """pages: iterable of (prefix, n, lines). Returns [(date, prefix, n, line, a, b, year assumed)] in date order,
    each date once per page."""
    out = []
    for prefix, n, lines in pages:
        found = [(key, i, a, b) for i, line in enumerate(lines) for key, a, b in find_dates(line["text"])]
        years = {key[0] for key, *_ in found}
        seen = {}
        for key, i, a, b in found:
            seen.setdefault(key, (key, prefix, n, i, a, b, False))
        if len(years) == 1:
            year = years.pop()
            for i, line in enumerate(lines):
                taken = [(a, b) for _k, j, a, b in found if j == i]
                for (month, day), a, b in find_without_year(line["text"], taken):
                    key = _make(str(year), month, day)
                    if key:
                        seen.setdefault(key, (key, prefix, n, i, a, b, True))
        out += seen.values()
    return sorted(out)
