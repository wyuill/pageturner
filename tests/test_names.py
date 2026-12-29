"""Names of people, places, organisations and dates: found, put together, joined into a network and used in search."""
import json
import re

import pytest

from pageturner import dates
from pageturner import entities as E
from pageturner import places
from pageturner.ner import soften

COUNTRIES = ["#comment", *("\t".join([cc, "", "", "", name, "", "", "", cont]) for cc, name, cont in (
    ("IT", "Italy", "EU"), ("HR", "Croatia", "EU"), ("AT", "Austria", "EU"), ("GB", "United Kingdom", "EU"), ("TR", "Turkey", "AS"),
    ("FR", "France", "EU"), ("DE", "Germany", "EU"), ("US", "United States", "NA"), ("RS", "Serbia", "EU"), ("BA", "Bosnia and Herzegovina", "EU"),
    *((cc, cc, "EU") for cc in "IE NL IR IQ PS TH MM LK RO HU GR PL CH".split())))]
ADMIN1 = ["IT.13\tApulia\t\t", "IT.16\tTuscany\t\t", "HR.15\tZadar\t\t", "TR.58\tSivas\t\t"]
ADMIN2 = ["IT.13.BA\tProvincia di Bari\t\t", "IT.13.BR\tProvincia di Brindisi\t\t", "IT.16.LI\tProvincia di Livorno\t\t"]


def _town(name, others, cc, a1, a2, pop):
    return "\t".join(["1", name, name, others, "41.1", "16.8", "P", "PPL", cc, "", a1, a2, "", "", str(pop)])


@pytest.fixture(scope="module")
def gaz(tmp_path_factory):
    path = tmp_path_factory.mktemp("places") / "places.db"
    places.build(path, [_town("Bari", "", "IT", "13", "BA", 277387), _town("Molfetta", "", "IT", "13", "BA", 57000),
                        _town("Brindisi", "", "IT", "13", "BR", 80000), _town("Livorno", "Leghorn,Livourne", "IT", "16", "LI", 153000),
                        _town("Zadar", "Zara,Iader", "HR", "15", "", 71000), _town("Zara", "", "TR", "58", "", 90000)],
                 ADMIN1, ADMIN2, COUNTRIES)
    g = places.Gazetteer(path)
    yield g
    g.close()


def page(*lines, deep=()):
    line = lambda t: {"text": t, "box": [0.1, 0.1, 0.9, 0.2], "conf": 0.9}      # noqa: E731
    return {"file": "p.jpg", "ocr": {"lines": [line(t) for t in lines]}, "deep": {"lines": [line(t) for t in deep]}}


class Finder:
    """Stands in for the language model: it knows these towns."""
    def find(self, texts):
        return [[("place", m.start(), m.end(), 0.99) for m in re.finditer("BARI|MOLFETTA|BRINDISI|LIVORNO", t)] for t in texts]


def names_on(pages, gaz=None, fixes=None):
    return E.build(pages, {k: E.page_mentions(p, Finder(), gaz) for k, p in pages.items()}, fixes, gaz)


def by(names, kind):
    return {n.label: n for n in names if n.kind == kind}


# ---------------------------------------------------------------- places
def test_an_old_or_foreign_spelling_leads_to_the_place(gaz):
    assert gaz.best("LEGHORN")["name"] == "Livorno"
    assert gaz.best("Jugoslavia")["country"] == "Yugoslavia"
    assert gaz.best("nowhere at all") is None


def test_which_zara_depends_on_the_country_the_documents_are_about(gaz):
    assert gaz.best("Zara")["country"] == "Turkey"
    assert gaz.best("Zara", {"Croatia": 0.6})["name"] == "Zadar"


@pytest.mark.parametrize("level, label, together", [
    ("town", "Bari", False), ("county", "Bari", True), ("region", "Apulia", True), ("country", "Italy", True), ("macro", "Southern Europe", True)])
