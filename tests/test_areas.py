"""An area drawn on the photo is deep read, also when deep read is off; and changing a page has its text read again."""
import threading
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pageturner import deep_read as dr
from pageturner.pages import load_meta
from test_deep_read import FakeServer, poor_page, wait_for
from test_editing_ui import deep, lines
from test_picking import drag


def reader(tmp_path, got, **kw):
    return dr.DeepReader({"base_dir": str(tmp_path), "deep_read": kw.pop("on", True)}, lambda *a: got.append(a), server_cls=FakeServer, **kw)


def test_read_when_off_or_while_the_fast_reader_is_busy(engine, tmp_path):
    got, free = [], threading.Event()
    r = reader(tmp_path, got, on=False, can_run=lambda: False, can_ask=free.is_set)
    try:
        r.ask("P", 1, engine, poor_page(), [.1, .3, .9, .4])
        time.sleep(.2)
        assert not got and r.asked("P", 1) == [[.1, .3, .9, .4]]                # being cropped: not yet
        free.set()
        r.wake()
        assert wait_for(lambda: got)
        res = got[0][2]
        assert res["extra"] and [c["asked"] for c in res["chunks"]] == [True] and not r.asked("P", 1) and r.server     # kept ready for the next one
    finally:
        r.stop()


def test_goes_before_the_rest_of_the_queue(engine, tmp_path):
    got, go = [], threading.Event()
    r = reader(tmp_path, got, can_run=go.is_set, can_ask=go.is_set)
    order = []
    read = FakeServer.read
    try:
        r.submit("P", 1, engine, poor_page())
        r.submit("P", 2, engine, poor_page())
        r.ask("P", 2, engine, poor_page(), [.1, .1, .5, .14])
        assert r.position("P", 2)["index"] == 0
        FakeServer.read = lambda self, img, max_tokens=600: (order.append(img.shape[1]), read(self, img))[1]
        go.set()
        r.wake()
        assert wait_for(lambda: len(got) == 2)
        assert order[0] == min(order) and order.count(order[0]) == 1            # the narrow one first
        two = next(g[2] for g in got if g[1] == 2)
        assert [bool(c.get("asked")) for c in two["chunks"]] == [False, False, True] and not two["extra"]
    finally:
        FakeServer.read = read
        r.stop()


def test_a_page_submitted_again_keeps_what_was_asked_for(engine, tmp_path):
    r = reader(tmp_path, [], can_run=lambda: False, can_ask=lambda: False)
    try:
        r.ask("P", 1, engine, poor_page(), [.1, .3, .9, .4])
        r.submit("P", 1, engine, poor_page())
        assert r.pending() == 3 and r.asked("P", 1) == [[.1, .3, .9, .4]]
    finally:
        r.stop()


def test_a_tall_area_is_cut_between_lines():
    o = {"rotation": "none", "lines": [{"box": [0, .02 + .04 * i, 1, .05 + .04 * i], "conf": .9, "text": "x"} for i in range(20)]}
    bands = dr.asked_bands([.1, 0, .9, .6], o)
    assert len(bands) == 3 and bands[0][1] == 0 and bands[-1][3] == .6 and all(a[3] == b[1] for a, b in zip(bands, bands[1:]))
    assert not any(l["box"][1] < b[3] < l["box"][3] for b in bands[:-1] for l in o["lines"])
    assert dr.asked_bands([.1, .2, .9, .23], o) == [[.1, .2, .9, .23]]


# ---------------------------------------------------------------- in the window
def checks(r):
    return r.page.checks.text().replace("&nbsp;", " ")


@pytest.fixture
def installed(review, monkeypatch):
    app, ctl, win, r = review
    monkeypatch.setattr(ctl, "_deep_installed", lambda: True)
    asked = []
    monkeypatch.setattr(ctl.deep, "ask", lambda *a, **k: asked.append((a, k)))
    return app, ctl, win, r, asked


