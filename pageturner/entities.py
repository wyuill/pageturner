"""People, places, organisations and dates mentioned on the pages, with different spellings of one name put together.

Two steps. page_mentions() finds the names on one page from several kinds of evidence: a rank or title before a name, a
numbered unit ("8 Army", "V Corps"), known abbreviations, the gazetteer (places.py) and the language model (ner.py). It
is slow, so its results are kept on disk (NameStore). build() then groups the mentions of every page into names: this
is quick, and is done again whenever pages, the word list or your corrections change.

Pages are typed, faded and often misread, so all of this is a guide to where to look, never proof.
"""
import bisect
import hashlib
import json
import re
import threading
from collections import Counter, defaultdict
from pathlib import Path

from rapidfuzz import fuzz, process
from rapidfuzz.distance import Levenshtein

from pageturner import backup
from pageturner import dates
from pageturner import places
from pageturner.pages import replace_file
from pageturner.places import fold

VERSION = 1                  # raise it when page_mentions() finds different things: every page is then looked at again
KINDS = ("person", "place", "org", "date", "tag")           # tags are yours: see build()
KIND_NAMES = {"person": "People", "place": "Places", "org": "Organisations", "date": "Dates", "tag": "Tags"}
MIN_CONF = 0.6               # lines the reader was less sure of than this are not searched for names

# ---------------------------------------------------------------- words that are not names
_NOT_NAMES = """appendix appx army authority available battalion branch brigade british captain cipher civilian colonel
column command commander commanding committee communications company confidential coord coordination copy corps daily date
delete department despatched detachment detailed diary distribution district division draft duties duty echelon enemy
equipment establishment events field file following form formation formations forces general german headquarters heading
hour hours immediate information instructions intelligence interrogation italian languages leave liaison lieutenant
location major manuscript marshal message military ministry mission month movement nominal note number office officer
officers operation operations order orders organisation originator other page party personnel place policy port position
priority prisoner prisoners quarters rank rear reference references reinforcements report reports restricted return
routine secret section sections security sergeant serial service services sheet signal signals signed squadron staff
strength subject summary supply telegram telephone title training transit transport translation troops unit units vehicles
volume war warning weekly year zone january february march april may june july august september october november december
monday tuesday wednesday thursday friday saturday sunday morning evening night north south east west northern southern
eastern western the and for from with this that will have has been were are was not all any his her their they dear sir
yours copies reinforcement allied camp hospital school depot base area advance main field regt private corporal
hosp comd maint locn rfts dist pers veh vehs wksp amm coys bdes divs tpt sqns para part list head omitted street
similarly govt equipt ref tel secret army corps nominal roll""".split()
_NOT_NAMES_SET = frozenset(_NOT_NAMES)
_LONG = [w for w in _NOT_NAMES if len(w) >= 5]
_plain = {}
_ALIKE = str.maketrans("ceolij1h", "oooiiiin")            # letters worn type and the reader confuse most


def alike(word):
    """Spellings the reader mixes up come out the same: "Vlasov" and "Viasov", "section" and "sootion"."""
    return word.translate(_ALIKE)


_LONG_ALIKE = [alike(w) for w in _LONG]


def ordinary(word):
    """True for a common word of forms and orders, also when misread ("Seotion", "Distriot")."""
    w = fold(word)
    if w not in _plain:
        _plain[w] = w in _NOT_NAMES_SET or (len(w) >= 6 and (
            process.extractOne(w, _LONG, scorer=fuzz.ratio, score_cutoff=84) is not None
            or process.extractOne(alike(w), _LONG_ALIKE, scorer=fuzz.ratio, score_cutoff=87) is not None))
    return _plain[w]


# ---------------------------------------------------------------- patterns
_RANK = (r"(?i:field[ -]?marshal|marshal|(?:lt|lieut|lieutenant|maj|major|brig)[ .-]*gen(?:eral)?|general|gen|brigadier|brig|"
         r"(?:lt|lieut|lieutenant)[ .,-]*col(?:onel)?|colonel|col|major|maj|captain|capt|2/?lt|lieutenant|lieut|lt|sergeant|sgt|sjt|"
         r"csm|rsm|cpl|pte|gnr|spr|dvr|tpr|rfn|fus|s/ldr|f/lt|w/cdr|g/capt|commander|cmdr|cdr|mr|mrs|miss|dr|prof|bishop|father|"
         r"rev|padre|sir|lord|prince|count|graf|oberst|hauptmann|leutnant|herr|frau|capitaine|commandant|monsieur)")
