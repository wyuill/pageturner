"""Where places are, offline: town -> county -> region -> country -> wider region.

The gazetteer is a small SQLite file built by tools/get_language_models.py from GeoNames (geonames.org, CC BY 4.0). It
holds today's boundaries, so Split is in Croatia; "Yugoslavia" is known as a country of its own and meets Croatia at the
"wider region" level.
"""
import math
import re
import sqlite3
import threading
import unicodedata

LEVELS = ("exact", "town", "county", "region", "country", "macro")
LEVEL_NAMES = {"exact": "As written", "town": "Town or village", "county": "County or province", "region": "Region",
               "country": "Country", "macro": "Wider region"}

_MACRO = {
    "British Isles": "GB IE IM JE GG",
    "Western Europe": "FR BE NL LU MC",
    "Central Europe": "DE AT CH LI CZ SK HU PL SI CSK",
    "Northern Europe": "SE NO FI DK IS FO EE LV LT AX SJ",
    "Southern Europe": "IT ES PT MT SM VA AD GI",
    "South-East Europe": "HR BA RS ME MK AL XK GR BG RO CY YU",
    "Eastern Europe": "UA BY MD RU SU",
    "North Africa": "EG LY TN DZ MA EH SD",
    "Middle East": "TR SY LB IL PS JO IQ IR KW SA YE OM AE QA BH AM AZ GE",
    "Central and South Asia": "IN PK BD LK NP BT MV AF KZ UZ TM KG TJ",
    "East Asia": "CN JP KR KP TW HK MO MN",
    "South-East Asia": "MM TH LA KH VN MY SG ID PH BN TL",
    "Oceania": "AU NZ PG FJ SB VU NC PF WS TO KI TV NR FM MH PW GU CK NU TK WF AS MP NF",
    "North America": "US CA GL BM PM",
}
MACRO = {cc: name for name, codes in _MACRO.items() for cc in codes.split()}
_CONTINENT = {"AF": "Sub-Saharan Africa", "SA": "Central and South America", "NA": "Central and South America", "AS": "Asia",
              "EU": "Europe", "OC": "Oceania", "AN": "Antarctica"}

# names used in older documents: (name, country code, region or "")
OLD_NAMES = [(n, cc, r) for names, cc, r in (
    ("Yugoslavia|Jugoslavia|Jugoslawien|Yougoslavie|Jugoslavija", "YU", ""),
    ("Soviet Union|USSR|U.S.S.R.|Sowjetunion|URSS", "SU", ""),
    ("England|Scotland|Wales|Northern Ireland", "GB", "="), ("Great Britain|Britain|UK|U.K.|Grossbritannien", "GB", ""),
    ("USA|U.S.A.|United States of America|America", "US", ""), ("Eire", "IE", ""), ("Holland", "NL", ""),
    ("Persia", "IR", ""), ("Mesopotamia", "IQ", ""), ("Palestine", "PS", ""), ("Siam", "TH", ""), ("Burma", "MM", ""),
    ("Ceylon", "LK", ""), ("Roumania|Rumania", "RO", ""), ("Czechoslovakia|Tschechoslowakei", "CSK", ""),
    ("Deutschland|Allemagne", "DE", ""), ("Oesterreich|Österreich|Autriche", "AT", ""), ("Italien|Italie|Italia", "IT", ""),
    ("Frankreich", "FR", ""), ("Ungarn|Hongrie", "HU", ""), ("Griechenland", "GR", ""), ("Polen|Pologne", "PL", ""),
    ("Schweiz|Suisse", "CH", ""), ("Bosnia|Herzegovina|Hercegovina", "BA", "="), ("Dalmatia|Slavonia|Istria", "HR", "="),
    ("Venezia Giulia", "IT", "Friuli Venezia Giulia"), ("Sicily", "IT", "Sicily"), ("Sardinia", "IT", "Sardinia"),
    ("Tuscany", "IT", "Tuscany"), ("Apulia|Puglia", "IT", "Apulia"), ("Lombardy", "IT", "Lombardy"), ("Piedmont", "IT", "Piedmont"),
    ("Styria|Steiermark", "AT", "Styria"), ("Carinthia|Kärnten|Kaernten", "AT", "Carinthia"), ("Tyrol|Tirol", "AT", "Tyrol"),
    ("Bavaria|Bayern", "DE", "Bavaria"), ("Normandy|Normandie", "FR", "Normandy"), ("Brittany|Bretagne", "FR", "Brittany"),
    ("Crete", "GR", "Crete"), ("Voivodina|Vojvodina", "RS", "Vojvodina")) for n in names.split("|")]
