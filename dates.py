"""Find the dates written on pages, for a chronological index (e.g. of a war diary).

British order (day first), and also "June 6th, 1944". A day and month without a year ("12 Mar", as in diary entries)
is listed only if the page gives exactly one year elsewhere, and is marked as assumed. Two-digit years are taken as
1914-19 or 1937-49; other figures there are usually not years at all. French, German and Italian months are known, and so
are the date-time groups of signals ("121900A DEC 44") and common misreadings of a month between a day and a year ("3 hug 45").
"""
import re
from datetime import date, timedelta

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
_RANGE = re.compile(rf"(?<![\w/]){_DAY}\s?(?:-|\u2013|to)\s?(?P<day2>[0-3]?\d)(?:\s?(?:st|nd|rd|th))?[\s.]*{_M}"
                    rf"[\s,.\-]*{_YEAR}", re.I)
_WORDS = re.compile(rf"(?<![\w/]){_DAY}[\s.\-]*{_LOOSE}[\s,.\-]*{_YEAR}", re.I)
_SIGNAL = re.compile(rf"(?<![\w/])(?P<day>[0-3]\d)[0-2]\d[0-5]\d\s?[A-Z]?\s?{_LOOSE}\s?{_YEAR}", re.I)      # day, hour, minute, zone
_MONTH_FIRST = re.compile(rf"(?<![a-z]){_M}\s*{_DAY}(?!\d)[\s,.]*(?P<year>(?:18|19|20)\d\d|'\d\d)(?!\d)", re.I)
_MONTH_YEAR = re.compile(rf"(?<![a-z]){_M}[\s,.\-]*{_YEAR}", re.I)
_NUMBERS = re.compile(r"(?<![\w/.\-])(?P<day>[0-3]?\d)(?P<sep>[/.\-])(?P<mon>[01]?\d)(?P=sep)"
                      r"(?P<year>(?:18|19|20)\d\d|\d\d)(?![\w/]|[.\-]\d)")
_BARE = re.compile(rf"(?<![\w/.]){_DAY}[\s.\-]*{_M}(?!\s*'?\d)", re.I)
_DASH_BETWEEN_DATES = re.compile(r"(?<=\d[/.]\d\d)\s?[-\u2013]\s?(?=\d{1,2}[/.]\d)")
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
    text = _DASH_BETWEEN_DATES.sub(lambda m: " " * len(m.group()), text)     # "1.4.44-30.4.44" is two dates
    out, taken = [], []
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
    for m in _BARE.finditer(text):
        if m["mon"][0].isupper() and int(m["day"]) and not _UNIT.match(text[m.end():]) \
                and not any(m.start() < b and m.end() > a for a, b in taken):
            out.append(((_month(m["mon"]), int(m["day"])), m.start(), m.end()))
    return out


PERIODS = ("day", "week", "month", "quarter", "year")


def period(key, size):
    """(sortable key, label) of the day, week, month, quarter or year a date falls in. "March 1944" cannot be placed in
    a day or week, so it stays March 1944 there."""
    y, m, d = key
    if size == "year":
        return (y, 0, 0), str(y)
    if size == "quarter":
        q = (m - 1) // 3
        return (y, 3 * q + 1, 0), f"{NAMES[3 * q][:3]}\u2013{NAMES[3 * q + 2][:3]} {y}"
    if size == "month" or not d:
        return (y, m, 0), f"{NAMES[m - 1]} {y}"
    if size == "week":
        monday = date(y, m, d) - timedelta(days=date(y, m, d).weekday())
        return (monday.year, monday.month, monday.day), f"Week of {label((monday.year, monday.month, monday.day))}"
    return key, label(key)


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