_PARTICLE = r"(?:(?i:de|di|del|della|von|van|du|le|la|da)\s)"
_SURNAME = rf"{_PARTICLE}{{0,2}}(?:Mc|Mac|O['’])?[A-Z][A-Za-zÀ-ž'’]{{2,}}(?:\s?-\s?[A-Z][A-Za-zÀ-ž]{{2,}})?"
RANKED = re.compile(rf"(?<![A-Za-z]){_RANK}\b[\s.,:]{{0,3}}(?P<name>(?:[A-Z][.\s,]{{1,2}}){{0,4}}{_SURNAME})")
_RANK_FIRST = re.compile(rf"^{_RANK}\b[\s.,:]*")

# streets and buildings: places only the text itself knows, for the "as written" level
STREET = re.compile(r"(?<![A-Za-z])(?:(?i:via|viale|corso|piazza|piazzale|largo|palazzo|villa|albergo|hotel|rue|place de|avenue|ulica|castello)\s"
                    r"(?:(?i:di|del|della|dei|de|la|le|du|des|san|santa|s\.)\s?){0,2}[A-Z][A-Za-zÀ-ž'’]{2,}(?:\s[A-Z][A-Za-zÀ-ž'’]{2,}){0,2}"
                    r"|[A-Z][A-Za-zÀ-ž]{2,}\s(?:Hotel|HOTEL|Street|STREET|Road|ROAD|Barracks|BARRACKS)|[A-Z][a-zß]{3,}(?:strasse|straße|platz|gasse))(?:,?\s\d{1,3}(?!\d))?")

_ORDINALS = {w: i for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth "
                                        "thirteenth fourteenth fifteenth".split(), 1)}
_ORDINALS.update({w: i for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)})
_ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10, "XI": 11, "XII": 12,
          "XIII": 13, "XIV": 14, "XV": 15, "XXX": 30}
_FORMATIONS = {"army group": "Army Group", "army": "Army", "corps": "Corps", "division": "Division", "div": "Division",
               "brigade": "Brigade", "bde": "Brigade", "battalion": "Battalion", "bn": "Battalion", "regiment": "Regiment",
               "regt": "Regiment", "company": "Company", "coy": "Company", "squadron": "Squadron", "sqn": "Squadron",
               "battery": "Battery", "bty": "Battery", "district": "District", "distriot": "District", "mission": "Mission",
               "echelon": "Echelon", "eohelon": "Echelon", "armee": "Army", "korps": "Corps"}
_ARMS = {"inf": "Infantry", "infantry": "Infantry", "armd": "Armoured", "armoured": "Armoured", "ind": "Indian", "indian": "Indian",
         "para": "Parachute", "airborne": "Airborne", "ab": "Airborne", "mtn": "Mountain", "mountain": "Mountain",
         "military": "Military", "field": "Field", "fd": "Field", "tank": "Tank", "tk": "Tank", "cdo": "Commando", "gds": "Guards",
         "guards": "Guards", "us": "US", "british": "British", "br": "British", "german": "German", "ss": "SS", "nz": "New Zealand",
         "polish": "Polish", "canadian": "Canadian", "cdn": "Canadian", "partisan": "Partisan", "panzer": "Panzer", "pz": "Panzer"}
UNIT = re.compile(r"(?<![\w/.])(?P<num>\d{1,3}(?:st|nd|rd|th)?|" + "|".join(_ORDINALS) + r"|[IVX]{1,5})[\s.]{0,2}(?P<arm>(?:(?:"
                  + "|".join(sorted(_ARMS, key=len, reverse=True)) + r")\b[\s.]{0,2}){0,2})(?P<what>"
                  + "|".join(sorted(_FORMATIONS, key=len, reverse=True)) + r")\b", re.I)

# abbreviations that are organisations; anything else in capitals and dots (W.E., A.F., O.R.) is left alone
KNOWN = {k: v for k, v in (line.split("=") for line in """AFHQ=Allied Force HQ (AFHQ)
AAI=Allied Armies in Italy (AAI)
GHQ=GHQ
SHAEF=SHAEF
CMF=Central Mediterranean Force (CMF)
MEF=Middle East Forces (MEF)
BAF=Balkan Air Force
RAF=Royal Air Force
USAAF=US Army Air Forces
RASC=Royal Army Service Corps
RAOC=Royal Army Ordnance Corps
RAMC=Royal Army Medical Corps
REME=REME
RAPC=Royal Army Pay Corps
SOE=Special Operations Executive (SOE)
OSS=Office of Strategic Services (OSS)
PWB=Psychological Warfare Branch (PWB)
SIME=Security Intelligence Middle East (SIME)
UNRRA=UNRRA
AMG=Allied Military Government
AMGOT=Allied Military Government
NAAFI=NAAFI
EFI=Expeditionary Force Institutes (EFI)
MACMIS=Maclean Mission (MACMIS)
GESTAPO=Gestapo
SIPO=Sicherheitspolizei (SIPO)
NKVD=NKVD
OZNA=OZNA
WEHRMACHT=Wehrmacht
LUFTWAFFE=Luftwaffe
ABWEHR=Abwehr""".splitlines())}
_KNOWN_RE = re.compile(r"(?<![A-Za-z.])(?:" + "|".join(r"\.?\s?".join(k) if len(k) <= 5 else k for k in KNOWN) + r")(?![A-Za-z])", re.I)
_CAPITALISED = re.compile(r"[A-ZÀ-Ž][A-Za-zÀ-ž'’]{2,}|(?<![A-Za-z.])U\.\s?[KS]\.(?:\s?A\.)?")


