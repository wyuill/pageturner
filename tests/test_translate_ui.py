"""Translating a page from Review, and French and German pages by themselves (Settings)."""
import time

import pytest

from pageturner import language_models as lm
from pageturner import translate as tr
from test_editing_ui import lines
from pageturner.ui.control.translating import HERE

FRENCH = ["Le commandant de la division est dans la ville.", "Les troupes ont \u00e9t\u00e9 relev\u00e9es et nous ne sont pas avec elle."]
ENGLISH = ["The enemy has been seen on the road to the north.", "It is not known if they will stay."]


@pytest.fixture
def french(review, monkeypatch):
    """Review with a French page 1 and an English page 2; the translator says each sentence in capitals."""
    app, ctl, win, rev = review
    made = []

    class Fake:
        def __init__(self, folder, threads=0):
            made.append(threads)

        def translate(self, s):
            made.append(s)
            if getattr(ctl, "slow", None):
                ctl.slow.wait(5)
            return s.upper()
    monkeypatch.setattr(tr, "LocalTranslator", Fake)
    monkeypatch.setattr(lm, "path", lambda _cfg, part: "there" if part in tr.LOCAL else None)
    for n, text in ((1, FRENCH), (2, ENGLISH)):
        ctl.hub.add("BOOK", n, ctl.pages[n]["path"], {"lines": lines(text), "readable": 0.9, "words": 9, "unread": [], "rv": 9})
    ctl.select(2)
    ctl.select(1)
    app.processEvents()
    return app, ctl, win, rev, made


def wait(app, ctl, until=None):
    end = time.time() + 10
    while time.time() < end and (ctl.translating if until is None else not until()):
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()


def saved(ctl, n, piece="BOOK"):
    return tr.saved(ctl.cfg, piece, ctl.hub.get(piece, n))


def test_a_page_is_translated_from_review(french):
    app, ctl, win, rev, made = french
    panel = rev.english
    rev.tabs.setCurrentWidget(panel)
    assert "In French" in panel.info.text() and panel.bar.local.isEnabled() and panel.text.isHidden()
    panel.bar.local.click()
    assert not panel.bar.local.isEnabled() and "Translating" in panel.info.text()
    wait(app, ctl)
    assert FRENCH[0].upper() in panel.text.toPlainText() and HERE in panel.info.text() and rev.tabs.tabText(2) == "Translation \u25cf"
    ctl.select(2)
    assert "in English" in panel.info.text() and not panel.bar.local.isEnabled() and rev.tabs.tabText(2) == "Translation"
    assert not saved(ctl, 2) and made[1:] == [s for p in tr.segments(ctl.hub.get("BOOK", 1)) for s in p]


def test_by_themselves_only_if_you_choose_so(french, monkeypatch):
    app, ctl, win, rev, made = french
    ctl.settled = 0
    ctl.translate_next()
    assert not ctl.translating and ctl.cfg["translate"] == "manual"
    ctl.cfg["translate"] = "auto"
    monkeypatch.setattr(ctl, "_deep_can_run", lambda: False)
    ctl.translate_next()
    assert not ctl.translating                               # the fast reader is still at work
    monkeypatch.setattr(ctl, "_deep_can_run", lambda: True)
    ctl.translate_next()
    assert ctl.translating and not ctl.translate_busy
    wait(app, ctl)
    assert saved(ctl, 1)["left"] == 0 and made[0] == 1       # with one thread
    done = len(made)
    for _ in range(3):
        ctl.translate_next()
        wait(app, ctl)
    assert len(made) == done and not saved(ctl, 2)           # an English page is left alone, and nothing is done twice
    assert "\u25cf" in rev.tabs.tabText(2)


def test_a_page_waits_for_its_deep_read(french, monkeypatch):
    app, ctl, win, rev, made = french
    ctl.cfg["translate"], ctl.settled = "auto", 0
    monkeypatch.setattr(ctl, "_deep_can_run", lambda: True)
    monkeypatch.setattr(ctl, "deep_state", lambda: "")
    monkeypatch.setattr(ctl.deep, "pending", lambda *_: 3)
    ctl.translate_next()
    assert not ctl.translating
    pg = ctl.hub.get("BOOK", 1)
    box = pg["ocr"]["lines"][1]["box"]
    ctl.hub.add_deep("BOOK", 1, {"lines": [{"text": "Les troupes sont dans la gare.", "chunk": 0, "box": box, "conf": 0.9}], "chunks": [{"band": box}], "v": 99})
    ctl.translate_next()
    wait(app, ctl)
    said = " ".join(e for p in saved(ctl, 1)["paragraphs"] for _s, e in p)
    assert "DANS LA GARE" in said and "RELEV" not in said    # the text as it is shown


def test_what_you_ask_for_goes_first(french, monkeypatch):
    import threading
    app, ctl, win, rev, made = french
    ctl.hub.add("BOOK", 3, ctl.pages[3]["path"], {"lines": lines(["Der Kommandeur ist mit den Truppen in die Stadt gekommen und wird auch am Montag nicht abreisen."]),
                                                   "readable": 0.9, "words": 9, "unread": [], "rv": 9})
    monkeypatch.setattr(ctl, "_deep_can_run", lambda: True)
    ctl.cfg["translate"], ctl.slow = "auto", threading.Event()
    ctl.translate_next()
    wait(app, ctl, lambda: len(made) > 1)
    ctl.select(3)
    rev.english.bar.local.click()
    assert ctl.translate_busy and not rev.english.bar.local.isEnabled()
    ctl.slow.set()
    wait(app, ctl, lambda: saved(ctl, 3))
    wait(app, ctl)
    assert not saved(ctl, 1)                                 # it was stopped for that
    ctl.translate_next()
    wait(app, ctl)
    assert saved(ctl, 1)                                     # and is done afterwards


def test_a_page_that_changed_meanwhile_is_not_saved_under_its_number(french):
    import threading
    app, ctl, win, rev, made = french
    ctl.slow = threading.Event()
    assert ctl.translate(("BOOK", 1))
    wait(app, ctl, lambda: len(made) > 1)
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], {"lines": lines(["Autre chose."]), "readable": 0.9, "words": 2, "unread": [], "rv": 9})
    ctl.slow.set()
    wait(app, ctl)
    assert not saved(ctl, 1) and "changed meanwhile" in rev.english.info.text()


def test_the_setting(french, monkeypatch):
    from pageturner.ui.settings_dialog import SettingsDialog
    app, ctl, win, rev, made = french
    fetched = []
    monkeypatch.setattr(ctl, "install_models", fetched.append)
    monkeypatch.setattr(lm, "path", lambda *_: None)
    d = SettingsDialog(ctl, win)
    box = d.w["translate"]
    assert box.currentData() == "manual"
    box.setCurrentIndex(box.findData("auto"))
    d._save()
    assert ctl.cfg["translate"] == "auto" and fetched == [["fr", "de"]]