@pytest.mark.parametrize("zoomed", [False, True])
def test_a_box_drawn_in_review(installed, zoomed):
    app, ctl, _win, r, asked = installed
    v = r.page.view
    if zoomed:
        v.show_box([.2, .3, .8, .5])
        assert v.zoomed
    usual = r.hint.text()
    r.area_btn.click()
    assert r.area_btn.isChecked() and "Drag a box" in r.hint.text() and v._area == []
    drag(v, (.4, .4), (.6, .45))
    assert not r.area_btn.isChecked() and r.hint.text() == usual and not r.text.picks()
    (prefix, n, _path, _ocr, band), _k = asked[0]
    assert (prefix, n) == ("BOOK", 1) and band == pytest.approx([.4, .4, .6, .45], abs=.01)
    drag(v, (.4, .4), (.6, .45))                                               # only the one box
    assert len(asked) == 1


def test_giving_up(installed):
    app, ctl, _win, r, asked = installed
    v = r.page.view
    r.area_btn.click()
    drag(v, (.4, .4), (.401, .4))                                              # a click is not a box
    assert v._area == [] and not asked
    QTest.keyClick(v, Qt.Key.Key_Escape)
    assert v._area is None and not r.area_btn.isChecked()
    r.area_btn.click()
    ctl.select(2)
    assert v._area is None
    r.area_btn.click()
    r.start_crop()
    assert v._area is None and r.cropping


def test_a_turned_page(installed):
    app, ctl, _win, r, asked = installed
    ctl.pages[1].update(rotation="cw")
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], {"rotation": "cw", "lines": lines(["Capt Smith"]), "readable": .9, "unread": [], "rv": 9})
    ctl.ask_area("BOOK", 1, (.1, .2, .5, .3))
    assert asked[0][0][4] == pytest.approx([.1, .2, .5, .3])


def test_why_not(installed, monkeypatch):
    app, ctl, _win, r, asked = installed
    said = []
    monkeypatch.setattr(ctl, "_log", lambda t, *_a: said.append(t))
    monkeypatch.setattr(ctl, "_deep_installed", lambda: False)
    assert not ctl.ask_area("BOOK", 1, (0, 0, 1, 1)) and "not installed" in said[-1]
    ctl.hub.discard("BOOK", 1)
    assert not ctl.ask_area("BOOK", 1, (0, 0, 1, 1)) and "read first" in said[-1] and not asked


def answer(texts, **kw):
    return {"engine": "x", "v": dr.VERSION, "seconds": 1, "rotation": "none", "extra": True,
            "chunks": [{"band": [0, .5, 1, .6], "asked": True, "text": "\n".join(texts), "seconds": 1}],
            "lines": [{**l, "chunk": 0} for l in lines(texts, .5)], **kw}


def test_its_text_is_shown_said_and_kept(installed, monkeypatch):
    app, ctl, _win, r, _asked = installed
    said = []
    monkeypatch.setattr(ctl, "_log", lambda t, *_a: said.append(t))
    ctl._on_deep("BOOK", 1, answer(["Pte Jones reported sick"]))
    ctl._pump()
    pg = ctl.hub.get("BOOK", 1)
    assert ctl.not_deep_read(pg) and pg["deep"]["part"] and any("Pte Jones" in t and "Page 1" in t for t in said)
    assert "Pte Jones" in r.text.browser.toPlainText() and "Your areas read (1)" in checks(r)
    whole = {"engine": "x", "v": dr.VERSION, "seconds": 1, "rotation": "none", "extra": False,
             "chunks": [{"band": [0, .1, 1, .2], "text": "Other", "seconds": 1}], "lines": [{**lines(["Other"])[0], "chunk": 0}]}
    ctl.hub.add_deep("BOOK", 1, whole)
    pg = ctl.hub.get("BOOK", 1)
    assert [(l["text"], l["chunk"]) for l in pg["deep"]["lines"]] == [("Other", 0), ("Pte Jones reported sick", 1)] and not ctl.not_deep_read(pg)
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], {"rotation": "none", "lines": lines(["Capt Smith"]), "readable": .9, "unread": [], "rv": 9})
    pg = ctl.hub.get("BOOK", 1)                                                # the text read again, of the same picture
    assert [l["text"] for l in pg["deep"]["lines"]] == ["Pte Jones reported sick"] and pg["deep"]["part"]


