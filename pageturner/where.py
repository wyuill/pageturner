"""The place of a finding, as you type it, put on the map (offline, with the list of places of places.py).

A town is a point; a county, region, country or wider region is an area, as big as the towns in it are spread. "near Bari",
"Bari?", "between Bari and Foggia", "Vasto, Italy" and "41.12, 16.87" are understood. read() also says how sure it is."""
import math
import re
from typing import NamedTuple

from pageturner import places


class Where(NamedTuple):
    lat: float
    lon: float
    km: float          # how far round the point it may be: 0 for a town
    level: str         # as places.LEVELS
    label: str         # what it was taken to be: "Bari, Apulia, Italy"
    rough: str = ""    # "" sure, "unsure", "near", "between"


# areas that no town in the list says it is in: (lat, lon, km)
_WIDE = {"Yugoslavia": (44.0, 19.0, 350), "Soviet Union": (55.0, 60.0, 2500), "Czechoslovakia": (49.4, 17.0, 250), "Europe": (50.0, 12.0, 1800),
         "Africa": (5.0, 20.0, 3000), "Asia": (40.0, 90.0, 3500), "Far East": (32.0, 120.0, 2000), "Mediterranean": (36.0, 16.0, 1400),
         "Adriatic": (43.0, 15.5, 300)}
_COORDS = re.compile(r"(-?\d{1,2}(?:\.\d+)?)\s*[,;]\s*(-?\d{1,3}(?:\.\d+)?)")
_UNSURE = re.compile(r"\(\s*\?\s*\)|\?|\b(?:probably|possibly|perhaps|maybe)\b", re.I)
_NEAR = re.compile(r"^(?:(?:\d+(?:\.\d+)?\s*(?:miles?|km|yds|yards)\s+)?(?:(?:north|south|east|west|[ns][ew]?)[- ]?(?:north|south|east|west)?\s+of)|"
                   r"near|nr\.?|outside|around|about|close to|vicinity of|area of)\s+", re.I)
_BETWEEN = re.compile(r"(?:between\s+(.+?)\s+(?:and|&)\s+(.+))|(?:(.+?)\s+to\s+(.+))", re.I)


def km_between(a, b):
    """Kilometres between two (lat, lon)."""
    (p, q), (r, s) = (map(math.radians, a)), (map(math.radians, b))
    h = math.sin((r - p) / 2) ** 2 + math.cos(p) * math.cos(r) * math.sin((s - q) / 2) ** 2
    return 12742 * math.asin(min(1.0, math.sqrt(h)))


class Finder:
    """Looks places up in a places.Gazetteer, and remembers what it found."""

    def __init__(self, gaz):
        self.gaz = gaz
        self.cache, self.areas = {}, {}

    def read(self, text):
        """Where, or None if it is not in the list."""
        text = " ".join(str(text).split()).strip(" .,;")
        if text not in self.cache:
            self.cache[text] = self._read(text) if text else None
        return self.cache[text]

    def _read(self, text):
        unsure = bool(_UNSURE.search(text))
        t = " ".join(_UNSURE.sub(" ", text).split()).strip(" .,;")
        at = _COORDS.fullmatch(t)
        if at:
            lat, lon = float(at[1]), float(at[2])
            return Where(lat, lon, 0.0, "exact", f"{lat:g}, {lon:g}", "unsure" if unsure else "") if abs(lat) <= 90 and abs(lon) <= 180 else None
        near = _NEAR.match(t)
        if near:
            t = t[near.end():]
        got = self._named(t)
        if got:
            if near:
                got = got._replace(km=max(got.km, 15.0), rough="near", label=f"near {got.label}")
            return got._replace(rough="unsure") if unsure and not got.rough else got
        two = _BETWEEN.fullmatch(t)
        ends = [self._named(e) for e in (two[1] or two[3], two[2] or two[4])] if two else [None]
        if all(ends):
            a, b = ends
            half = km_between((a.lat, a.lon), (b.lat, b.lon)) / 2
            return Where((a.lat + b.lat) / 2, (a.lon + b.lon) / 2, half, "region", f"between {a.label.split(',')[0]} and {b.label.split(',')[0]}", "between")
        return None

    def _named(self, t):
        """A name, with what it is in after commas."""
        name, *inside = [p.strip() for p in t.split(",") if p.strip()] or [""]
        found = self.gaz.find(name)
        if not found:
            return None
        rough = ""
        if inside:
            fit = [p for p in found if all(self._in(p, q) for q in inside)]
            found, rough = (fit, "") if fit else (found, "unsure")          # "Vasto, Umbria": there is no such Vasto
            top = max(found, key=self.gaz.weight)
        else:
            top = self.gaz.best(name)
        at = (top["lat"], top["lon"], 0.0) if top["lat"] is not None else self._area(top)
        if not at:
            return None
        parts = [top["name"]] + [p for p in (top["region"] if top["level"] in ("town", "county") else "", top["country"]) if p and p != top["name"]]
        return Where(at[0], at[1], at[2], top["level"], ", ".join(dict.fromkeys(parts)), rough)

    def _in(self, place, name):
        """Whether a place is in the area of this name."""
        key = places.fold(name)
        if key in (places.fold(place[k]) for k in ("county", "region", "country", "macro")):
            return True
        return any(a["level"] != "town" and (a["level"] == "country" and a["country"] == place["country"]
                   or a["level"] == "macro" and a["macro"] == place["macro"]
                   or a["level"] == "region" and a["region"] == place["region"] and a["country"] == place["country"]) for a in self.gaz.find(name))

    def _area(self, place):
        """(lat, lon, km) of an area, from the towns in it."""
        level = place["level"]
        column = {"county": "county", "region": "region", "country": "country", "macro": "macro"}.get(level)
        if not column:
            return None
        key = (level, place[column], place["country"])
        if key not in self.areas:
            where = f"level = 'town' AND {column} = ?" + (" AND country = ?" if level in ("county", "region") else "")
            args = (place[column], place["country"]) if level in ("county", "region") else (place[column],)
            with self.gaz.lock:
                rows = self.gaz.db.execute(f"SELECT lat, lon, pop FROM place WHERE {where}", args).fetchall()
            got = _spread(rows) if rows else _WIDE.get(place[column])
            if not got and level in ("county", "region"):             # "Dalmatia": somewhere in its country
                got = self._area({**place, "level": "country"})
            self.areas[key] = got
        return self.areas[key]


def _spread(rows):
    """The middle of some towns, counting big ones for more, and how far from it they mostly are."""
    weights = [math.sqrt((pop or 0) + 100) for _a, _b, pop in rows]
    total = sum(weights)
    lat = sum(w * r[0] for w, r in zip(weights, rows)) / total
    # longitudes are averaged as directions, so that an area across the date line does not end up on the other side of the world
    x = sum(w * math.cos(math.radians(r[1])) for w, r in zip(weights, rows))
    y = sum(w * math.sin(math.radians(r[1])) for w, r in zip(weights, rows))
    lon = math.degrees(math.atan2(y, x))
    far = math.sqrt(sum(w * km_between((lat, lon), (r[0], r[1])) ** 2 for w, r in zip(weights, rows)) / total)
    return lat, lon, round(far)