def test_places_meet_at_wider_levels(gaz, level, label, together):
    a, b = places.at_level(gaz.best("Bari"), level), places.at_level(gaz.best("Molfetta"), level)
    assert a[1] == label and (a == b) == together


def test_yugoslavia_meets_croatia_only_at_the_wider_region(gaz):
    a, b = gaz.best("Yugoslavia"), gaz.best("Zadar")
    assert places.at_level(a, "country") != places.at_level(b, "country")
    assert places.at_level(a, "macro") == places.at_level(b, "macro")


def test_a_country_stays_a_country_at_finer_levels(gaz):
    assert places.at_level(gaz.best("Italy"), "town")[1] == "Italy"


# ---------------------------------------------------------------- finding and putting together
def test_capitals_are_softened_without_moving_anything():
    assert soften("GERMAN TROOPS AT BARI") == "German Troops AT Bari"
    assert soften("The RAF at Bari") == "The RAF at Bari"


def test_one_person_under_several_spellings():
    names = names_on({("P", 1): page("Lt.Col. H.G. EDWARDS commanding"), ("P", 2): page("Major Edwards reported", "Maj. Edwarde left")})
    n, = by(names, "person").values()
    assert n.label == "H. G. Edwards" and len(n.mentions) == 3


def test_two_people_of_one_surname_stay_apart():
    names = names_on({("P", 1): page("Capt. J. Smith and Major W. Smith")})
    assert len(by(names, "person")) == 2


def test_units_written_differently_are_one():
    names = names_on({("P", 1): page("XIII Corps", "13 Corps", "13th Corps"), ("P", 2): page("signal to A.F.H.Q. from AFHQ")})
    orgs = {k: len(n.mentions) for k, n in by(names, "org").items()}
    assert orgs == {"13 Corps": 3, "Allied Force HQ (AFHQ)": 2}


def test_a_mention_points_at_the_words_on_the_page():
    pages = {("P", 1): page("x", "Capt. J. Smith went on 6 June 1944")}
    for n in names_on(pages):
        for piece, i, where, li, a, b, text in n.mentions:
            assert pages[(piece, i)][where]["lines"][li]["text"][a:b] == text


def test_your_corrections_join_and_remove(gaz):
    pages = {("P", 1): page("Capt. J. Smith met Major Jones")}
    fixes = {E.form_key("person", "Capt. J. Smith"): "person|Major Jones", E.form_key("person", "Jones"): ""}
    names = by(names_on(pages, gaz, fixes), "person")
    assert len(names) == 1 and next(iter(names.values())).label.endswith("Jones")
    assert not by(names_on(pages, gaz, {**fixes, E.form_key("person", "Capt. J. Smith"): ""}), "person")


# ---------------------------------------------------------------- granularity
def _labels(keys, size):
    return sorted({name for _id, name in dates.groups(keys, size).values()})


def test_dates_go_together_when_near_not_by_the_calendar():
    dec, jan, jan_before = (1944, 12, 28), (1945, 1, 3), (1944, 1, 3)
    assert _labels([dec, jan, jan_before], "day") == ["28 December 1944", "3 January 1944", "3 January 1945"]
    assert _labels([dec, jan, jan_before], "week") == ["28 Dec 1944 \u2013 3 Jan 1945", "3 January 1944"]
    assert _labels([(1944, 6, 6), (1944, 6, 20)], "month") == ["6\u201320 June 1944"]


@pytest.mark.parametrize("size", ["week", "month", "quarter", "year"])
def test_no_group_of_dates_is_longer_than_asked_for(size):
    import random
    rnd = random.Random(1)
    keys = [(1944 + rnd.randrange(2), rnd.randrange(1, 13), rnd.randrange(0, 29)) for _ in range(300)]
    got = {}
    for k, (id_, _name) in dates.groups(keys, size).items():
        got.setdefault(id_, []).append(k)
    assert sum(map(len, got.values())) == len(set(keys)) and len(got) < len(set(keys))
    for ks in got.values():
        assert len(ks) == 1 or max(dates.span(k)[1] for k in ks) - min(dates.span(k)[0] for k in ks) <= dates.WITHIN[size]