def _pretty(name):
    """DEAKIN -> Deakin; names already in mixed case are left alone."""
    return re.sub(r"[^\W\d_]{3,}", lambda m: m.group().capitalize() if m.group().isupper() else m.group(), name)


def _clean_number(num):
    if num[0].isdigit():
        return int(re.match(r"\d+", num).group())
    return _ORDINALS.get(num.lower()) or (_ROMAN.get(num.upper()) if num.isupper() else None)


def _overlaps(taken, a, b):
    return any(a < y and b > x for x, y in taken)


def _unit(m):
    """"13 Corps" for a match of UNIT ("XIII Corps"), or None if its number makes no sense."""
    n = _clean_number(m["num"])
    arms = [_ARMS[w.lower()] for w in re.findall(r"[A-Za-z]+", m["arm"])]
    return " ".join([str(n)] + arms + [_FORMATIONS[" ".join(m["what"].lower().split())]]) if n else None


def tidy_org(text):
    """The usual name of a unit or organisation however it is written ("xiii corps", "A.F.H.Q."), or None."""
    m, k = UNIT.fullmatch(text.upper()), _KNOWN_RE.fullmatch(text.strip(". "))
    return _unit(m) if m else KNOWN[re.sub(r"[^A-Za-z]", "", k.group()).upper()] if k else None


def _line_mentions(text, spans, gaz):
    """The names on one line, best evidence first: [kind, a, b, how, value]. spans: the language model's, for this line."""
    out, taken = [], []

    def add(kind, a, b, how, value=None):
        while b > a and not text[b - 1].isalnum() and text[b - 1] not in ".)":
            b -= 1
        if b > a and not _overlaps(taken, a, b):
            taken.append((a, b))
            out.append([kind, a, b, how, value])

    for m in UNIT.finditer(text):
        unit = _unit(m) if m["what"][0].isupper() else None
        if unit:
            add("org", *m.span(), "unit", unit)
    for m in _KNOWN_RE.finditer(text):
        word = re.sub(r"[^A-Za-z]", "", m.group())
        if word.isupper() or len(word) > 5:
            add("org", *m.span(), "known", KNOWN[word.upper()])
    for m in RANKED.finditer(text):
        words = re.findall(r"[A-Za-zÀ-ž]{3,}", m["name"])
        if words and not any(ordinary(w) for w in words) and not _RANK_FIRST.fullmatch(words[-1]):
            add("person", *m.span("name"), "rank")
    for m in STREET.finditer(text):
        a, b = m.span()
        words = m.group().split()
        if gaz is not None and len(words) > 2 and any(p["pop"] >= 10000 for p in gaz.find(words[-1])):
            b -= len(words[-1]) + 1                          # "Corso Cavour Bari": the town is a place of its own
        if not ordinary(words[0]):
            add("place", a, b, "street")
    if gaz is not None:
        words = list(_CAPITALISED.finditer(text))
        i = 0
        while i < len(words):
            for k in (3, 2, 1):                          # the longest name first: "Novi Sad" before "Novi"
                if i + k > len(words):
                    continue
                a, b = words[i].start(), words[i + k - 1].end()
                if k > 1 and not all(re.fullmatch(r"[\s.\-]{1,2}", text[words[j].end():words[j + 1].start()]) for j in range(i, i + k - 1)):
                    continue
                name = text[a:b]
                if len(fold(name).replace(" ", "")) < 3 and "." not in name or (k == 1 and ordinary(name)):
                    continue
                place = gaz.best(name)
                if not place:
                    continue
                said = {s[0] for s in spans if s[1] < b and s[2] > a}
                led = re.search(r"\b(?i:in|at|to|from|near|via|of|around|outside|towards|reached|left)\s+$", text[:a])
                how = "model" if "place" in said else "led" if led and "person" not in said else "list"
                size = 10 ** 5 if len(name) < 5 else 50000 if said else 10000
                if how != "list" or (place["main"] and len(name) >= 4 and place["pop"] >= size):
                    add("place", a, b, how)
                    i += k - 1
                    break
            i += 1
    for kind, a, b, score in spans:
        if fuzz.ratio(text[a:b].lower(), "war diary") >= 75:
            continue
        words = re.findall(r"[^\W\d_]{2,}", text[a:b])
        good = [w for w in words if len(w) >= 4 and not ordinary(w)]
        if score < 0.75 or not good:
            continue
        if kind == "org" and (len(words) < 2 or score < 0.8):
            continue                                     # single words called an organisation are mostly misreadings
        if kind != "org" and (len(good) < len([w for w in words if len(w) >= 4]) or len(words) > 4):
            continue
        add(kind, a, b, "model")
    return sorted(out, key=lambda m: m[1])