def test_nothing_readable_is_said(installed, monkeypatch):
    _app, ctl, _win, _r, _asked = installed
    said = []
    monkeypatch.setattr(ctl, "_log", lambda t, *_a: said.append(t))
    ctl._on_deep("BOOK", 1, answer([]))
    ctl._pump()
    assert any("nothing in it could be read" in t for t in said)


# ---------------------------------------------------------------- a page changed by hand is read again
def sent(ctl, monkeypatch):
    out = []
    monkeypatch.setattr(ctl.svc, "submit", lambda prefix, n, path, **k: out.append((prefix, n)))
    return out


def crop(ctl):
    while not ctl.eng.jobs.empty():
        ctl.eng._do_recrop(*ctl.eng.jobs.get_nowait()[1:])
    ctl._pump()


def test_a_new_crop_is_read_again_with_automatic_reading_off(review, monkeypatch):
    app, ctl, _win, r = review
    out = sent(ctl, monkeypatch)
    assert not ctl.cfg["auto_ocr"]
    r.start_crop()
    assert "Its text is then read again." in r.crop_says.text()
    r._crop_whole()
    crop(ctl)
    assert out == [("BOOK", 1)] and ctl.to_read(1) and "reading the text" in r.text.browser.toPlainText() and "Reading text" in checks(r)
    ctl.hub.discard("BOOK", 2)                                                 # never read: left so
    ctl.select(2)
    r.start_crop()
    assert "read" not in r.crop_says.text()
    r._crop_whole()
    crop(ctl)
    assert out == [("BOOK", 1)]


def test_new_settings_say_that_the_text_is_read_again(review, monkeypatch):
    app, ctl, _win, r = review
    out, usual = sent(ctl, monkeypatch), r.hint.text()
    r.toggle_adjust(True)
    assert "read again with these settings" in r.hint.text()
    r.sliders["contrast"].setValue(40)
    r.toggle_adjust(False)
    assert out == [("BOOK", 1)] and r.hint.text() == usual and load_meta(ctl.cfg["base_dir"], "BOOK", 1)["adjust"]["contrast"] == 40


def test_a_page_deep_read_before_is_deep_read_again_though_it_is_off(installed, monkeypatch):
    app, ctl, _win, r, _asked = installed
    out, done = sent(ctl, monkeypatch), []
    deep(ctl, "a third line")
    monkeypatch.setattr(ctl.deep, "submit", lambda prefix, n, *a, **k: done.append((n, k["anyway"])))
    r.toggle_adjust(True)
    assert "read and deep read again" in r.hint.text()
    r.sliders["contrast"].setValue(40)
    r.toggle_adjust(False)
    assert out and "then deep read" in r.text.browser.toPlainText()
    ctl._on_ocr(("BOOK", 1, ctl.pages[1]["path"]), {"rotation": "none", "lines": lines(["Capt Smith"]), "readable": .9, "unread": [], "rv": 9, "seconds": 1}, None)
    ctl._pump()
    assert done == [(1, True)] and not ctl.deep_after
    ctl.reread(2)                                                              # that one had not been
    ctl._on_ocr(("BOOK", 2, ctl.pages[2]["path"]), {"rotation": "none", "lines": lines(["Capt Smith"]), "readable": .9, "unread": [], "rv": 9, "seconds": 1}, None)
    ctl._pump()
    assert done == [(1, True)]
