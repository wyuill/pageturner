"""Rough dates, places on the map, the timeline, waiting to read a page being edited, and holding the deep reader back."""
import subprocess
import sys
import time

import pytest

from pageturner import deep_read
from pageturner import findings
from pageturner import places
from pageturner import when
from pageturner import where
from test_findings import row


def day(text):
    got = when.read(text)
    return got and (got.label, got.rough)


@pytest.mark.parametrize("typed, shown, rough", [
    ("6/6/44", "6 June 1944", ""), ("14th June 1789", "14 June 1789", ""), ("c.1944", "c. 1944", "about"), ("about 1910", "c. 1910", "about"),
    ("early 1944", "early 1944", "about"), ("Summer 1944", "summer 1944", "about"), ("6 June 1944?", "6 June 1944?", "unsure"),
    ("probably May 1944", "May 1944?", "unsure"), ("before June 1944", "before June 1944", "before"), ("after 1943", "after 1943", "after"),
    ("between 6 and 8 June 1944", "6\u20138 June 1944", "range"), ("6-8 June 1944", "6\u20138 June 1944", "range"),
    ("6/6/44 - 8/6/44", "6\u20138 June 1944", "range"), ("1943-45", "1943\u20131945", "range"),
    ("June to August 1944", "Jun \u2013 Aug 1944", "range"), ("Dec 1944 - Jan 1945", "Dec 1944 \u2013 Jan 1945", "range")])
def test_dates_are_written_one_way(typed, shown, rough):
    assert day(typed) == (shown, rough)


def test_before_is_put_in_order_where_it_ends():
    typed = ["before August 1944", "3 September 1943", "c. 1944", "October 1944"]
    assert [r["date"] for r in findings.in_order([row(i, d) for i, d in enumerate(typed)])] == ["3 September 1943", "c. 1944", "before August 1944", "October 1944"]


def test_what_is_not_a_date():
    assert when.read("") is None and when.read("spring") is None and when.shown("some  time") == "some time"


@pytest.fixture
def spots(cfg, tmp_path):
    """A small list of places: Bari and Foggia in Apulia, Italy."""
    out = tmp_path / "engines" / "language" / "places.db"
    out.parent.mkdir(parents=True)

    def city(name, lat, lon, pop):
        return "\t".join(["1", name, name, "", str(lat), str(lon), "P", "PPL", "IT", "", "13", "BA", "", "", str(pop)])
    places.build(out, [city("Bari", 41.12, 16.87, 300000), city("Foggia", 41.46, 15.55, 150000)], ["IT.13\tApulia"], [],
                 ["\t".join([cc, cc, "0", cc, "Italy" if cc == "IT" else cc, "", "1", "1", "EU"]) for cc in sorted({"IT", *(c for _n, c, _r in places.OLD_NAMES)})
                  if cc not in places.OLD_COUNTRIES])
    return out


def test_places_are_put_on_the_map(spots):
    gaz = places.Gazetteer(spots)
    try:
        f = where.Finder(gaz)
        assert (f.read("Bari").label, f.read("Bari").km, f.read("Bari").rough) == ("Bari, Apulia, Italy", 0, "")
        assert f.read("near Bari").rough == "near" and f.read("Bari?").rough == "unsure" and f.read("Bari, Italy").rough == ""
        italy = f.read("Italy")
        assert italy.level == "country" and italy.km > 10 and 41 < italy.lat < 42
        between = f.read("between Bari and Foggia")
        assert between.rough == "between" and 15.55 < between.lon < 16.87
        assert f.read("41.1, 16.9").level == "exact" and f.read("Nowhere at all") is None and f.read("") is None
    finally:
        gaz.close()


def test_the_timeline_and_map(window, spots):
    qapp, ctl, w = window
    sid = ctl.new_subject("Alan", "person")
    for r in (row(1, "6 June 1944", "both", place="Bari", tags=["a", "b"]), row(2, "1944", "no place"),
              row(3, "", "no date", place="Foggia"), row(4, "1944", "lost", place="Nowhere")):
        ctl.save_finding(sid, r)
    tab = w.workspace("Analysis").timeline
    w.workspace("Analysis").tabs.setCurrentWidget(tab)
    qapp.processEvents()
    tab.refresh()
    assert sorted(s[1].split("/")[1] for s in tab.map.spots) == ["1", "3"]
    lanes = {(name, below): [i[3].split("/")[1] for i in items] for name, _c, below, items in tab.time.lanes}
    assert lanes == {("a", False): ["1"], ("b", False): ["1"], ("No tag", False): ["4"], ("No tag", True): ["2"]}
    assert "Nowhere" in tab.info.text()
    tab.time.grab(), tab.map.grab()                  # they draw
    tab.pick([f"{sid}/1"])
    assert "6 June 1944" in tab.detail.text()
    tab.group.setCurrentIndex(2)
    tab.refresh()
    assert [name for name, *_ in tab.time.lanes] == ["Bari", "Nowhere", "No place"]