def page_lines(pg):
    """[(where, index, text)] of the lines worth searching: the fast reader's and the deep read's."""
    out = [("ocr", i, l["text"]) for i, l in enumerate(pg["ocr"]["lines"]) if l.get("conf", 1) >= MIN_CONF]
    return out + [("deep", i, l["text"]) for i, l in enumerate((pg.get("deep") or {}).get("lines", []))]


def text_key(pg, tools=""):
    """Changes when the text of a page, or what is used to search it, changes."""
    text = "\n".join(t for _w, _i, t in page_lines(pg))
    return hashlib.sha1(f"{VERSION}|{tools}|{text}".encode("utf-8", "replace")).hexdigest()[:16]


def page_mentions(pg, finder=None, gaz=None):
    """[[kind, where, line, a, b, how, value]]: the names and dates on a page. value: a unit's tidy name, or
    [year, month, day] of a date (day 0 = month only)."""
    lines = page_lines(pg)
    spans = finder.find([t for *_x, t in lines]) if finder else [[] for _ in lines]
    out = []
    for (where, i, text), sp in zip(lines, spans):
        out += [[kind, where, i, a, b, how, value] for kind, a, b, how, value in _line_mentions(text, sp, gaz)]
    for key, _p, _n, li, a, b, assumed in dates.index([("", 0, [{"text": t} for *_x, t in lines])]):
        where, i, _t = lines[li]
        out.append(["date", where, i, a, b, "assumed" if assumed else "date", list(key)])
    return out


# ---------------------------------------------------------------- grouping spellings
def split_person(text):
    """(surname, first-name initials, tidy name) of "Lt.Col. H.G. EDWARDS", "Britton A.L.", "Major John Smith"."""
    text = _RANK_FIRST.sub("", re.sub(r"['’]s\b", "", text)).strip(" .,-")
    words = re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)*(?:\s?-\s?[^\W\d_]{3,})?", text)
    full = [i for i, w in enumerate(words) if len(w) >= 3]
    if not full:
        return None
    last = full[-1]
    first = last
    while first > 0 and re.fullmatch(r"(?i)de|di|del|della|von|van|du|le|la|da", words[first - 1]):
        first -= 1
    surname = " ".join(words[first:last + 1])
    given = words[:first] or words[last + 1:]
    initials = "".join(w[0].upper() for w in given)
    shown = " ".join([(_pretty(w) if len(w) > 2 else ".".join(w) + ".") for w in given] + [_pretty(surname)])
    return surname, initials, shown


def _allowed(n):
    return 0 if n < 5 else 1 if n < 9 else 2


def merge_spellings(counts):
    """{spelling: the commoner spelling it is probably a misreading of} for folded names. Only a clearly rarer spelling
    joins another, so two common names that look alike (Martin, Marvin) stay apart."""
    names = sorted(counts, key=lambda k: (-counts[k], k))
    to, by_len, by_alike = {}, defaultdict(list), {}
    for name in names:
        n, allowed = len(name), _allowed(len(name))
        best = None
        if n >= 4 and not any(c.isdigit() for c in name):
            best = by_alike.get(alike(name))
        if best is None and allowed and not any(c.isdigit() for c in name):
            pool = [p for d in range(-allowed, allowed + 1) for p in by_len[n + d] if counts[p] >= 2 * counts[name]]
            for p, dist, _i in process.extract(name, pool, scorer=Levenshtein.distance, score_cutoff=min(allowed, 2), limit=4):
                if p[0] == name[0] or dist == 1:
                    best = p
                    break
        to[name] = best or name
        if best is None:
            by_len[n].append(name)
            by_alike.setdefault(alike(name), name)
    return to


class SameWords:
    """Words you have said mean the same wherever they are in a name: with Laibach as Ljubljana, "Laibach Garrison" is
    "Ljubljana Garrison"."""

    def __init__(self, fixes=None):
        """fixes: your corrections, of which only {"word|laibach": "word|Ljubljana"} matter here."""
        to = {k.split("|", 1)[1]: v.split("|", 1)[1] for k, v in (fixes or {}).items() if k.startswith("word|") and v}
        self.to = {}
        for word, shown in to.items():
            seen = {word}
            while fold(shown) in to and fold(shown) not in seen:
                seen.add(fold(shown))
                shown = to[fold(shown)]
            if word and fold(shown) and fold(shown) != word:
                self.to[word] = shown
        words = sorted(self.to, key=len, reverse=True)
        self._folded = re.compile(rf"\b(?:{'|'.join(words)})\b") if words else None
        self._written = re.compile(rf"\b(?:{'|'.join(w.replace(' ', r'[^a-z0-9]+') for w in words)})\b", re.I) if words else None

    def key(self, folded):
        return self._folded.sub(lambda m: fold(self.to[m.group()]), folded) if self._folded else folded

    def show(self, text):
        return self._written.sub(lambda m: self.to.get(fold(m.group()), m.group()), text) if self._written else text