def test_a_date_without_a_day_is_not_put_in_a_week():
    assert _labels([(1944, 6, 0), (1944, 6, 3)], "week") == ["3 June 1944", "June 1944"]
    assert _labels([(1944, 6, 0), (1944, 6, 3)], "month") == ["June 1944"]


def test_regroup_adds_up_the_mentions(gaz):
    pages = {("P", 1): page("BARI 6 June 1944", "MOLFETTA"), ("Q", 1): page("BRINDISI 20 June 1944", "BARI")}
    names = names_on(pages, gaz)
    region = E.regroup(names, "region", "month")
    assert {n.label: len(n.mentions) for n in region} == {"Apulia": 4, "6\u201320 June 1944": 2}
    assert len(by(E.regroup(names, "town", "day"), "date")) == 2


def test_names_only_the_deep_read_saw_are_left_out_unless_asked_for():
    names = names_on({("P", 1): page("6 June 1944", deep=["Capt. J. Invented", "6 June 1944"])})
    assert {n.label for n in E.regroup(names)} == {"6 June 1944"}
    assert len(E.regroup(names, doubtful=True)) == 2


# ---------------------------------------------------------------- network
def _two_pieces(gaz):
    return names_on({("P", 1): page("BARI and BARI", "Capt. J. Smith"), ("P", 2): page("LIVORNO"), ("Q", 1): page("BARI", "Major W. Brown")}, gaz)


def test_network_joins_documents_by_shared_names(gaz):
    nodes, links = E.network(_two_pieces(gaz), lambda p, n: (p, p))
    names = {v["label"]: k for k, v in nodes.items()}
    assert set(names) == {"Bari", "P", "Q"}                      # only what is in both
    assert links == {(names["Bari"], "doc:P"): 2, (names["Bari"], "doc:Q"): 1}
    assert nodes[names["Bari"]]["count"] == 3 and nodes[names["Bari"]]["documents"] == 2


def test_network_of_names_on_the_same_page(gaz):
    nodes, links = E.network(_two_pieces(gaz), lambda p, n: (p, p), shared_only=False, together=True)
    label = {k: v["label"] for k, v in nodes.items()}
    assert {frozenset((label[a], label[b])) for a, b in links} == {frozenset(("Bari", "J. Smith")), frozenset(("Bari", "W. Brown"))}


def test_network_can_leave_documents_out(gaz):
    nodes, _links = E.network(_two_pieces(gaz), lambda p, n: (p, p) if p == "P" else None, shared_only=False)
    assert "doc:Q" not in nodes and all(v["label"] != "W. Brown" for v in nodes.values())


# ---------------------------------------------------------------- search by meaning
@pytest.mark.parametrize("query, place, date, found", [
    ("Leghorn", "town", "day", {1}), ("Apulia", "town", "day", {2, 3}), ("Bari", "town", "day", {2}), ("Bari", "region", "day", {2, 3}),
    ("Italy", "country", "day", {1, 2, 3}), ("March 1945", "town", "day", {1, 2}), ("3 March 1945", "town", "day", {1}),
    ("3 March 1945", "town", "month", {1, 2}), ("3 March 1945", "town", "week", {1}), ("25 February 1945", "town", "week", {1}), ("1945", "town", "day", {1, 2, 3}), ("xiii corps", "town", "day", {3}), ("zzz", "town", "day", set())])
def test_related(gaz, query, place, date, found):
    names = names_on({("P", 1): page("LIVORNO 3 March 1945"), ("P", 2): page("BARI 20 Mar 45"), ("P", 3): page("BRINDISI 13 Corps 1 May 1945")}, gaz)
    assert {m[1] for m in E.related(query, names, gaz, place, date)[1]} == found