def test_a_page_being_turned_is_read_once_you_stop(window, monkeypatch):
    qapp, ctl, w = window
    sent = []
    monkeypatch.setattr(ctl, "submit_ocr", lambda prefix, n, path, **k: sent.append((n, k.get("force_rot"))))
    ctl.cfg["edit_read_seconds"] = 60
    n = ctl.sel
    ctl.rotate(n), ctl.rotate(n), ctl.rotate(n)
    ctl.read_edited()
    assert not sent and ctl.to_read(n)
    ctl.read_edited(now=True)
    assert sent == [(n, ctl.pages[n]["rotation"])]
    sent.clear()
    ctl.rotate(n)
    ctl.sel = 0                                      # you go to another page
    ctl.read_edited()
    assert len(sent) == 1 and not ctl.edit_wait


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_deep_reader_can_be_held_back_and_is_let_go_again():
    proc = subprocess.Popen([sys.executable, "-c", "print(sum(range(3 * 10 ** 7)))"], stdout=subprocess.PIPE, text=True)
    try:
        with deep_read.paced(proc, 0.5):
            time.sleep(0.4)
        assert proc.communicate(timeout=60)[0].strip() == str(sum(range(3 * 10 ** 7)))
    finally:
        proc.kill()
    assert deep_read.graphics_share({"deep_read_share": 25}) == 0.25 and deep_read.graphics_share({"deep_read_share": "?"}) == 1.0


def test_time_can_be_narrowed_and_played(window, spots):
    qapp, ctl, w = window
    sid = ctl.new_subject("Alan")
    for r in (row(1, "1943", place="Bari"), row(2, "June 1944", place="Foggia"), row(3, "1945", place="Bari"), row(4, "", place="Italy")):
        ctl.save_finding(sid, r)
    tab = w.workspace("Analysis").timeline
    w.show_workspace(2)
    w.workspace("Analysis").tabs.setCurrentWidget(tab)
    qapp.processEvents()
    tab.refresh()

    def shown():
        return sorted(s[1].split("/")[1] for s in tab.map.spots)
    assert shown() == ["1", "2", "3", "4"] and tab.moment.text() == "All dates"
    tab.start_playing()
    assert shown() == ["1"] and tab.time.window_
    tab._tick()
    assert shown() == ["1", "2"]                              # they add up; 1943 is still there, though it is over
    tab.pause()
    tab.alone.setChecked(True)
    assert shown() == ["2"]
    tab.alone.setChecked(False)
    tab.slider._move(1, 2)
    assert shown() == ["2", "3"]
    tab.show_all()
    assert shown() == ["1", "2", "3", "4"] and tab.time.window_ is None
    before = tab.map.zoom, tab.time.days
    tab.map._buttons[0].click(), tab.time._buttons[0].click()
    assert tab.map.zoom > before[0] and tab.time.days < before[1]


def test_swiping_reaches_what_was_built_before_it_started(window):
    from PySide6.QtWidgets import QAbstractItemView
    from pageturner.ui.touch_scroll import TouchScroll
    qapp, ctl, w = window
    table = w.workspace("Analysis").findings.table
    table.ensurePolished()
    swipes = TouchScroll(qapp)
    try:
        assert table.property("swipes") and table.verticalScrollMode() == QAbstractItemView.ScrollMode.ScrollPerPixel
    finally:
        qapp.removeEventFilter(swipes)


def test_a_page_leaves_unread_once_its_text_is_final(window):
    qapp, ctl, w = window
    n = sorted(ctl.pages)[0]
    ctl.pages[n].update(readable=0.2, approved=False, suggest=None, level="ok")
    assert ctl.unread(ctl.pages[n]) and ctl.tile_level(ctl.pages[n]) == "check" and n in ctl.totals()["BOOK"]["unread"]
    w.show_workspace(1)
    grid = w.workspace("Review").grid.model_
    grid.set_filter("unread")
    assert grid.rows == [n]
    assert ctl.set_text_final("BOOK", n, True)
    assert not ctl.unread(ctl.pages[n]) and ctl.hard_to_read(ctl.pages[n]) and ctl.text_final("BOOK", n)     # still marked as hard to read
    grid.reset()
    assert grid.rows == [] and n not in ctl.totals()["BOOK"]["unread"] and n not in ctl._review_of("BOOK")["unread"]
    assert ctl.set_text_final("BOOK", n, False) and ctl.unread(ctl.pages[n])