def word_apart(a, b):
    """("Jugoslav", "Yugoslav") for "Jugoslav Navy" and "Yugoslav Navy": the one word that is different, or None."""
    x, y = a.split(), b.split()
    apart = [(p.strip(".,;:()\"'"), q.strip(".,;:()\"'")) for p, q in zip(x, y) if fold(p) != fold(q)]
    if len(x) != len(y) or len(apart) != 1 or any(len(fold(w)) < 4 or re.search(r"\d", w) for w in apart[0]):
        return None
    return apart[0]


class Name:
    """One person, place, organisation or date, with every mention of it."""
    __slots__ = ("id", "kind", "label", "mentions", "forms", "place", "date")

    def __init__(self, id_, kind, label, place=None, date=None):
        self.id, self.kind, self.label, self.place, self.date = id_, kind, label, place, date
        self.mentions, self.forms = [], Counter()

    def doubtful(self):
        """Seen only by the deep read, which makes up names and dates where it cannot read a page."""
        return all(m[2] == "deep" for m in self.mentions)

    def pages(self):
        return Counter((m[0], m[1]) for m in self.mentions)


def form_key(kind, text):
    """How a spelling is remembered in your corrections."""
    if kind == "person":
        who = split_person(text)
        if who:
            return f"person|{fold(who[0])}|{who[1]}"
    return f"{kind}|{fold(text)}"


def form_keys(name, fixes):
    """Every spelling of a name, as remembered in your corrections, with those you had already given to it from another kind."""
    given = [k for k, v in fixes.items() if v and not k.startswith("word|") and v.split("|", 1)[0] == name.kind
             and fold(v.split("|", 1)[1]) == fold(name.label)]
    return list(dict.fromkeys([form_key(name.kind, f) for f in name.forms] + given))


def join_changes(names, kind, label, fixes, into=None, word=None):
    """The corrections that make these names one, called label. into: the name it already is, if any, which needs no change.
    word: (written, shown) to treat one word as another in every name as well."""
    out = {k: f"{kind}|{label}" for n in names if into is None or n.id != into.id for k in form_keys(n, fixes)}
    if word:
        out.update(same_word_changes(*word, fixes))
    return out


def same_word_changes(written, shown, fixes):
    a, b = f"word|{fold(written)}", f"word|{fold(shown)}"
    return {a: f"word|{shown}", **({b: None} if b in fixes else {})}


def common_words(pages):
    """Words these pages use in small letters at least about as often as with a capital: "field", "reading", "march"."""
    small, big = Counter(), Counter()
    for pg in pages.values():
        for _w, _i, text in page_lines(pg):
            for w in re.findall(r"[A-Za-z]{3,}", text):
                (small if w.islower() else big)[w.lower()] += 1
    return {w for w, n in small.items() if n >= 3 and n >= 0.4 * big[w]}