OLD_COUNTRIES = {"YU": "Yugoslavia", "SU": "Soviet Union", "CSK": "Czechoslovakia"}
AREAS = {"Europe": "Europe", "Africa": "Africa", "North Africa": "North Africa", "Asia": "Asia", "Balkans": "South-East Europe",
         "Balkan": "South-East Europe", "South East Europe": "South-East Europe", "Middle East": "Middle East", "Far East": "Far East",
         "Mediterranean": "Mediterranean", "Adriatic": "Adriatic", "Western Europe": "Western Europe",
         "Central Europe": "Central Europe", "Scandinavia": "Northern Europe"}


def fold(name):
    """"Köln" -> "koln", "S. Vito" -> "s vito": the form names are compared in."""
    t = name.translate(str.maketrans({"ß": "ss", "ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "æ": "ae", "Æ": "AE"}))
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).lower()
    return " ".join(re.findall(r"[a-z0-9]+", t))


_AREA_WORDS = re.compile(r"^(?:Provincia (?:di |del |della |dell['’]|de )|Città metropolitana di |Grad |Town of |Opština |Politischer Bezirk "
                         r"|Landkreis |Département (?:de la |de l['’]|des |du |de |d['’]))", re.I)


def _latin(name):
    return all(ord(c) < 0x250 or unicodedata.combining(c) for c in name)


# ---------------------------------------------------------------- building (tools/get_language_models.py)
def build(out, cities, admin1, admin2, countries, big=5000):
    """Write the gazetteer. The arguments are iterables of lines of the GeoNames files cities500.txt,
    admin1CodesASCII.txt, admin2Codes.txt and countryInfo.txt. Other spellings are kept for towns of `big` people."""
    info = {}
    for line in countries:
        if line.strip() and not line.startswith("#"):
            c = line.rstrip("\n").split("\t")
            info[c[0]] = (c[4], c[8])
    regions = {c[0]: c[1] for c in (l.rstrip("\n").split("\t") for l in admin1) if len(c) > 1}
    counties = {c[0]: _AREA_WORDS.sub("", c[1]) for c in (l.rstrip("\n").split("\t") for l in admin2) if len(c) > 1}

    def macro(cc):
        return MACRO.get(cc) or _CONTINENT.get(info.get(cc, ("", ""))[1], "")
    db = sqlite3.connect(out)
    db.executescript("CREATE TABLE place (id INTEGER PRIMARY KEY, level TEXT, name TEXT, county TEXT, region TEXT,"
                     " country TEXT, macro TEXT, pop INTEGER, lat REAL, lon REAL);"
                     "CREATE TABLE name (key TEXT, id INTEGER, main INTEGER, PRIMARY KEY (key, id)) WITHOUT ROWID;")
    count, rows = 0, []

    def add(level, name, county, region, cc, pop, names, lat=None, lon=None):
        nonlocal count
        count += 1
        country = OLD_COUNTRIES.get(cc) or info.get(cc, (cc, ""))[0]
        db.execute("INSERT INTO place VALUES (?,?,?,?,?,?,?,?,?,?)", (count, level, name, county, region, country, macro(cc), pop, lat, lon))
        keys = {}
        for i, n in enumerate(names):
            key = fold(n)
            if len(key) >= 2 and _latin(n):
                keys.setdefault(key, int(i == 0))
        rows.extend((k, count, m) for k, m in keys.items())

    for cc, (name, _cont) in info.items():
        add("country", name, "", "", cc, 10 ** 8, [name])
    for code, name in regions.items():
        add("region", name, "", name, code.split(".")[0], 10 ** 5, [name])
    for name, cc, region in OLD_NAMES:
        shown = name if region == "=" else region
        if shown:
            add("region", shown, "", shown, cc, 2 * 10 ** 6, [name])
        else:
            add("country", OLD_COUNTRIES.get(cc) or info[cc][0], "", "", cc, 2 * 10 ** 8, [name])
    for name, area in AREAS.items():
        count += 1
        db.execute("INSERT INTO place VALUES (?,?,?,?,?,?,?,?,?,?)", (count, "macro", area, "", "", "", area, 10 ** 8, None, None))
        rows.append((fold(name), count, 1))
    for line in cities:
        c = line.rstrip("\n").split("\t")
        if c[7] == "PPLX":                      # a part of a town: its name would hide the town's
            continue
        pop, a1, a2 = int(c[14] or 0), f"{c[8]}.{c[10]}", f"{c[8]}.{c[10]}.{c[11]}"
        others = [n for n in c[3].split(",") if len(n) >= 4 and not n.isupper()] if pop >= big else []
        add("town", c[1], counties.get(a2, ""), regions.get(a1, ""), c[8], pop, [c[1], c[2]] + others, float(c[4]), float(c[5]))
    db.executemany("INSERT INTO name VALUES (?,?,?)", sorted(rows))      # in key order: many times faster
    db.commit()
    db.close()
    return count


# ---------------------------------------------------------------- looking up
class Gazetteer:
    COLS = ("id", "level", "name", "county", "region", "country", "macro", "pop", "lat", "lon")

    def __init__(self, path):
        self.db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self.lock = threading.Lock()
        self.cache = {}

    def close(self):
        self.db.close()

    def find(self, name):
        """Every place of this name, the likeliest (biggest, and by its main name) first."""
        key = fold(name)
        if key not in self.cache:
            with self.lock:
                rows = self.db.execute(f"SELECT {', '.join('p.' + c for c in self.COLS)}, n.main FROM name n "
                                       "JOIN place p ON p.id = n.id WHERE n.key = ?", (key,)).fetchall()
            found = [dict(zip(self.COLS + ("main",), r)) for r in rows]
            self.cache[key] = sorted(found, key=lambda p: -self.weight(p))
        return self.cache[key]

    @staticmethod
    def weight(p, near=None):
        """How likely a place is to be the one meant. near: {country: share of the places in these documents}."""
        return math.log10(p["pop"] + 10) + (1 if p["main"] else 0) + 4 * (near or {}).get(p["country"], 0)

    def best(self, name, near=None):
        found = self.find(name)
        if not found:
            return None
        top = max(found, key=lambda p: self.weight(p, near))
        if top["level"] == "region":                         # Zadar the town rather than Zadar the county
            top = next((p for p in found if p["level"] == "town" and p["country"] == top["country"] and p["pop"] >= 20000), top)
        return top


def at_level(place, level):
    """(key, label) of the area this place is in at a level. A place known only roughly ("Italy") stays as it is at the
    finer levels."""
    order = LEVELS.index
    level = level if order(level) >= order(place["level"]) else place["level"]
    if level in ("exact", "town"):
        return f"town:{place['id']}", place["name"]
    if level == place["level"] == "region":                  # "Styria" itself, whichever spelling led here
        return f"region:{place['region']}|{place['country']}", place["region"]
    parts = {"county": (place["county"], place["region"], place["country"]), "region": (place["region"], place["country"]),
             "country": (place["country"],), "macro": (place["macro"] or place["country"],)}[level]
    if not parts[0]:                                         # the gazetteer has no county (or region) for it
        return (f"town:{place['id']}", place["name"]) if place["level"] == "town" else at_level(place, LEVELS[order(level) + 1])
    return f"{level}:" + "|".join(parts), parts[0]