# ---------------------------------------------------------------- on disk
class Hub:
    def __init__(self, pages):
        import threading
        self.pages, self.lock = pages, threading.RLock()


def test_index_searches_each_page_once_and_again_when_its_text_changes(cfg, monkeypatch):
    from pageturner.name_index import NameIndex
    looked = []
    real = E.page_mentions
    monkeypatch.setattr(E, "page_mentions", lambda pg, *a: looked.append(pg["ocr"]["lines"][0]["text"]) or real(pg, *a))
    hub = Hub({("P", 1): page("13 Corps"), ("P", 2): page("Capt. J. Smith")})
    ix = NameIndex(cfg, hub)
    ix.run_once()
    assert len(looked) == 2 and {n.label for n in ix.names} == {"13 Corps", "J. Smith"}
    again = NameIndex(cfg, hub)                                  # the app started afresh: read from disk
    again.run_once()
    assert len(looked) == 2 and len(again.names) == 2
    hub.pages[("P", 1)] = page("8 Army")
    again.run_once()
    assert looked[2:] == ["8 Army"] and {n.label for n in again.names} == {"8 Army", "J. Smith"}


def test_index_keeps_going_when_a_file_is_held(cfg, monkeypatch):
    from pageturner.name_index import NameIndex
    said = []

    def held(*_a):
        raise PermissionError("in use")
    monkeypatch.setattr(E, "replace_file", held)
    ix = NameIndex(cfg, Hub({("P", 1): page("13 Corps")}), on_error=said.append)
    ix.run_once()
    assert [n.label for n in ix.names] == ["13 Corps"] and "could not be saved" in said[0]


def test_replace_file_waits_for_a_sync_program(tmp_path, monkeypatch):
    from pageturner import pages
    real, tries = pages.os.replace, []

    def busy(a, b):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError("in use")
        real(a, b)
    monkeypatch.setattr(pages.os, "replace", busy)
    (tmp_path / "a").write_text("new")
    pages.replace_file(tmp_path / "a", tmp_path / "b")
    assert (tmp_path / "b").read_text() == "new" and len(tries) >= 3          # more if a virus scanner really holds it


def test_corrections_are_kept_backed_up_and_undone(cfg, tmp_path):
    cfg["backup_dir"] = str(tmp_path / "backup")
    E.NameStore(cfg).correct({"person|smith|J": "person|Jones", "org|x": ""})
    store = E.NameStore(cfg)
    assert store.corrections() == {"person|smith|J": "person|Jones", "org|x": ""}
    assert json.loads((tmp_path / "backup" / "_names" / "_corrections.json").read_text(encoding="utf-8")) == store.corrections()
    store.correct({"org|x": None})
    assert E.NameStore(cfg).corrections() == {"person|smith|J": "person|Jones"}


def test_corrections_that_cannot_be_read_are_never_written_over(cfg):
    store = E.NameStore(cfg)
    path = store.folder() / "_corrections.json"
    path.parent.mkdir(parents=True)
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(OSError):
        store.correct({"org|x": ""})
    assert path.read_text(encoding="utf-8") == "{broken"


def test_the_picture_has_room_for_every_shape_and_label():
    pytest.importorskip("PySide6")
    from pageturner.ui.widgets.network_view import layout
    ids = [f"n{i}" for i in range(40)]
    links = {(ids[i], ids[j]): 1 + i % 5 for i in range(3) for j in range(3, 40)}
    size, wide, tall = 15, 90, 16
    pos = layout(ids, links, {k: size for k in ids}, labels={k: (wide, tall) for k in ids}, space=(900, 450))
    clash = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]
             if abs(pos[a][0] - pos[b][0]) < wide and abs(pos[a][1] - pos[b][1]) < 2 * size + tall - 4]
    assert not clash
    assert layout(ids, links, {k: size for k in ids}) == layout(ids, links, {k: size for k in ids})      # the same every time