def build(pages, found, fixes=None, gaz=None, word_hits=None, tags=None):
    """Group the mentions into names.

    pages: {(piece, n): page} (see results.py); found: {(piece, n): page_mentions()}; fixes: your corrections, {form_key:
    "kind|label"}, {form_key: ""} for "not a name", or {"word|x": "word|y"} (see SameWords); word_hits: {(piece, n): [(kind, term, where, line, a, b)]} from the word
    list; tags: {(piece, n): [your tags]}, each a name of its own until you combine it with another.
    Returns [Name], the most mentioned first. A mention is (piece, n, where, line, a, b, text); where is "ocr", "deep" or "tag"."""
    fixes = fixes or {}
    same = SameWords(fixes)
    common = common_words(pages)
    raw = []                                             # (kind, text, value, how it was found, mention)
    for key in sorted(pages):
        got = {w: (pages[key].get(w) or {}).get("lines", []) for w in ("ocr", "deep")}
        listed = [(k, term, (where, li, a, b)) for k, term, where, li, a, b in (word_hits or {}).get(key, [])]
        used = defaultdict(list)
        for kind, term, (where, li, a, b) in listed:
            used[(where, li)].append((a, b))
            raw.append((kind, term, None, "list of words", (*key, where, li, a, b, got[where][li]["text"][a:b])))
        for kind, where, li, a, b, how, value in found.get(key, []):
            if li >= len(got[where]) or _overlaps(used[(where, li)], a, b):
                continue
            text = got[where][li]["text"][a:b]
            if kind == "place" and how != "model" and fold(text) in common:
                continue
            if kind == "person" and how == "model" and any(w.lower() in common for w in re.findall(r"[A-Za-z]{3,}", text)):
                continue
            raw.append((kind, text, value, how, (*key, where, li, a, b, text)))

    for key, words in (tags or {}).items():
        raw += [("tag", t, None, "tag", (*key, "tag", 0, 0, len(t), t)) for t in words]

    surnames = Counter(fold(split_person(t)[0]) for k, t, _v, how, _m in raw if k == "person" and split_person(t)
                       and (how != "model" or split_person(t)[1]))
    names = {}

    def put(kind, key, label, mention, form, **more):
        id_ = f"{kind}:{key}"
        n = names.get(id_) or names.setdefault(id_, Name(id_, kind, label, **more))
        n.mentions.append(mention)
        n.forms[form] += 1

    people, others, spots = [], [], []
    for kind, text, value, how, mention in raw:
        fix = fixes.get(form_key(kind, text)) if kind != "date" else None
        if fix == "":
            continue
        shown, fixed = text, bool(fix)
        if fix:
            was = form_key(kind, text)
            kind, shown = fix.split("|", 1)
            value = None
            if form_key(kind, shown) == was:
                fixed = "own"                                # you said this spelling is a name of its own
        if kind == "date":
            put("date", "-".join(map(str, value)), dates.label(tuple(value)), mention, text, date=tuple(value))
        elif kind == "person":
            who = split_person(shown)
            if who:
                people.append((who, mention, text, fixed, fixed or how != "model" or bool(who[1])))
        elif kind == "place":
            spots.append((shown, mention, text, fixed, how))
        elif kind == "tag":                                  # never taken for a misreading of another
            k = fold(shown) or shown.lower()
            put("tag", *((k, shown) if fixed == "own" else (same.key(k), same.show(shown))), mention, text)
        else:
            others.append((value or _pretty(shown), mention, text, fixed or bool(value)))

    _group_people(people, put, same)
    _group_places(spots, gaz, put, common, surnames, same)
    _group_orgs(others, put, same)
    return sorted(names.values(), key=lambda n: (-len(n.mentions), n.label.lower()))


def _group_people(people, put, same):
    to = merge_spellings(Counter(fold(who[0]) for who, *_ in people if fold(who[0])))
    for (who, _m, _t, fixed, _s) in people:
        if fixed:
            to[fold(who[0])] = fold(who[0])              # a spelling you chose is never folded into another
    families = defaultdict(list)
    for p in people:
        k = to.get(fold(p[0][0]))
        k = k if p[3] == "own" or not k else same.key(k)
        if k:
            families[k].append(p)
    for surname, group in families.items():
        # a lone word the model takes for a surname counts only if it has a rank or a first name somewhere
        if not any(p[4] for p in group):
            continue
        # "J. Smith" and "John Smith" may be one man, "W. Smith" is another; a bare "Smith" is his if there is only one
        firsts = Counter(who[1][0] for who, *_ in group if who[1])
        only = next(iter(firsts)) if len(firsts) == 1 else ""
        labels = defaultdict(Counter)
        for who, *_ in group:
            if surname in (fold(who[0]), same.key(fold(who[0]))):
                labels[who[1][:1] or only][who[2] if fold(who[0]) == surname else same.show(who[2])] += 1 + 0.5 * min(len(who[1]), 2)
        for who, mention, text, *_ in group:
            f = who[1][:1] or only
            best = labels[f].most_common(1)
            put("person", f"{surname}|{f}", best[0][0] if best else who[2], mention, text)


def _group_places(spots, gaz, put, common, surnames, same):
    counts = Counter(fold(s) for s, *_ in spots)
    known = {k: gaz.find(k) for k in counts} if gaz else {}
    # which countries these documents are about, from the names that can only be one place
    near, sure = Counter(), Counter(fold(s) for s, m, _t, _f, how in spots if how != "list" and m[2] == "ocr")
    for k, options in known.items():
        if options and len(k) >= 5 and options[0]["main"] and len({p["country"] for p in options}) == 1:
            near[options[0]["country"]] += sure[k]
    total = sum(near.values()) or 1
    near = {c: n / total for c, n in near.items()}
    weighted = Counter({k: n * (4 if known.get(k) else 1) for k, n in counts.items() if k})
    to = merge_spellings(weighted)
    for shown, mention, text, fixed, how in spots:
        k = fold(shown)
        if not k:
            continue
        # a name in the gazetteer is taken at its word; a spelling that is not joins the likeliest one that is
        k = k if fixed or known.get(k) else to[k]
        k = k if fixed == "own" else same.key(k)
        place = gaz.best(k, near) if gaz and how != "street" else None
        if place and not fixed and how != "list of words":
            here, city = near.get(place["country"], 0), place["main"] and place["pop"] >= 200000 and place["level"] == "town"
            if place["level"] in ("town", "region") and here < (0.06 if how == "list" else 0.01) and not (city and how != "list"):
                continue                                     # a town in a country these documents are not about
            if place["pop"] < 200000 and (k in common and how != "model" or surnames[k] and here < 0.1):
                continue                                     # "Davis" and "Hurst" are people here, not towns
        if place:
            put("place", f"{place['level']}|{place['name']}|{place['country']}" if place["level"] != "town" else place["id"], place["name"], mention, text, place=place)
        else:
            put("place", k, _pretty(shown) if fixed == "own" else same.show(_pretty(shown)), mention, text)


def _group_orgs(others, put, same):
    def key(name):
        k = fold(name)
        return k[4:] if k.startswith("the ") else k
    counts = Counter(key(o[0]) for o in others)
    to = merge_spellings({k: n for k, n in counts.items() if k})
    labels = defaultdict(Counter)
    for shown, *_ in others:
        labels[key(shown)][re.sub(r"^(?i:the) ", "", shown)] += 1
    for shown, mention, text, fixed in others:
        k = key(shown)
        if k:
            k = k if fixed else to[k]
            label = labels[k].most_common(1)[0][0]
            put("org", *((k, label) if fixed == "own" else (same.key(k), same.show(label))), mention, text)


# ---------------------------------------------------------------- granularity
def regroup(names, place_level="town", date_size="day", doubtful=False):
    """The names with places and dates put together at the size asked for: Bari and Molfetta are both Apulia at "region".
    Places the gazetteer does not know can only be shown as written, or by town: they are left out above that. Streets and
    buildings are shown only as written. doubtful: also
    names that only the deep read has seen."""
    out = {}
    names = [n for n in names if doubtful or not n.doubtful()]
    when = dates.groups([n.date for n in names if n.kind == "date"], date_size)
    for n in names:
        if n.kind == "date":
            key, label = when[n.date]
            groups = [("date:" + key, label, n.mentions)]
        elif n.kind == "place" and place_level == "exact":
            by = defaultdict(list)
            for m in n.mentions:
                by[fold(m[6])].append(m)
            groups = [("place:as:" + k, _pretty(Counter(m[6] for m in ms).most_common(1)[0][0]), ms) for k, ms in by.items()]
        elif n.kind == "place" and n.place:
            key, label = places.at_level(n.place, place_level)
            groups = [("place:" + key, label, n.mentions)]
        elif n.kind == "place" and (place_level != "town" or STREET.search(n.label)):
            continue
        else:
            groups = [(n.id, n.label, n.mentions)]
        for id_, label, mentions in groups:
            g = out.get(id_) or out.setdefault(id_, Name(id_, n.kind, label, n.place, n.date))
            g.mentions += mentions
            g.forms.update(m[6] for m in mentions)
    return sorted(out.values(), key=lambda n: (-len(n.mentions), n.label.lower()))


def network(names, document_of, top=60, shared_only=True, together=False):
    """Nodes and links for the Network tab.

    document_of: a function (piece, page) -> (document id, label) or None to leave the page out. Returns (nodes, links): nodes
    {id: {"kind", "label", "count", "documents"}} and links {(id, id): count}. Normally names are linked to the documents they are
    in, and the count is the number of mentions there; with together=True names are linked to each other, and the count
    is the number of pages both are on. shared_only: only names in two or more documents. top: how many names, the most mentioned first.
    Your tags, and names you combined one with, are always there: neither shared_only nor top leaves them out."""
    yours, others = [], []
    for n in names:
        docs, tagged = Counter(), False
        for m in n.mentions:
            d = document_of(m[0], m[1])
            if d:
                docs[d] += 1
                tagged = tagged or m[2] == "tag"
        if tagged:
            yours.append((n, docs))
        elif docs and (len(docs) > 1 or not shared_only):
            others.append((n, docs))
    for group in (yours, others):
        group.sort(key=lambda c: (-sum(c[1].values()), c[0].label.lower()))
    chosen = yours + others[:max(0, top - len(yours))]
    nodes = {n.id: {"kind": n.kind, "label": n.label, "count": sum(d.values()), "documents": len(d)} for n, d in chosen}
    links = Counter()
    if together:
        on = defaultdict(set)
        for n, _d in chosen:
            for m in n.mentions:
                if document_of(m[0], m[1]):
                    on[(m[0], m[1])].add(n.id)
        for ids in on.values():
            ids = sorted(ids)
            for i, a in enumerate(ids):
                for b in ids[i + 1:]:
                    links[(a, b)] += 1
    else:
        for n, docs in chosen:
            for (doc, label), count in docs.items():
                node = nodes.setdefault("doc:" + doc, {"kind": "document", "label": label, "count": 0, "documents": 0})
                node["count"] += count
                links[(n.id, "doc:" + doc)] += count
    return nodes, dict(links)


# ---------------------------------------------------------------- on disk
class NameStore:
    """_names/<piece>.json: what page_mentions() found, so it is done once per page. _names/_corrections.json: yours."""

    def __init__(self, cfg):
        self.cfg, self.lock, self.pieces, self.fixes, self.base = cfg, threading.RLock(), {}, None, None

    def folder(self):
        base = Path(self.cfg["base_dir"]) / "_names"
        if base != self.base:                            # another save folder was chosen
            self.base, self.pieces, self.fixes = base, {}, None
        return base

    def _write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        replace_file(tmp, path)

    def piece(self, prefix):
        with self.lock:
            folder = self.folder()
            if prefix not in self.pieces:
                try:
                    d = json.loads((folder / f"{prefix}.json").read_text(encoding="utf-8"))
                    self.pieces[prefix] = d if isinstance(d, dict) else {}
                except (OSError, ValueError):
                    self.pieces[prefix] = {}
            return self.pieces[prefix]

    def get(self, prefix, n, key):
        """What was found on a page, or None if its text has changed since (or it was never searched)."""
        e = self.piece(prefix).get(str(n))
        return e["found"] if e and e["key"] == key else None

    def put(self, prefix, n, key, found):
        with self.lock:
            self.piece(prefix)[str(n)] = {"key": key, "found": found}

    def save(self, prefix):
        with self.lock:
            self._write(self.folder() / f"{prefix}.json", self.piece(prefix))

    def corrections(self):
        with self.lock:
            path = self.folder() / "_corrections.json"
            if self.fixes is None:
                try:
                    self.fixes = json.loads(path.read_text(encoding="utf-8"))
                except FileNotFoundError:
                    self.fixes = {}
                except (OSError, ValueError):            # never write over corrections that cannot be read
                    raise OSError(f"{path} cannot be read")
            return dict(self.fixes)

    def correct(self, changes):
        """changes: {form_key: "kind|label", "" (not a name) or None (forget the correction)}."""
        with self.lock:
            fixes = {**self.corrections(), **changes}
            fixes = {k: v for k, v in fixes.items() if v is not None}
            path = self.folder() / "_corrections.json"
            self._write(path, fixes)
            self.fixes = fixes
            backup.copy_soon(self.cfg, path)


def pages_of(name):
    """[((piece, n), mentions)] of a name, in order."""
    by = defaultdict(list)
    for m in name.mentions:
        bisect.insort(by[(m[0], m[1])], m)
    return sorted(by.items())


GIVE_OR_TAKE = {"day": "", "week": ", give or take a week", "month": ", give or take a month", "quarter": ", give or take 3 months",
                "year": ", give or take a year"}


def related(query, names, gaz=None, place_level="town", date_size="day", same=None):
    """What a search means beyond its letters: (what was looked for, [mention]) or ("", []).

    A date finds every date within a day, week, month... of it; "March 1945" always finds the days in it. A place finds everywhere in
    the same town, region...; "Apulia" always finds the towns in it. A person or organisation finds its other spellings."""
    q = " ".join(query.split())
    if not q:
        return "", []
    when = dates.parse(q)
    if when:
        first, last, label = when
        first, last = first - dates.WITHIN[date_size], last + dates.WITHIN[date_size]
        return label + GIVE_OR_TAKE[date_size], [m for n in names if n.kind == "date" and dates.near(n.date, first, last) for m in n.mentions]
    same = same or SameWords()
    k = same.key(fold(q))
    if len(k) < 2:
        return "", []
    org = fold(tidy_org(q) or q)
    hit = [n for n in names if n.kind != "date" and (same.key(fold(n.label)) in (k, org) or any(same.key(fold(f)) == k for f in n.forms))]
    place = next((n.place for n in hit if n.kind == "place" and n.place), None)
    if place is None and gaz is not None and not hit:
        place = gaz.best(q)
        if place and place["level"] == "town" and place["pop"] < 10000:
            place = None                                     # a village somewhere that happens to have this name
    if place is not None and place_level != "exact":
        want, label = places.at_level(place, place_level)
        found = [m for n in names if n.kind == "place" and n.place and places.at_level(n.place, max(
            place_level, place["level"], key=places.LEVELS.index))[0] == want for m in n.mentions]
        return label, found + [m for n in hit if n.kind != "place" for m in n.mentions]
    if place_level == "exact":
        hit = [n for n in hit if n.kind != "place"]
    return (hit[0].label if hit else ""), [m for n in hit for m in n.mentions]
