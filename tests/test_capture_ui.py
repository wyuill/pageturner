"""Capture in the real window, offscreen: keys, the red page whose photo is still on the phone, closing, and the photo guide."""
import json
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QCloseEvent, QKeyEvent, QShortcut
from PySide6.QtWidgets import QAbstractButton, QApplication

from pageturner import settings
from pageturner.pages import numbers
from pageturner.phone import PhoneError


def work(app, ctl):
    while ctl.eng.do_next():
        pass
    ctl._pump()
    app.processEvents()


def offline(*_a):
    raise PhoneError("device offline")


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr("pageturner.engine.time.sleep", lambda _s: None)


def test_a_photo_left_on_the_phone_is_red_and_can_be_copied_again(window, monkeypatch):
    app, ctl, win = window
    bar = win.workspace("Capture").of_camera
    real = ctl.eng.phone.pull
    monkeypatch.setattr(ctl.eng.phone, "pull", offline)
    ctl.eng.set_prefix("BOOK")
    ctl._pump()
    ctl.eng.capture()
    work(app, ctl)
    s = ctl.compute_step()
    assert s["key"] == "copy" and s["page"] == 4 and s["level"] == "problem" and "Copy it again" in bar.primary.text()
    assert {b.text() for b in win.banner.btns} == {"Retake", "Copy it again"}

    ctl.eng.set_prefix("OTHER")                                      # it is still red when the piece is opened again
    ctl._pump()
    ctl.eng.set_prefix("BOOK")
    ctl._pump()
    assert ctl.pages[4]["codes"] == ["copy_failed"] and ctl.compute_step()["key"] == "copy" and ctl.sel == 4 and ctl.eng.counter == 5
    ctl.keep(4)
    assert ctl.pages[4]["level"] == "problem"                        # there is nothing to keep

    monkeypatch.setattr(ctl.eng.phone, "pull", real)
    ctl.primary()
    work(app, ctl)
    assert ctl.pages[4]["path"] and 4 in numbers(ctl.cfg["base_dir"], "BOOK") and ctl.compute_step()["key"] != "copy"


def test_a_page_that_never_arrived_can_be_discarded_and_brought_back(window, monkeypatch):
    app, ctl, _win = window
    undo = []
    ctl.toast.connect(lambda _msg, back: undo.append(back))
    ctl.eng.set_prefix("BOOK")
    monkeypatch.setattr(ctl.eng.phone, "pull", offline)
    ctl.eng.capture()
    work(app, ctl)
    ctl.discard(4)
    assert 4 not in ctl.pages and not ctl.eng.stuck() and ctl.eng.counter == 4
    undo[-1]()
    assert 4 in ctl.pages and ctl.eng.stuck() and ctl.eng.counter == 5


def pictures_read(win):
    """Wait for the previews: a picture that is being read can't be moved (see the test of that below)."""
    from pageturner.ui.widgets import photos
    for pool in (win.thumbs.pool, photos.photos().pool):
        pool.waitForDone()


def test_discarding_goes_to_the_page_beside_it(window):
    _app, ctl, win = window
    ctl.select(1)
    pictures_read(win)
    ctl.discard()
    assert ctl.sel == 2 and sorted(ctl.pages) == [2, 3]
    ctl.select(3)
    ctl.discard()
    assert ctl.sel == 2


def test_holding_a_key_down_does_a_thing_once(window):
    _app, ctl, win = window
    assert {s.key().toString() for s in win.findChildren(QShortcut) if s.parent() is win and s.autoRepeat()} == {"Left", "Right"}
    ctl.eng.running, ctl.cfg["manual_mode"] = True, True
    with ctl.eng.capture_lock:                                       # Space again while a photo is being taken
        ctl.take_photo()
    assert not ctl.eng.capture_now


def test_closing_waits_for_photos_on_their_way(window):
    app, ctl, win = window
    ctl.eng.set_prefix("BOOK")
    ctl.eng.capture()
    ctl.eng.capture()
    asked = []

    def close(answer):
        win._ask_unsaved = lambda n: asked.append(n) or answer
        e = QCloseEvent()
        win.closeEvent(e)
        return e.isAccepted()
    assert not close("stay") and not win.closing and asked == [2]
    assert not close("wait") and win.closing
    work(app, ctl)
    end = time.time() + 5
    while win.isVisible() and time.time() < end:
        app.processEvents()
    assert not win.isVisible() and numbers(ctl.cfg["base_dir"], "BOOK") == {1, 2, 3, 4, 5}


def test_photos_are_added_in_the_order_people_expect():
    from pageturner.ui.main_window import in_order
    assert sorted(["b10.jpg", "B2.jpg", "a.jpg", "b1.jpg"], key=in_order) == ["a.jpg", "b1.jpg", "B2.jpg", "b10.jpg"]


def test_every_button_has_a_name_for_screen_readers(window):
    _app, _ctl, win = window
    ours = [b for b in win.findChildren(QAbstractButton) if b.toolTip() and not b.text()]
    assert len(ours) > 15 and not [b.toolTip() for b in ours if not b.accessibleName()]
    assert not [b.accessibleName() for b in ours if "<" in b.accessibleName()]


@pytest.mark.parametrize("which", ["photos", "app"])
def test_the_guides_go_through_their_steps(window, which):
    _app, _ctl, win = window
    from pageturner.ui.guide import GUIDES, Guide
    steps = GUIDES[which][1]
    g = Guide(which, win)
    seen = []
    for i in range(len(steps)):
        seen.append(g.title.text())
        assert g.picture.there() and g.picture.accessibleName()
        assert g.other.isHidden() == (i + 1 < len(steps))
        assert [b.text() for b in g.group.buttons() if b.isChecked()] == [steps[i][0]] * bool(steps[i][0])
        g.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Right, Qt.KeyboardModifier.NoModifier))
    assert seen == [s[2] for s in steps] and g.next.text() == "Done"
    g.other.click()                                       # on to the other one, from its start
    assert g.which != which and g.i == 0 and g.next.text() == "Next"
    if g.which == "app":
        next(b for b in g.group.buttons() if b.text() == "Explore the text").click()
        assert g.steps[g.i][0] == "Explore the text" and g.steps[g.i - 1][0] == "Check photos"


def test_the_user_guide_has_the_same_guides():
    from pageturner.ui import theme
    from pageturner.ui.guide import GUIDES, markdown
    guide = (theme.ASSETS.parent / "GUIDE.md").read_text(encoding="utf-8")
    assert markdown("app") in guide and markdown("photos") in guide
    pictures = {f.name for f in (theme.ASSETS / "guide").iterdir()}
    assert pictures == {s[1] for _name, steps in GUIDES.values() for s in steps}


def test_the_font_comes_with_it(window):
    from PySide6.QtGui import QFontInfo
    from pageturner.ui import theme
    app, *_ = window
    before = app.font()
    try:
        theme.load_fonts(app)
        assert len(theme.FONT_FILES) == 4 and QFontInfo(app.font()).family() == "Source Sans 3"
    finally:
        app.setFont(before)


def test_only_one_at_a_time(tmp_path):
    from app import only_one
    QApplication.instance() or QApplication([])
    first = only_one(tmp_path / "a.json")
    assert first is not None and only_one(tmp_path / "a.json") is None and only_one(tmp_path / "b.json") is not None
    first.unlock()
    assert only_one(tmp_path / "a.json") is not None


def test_the_deep_reader_can_be_downloaded_from_settings(window, monkeypatch):
    app, ctl, win = window
    from pageturner import deep_install
    from pageturner import deep_read as dr
    from pageturner.ui.settings_dialog import SettingsDialog

    asked = []

    def install(cfg, progress, model):
        asked.append(model)
        progress("Downloading", 1, 2)
        for sub, name in (dr.SERVER, *dr.MODELS[model]["files"].values()):
            f = Path(cfg["deep_read_dir"]) / sub / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"x")
    monkeypatch.setattr(deep_install, "install", install)
    capture = win.workspace("Capture")
    asked_for = []
    capture.reading.get_deep.disconnect()
    capture.reading.get_deep.connect(lambda: asked_for.append(1))
    ctl.set_text_level("light")
    capture.reading.buttons["deep"].click()                                      # not there yet: it says how to get it, and stays Quick
    assert asked_for and capture.reading.buttons["light"].isChecked() and ctl.text_level() == "light"
    d = SettingsDialog(ctl, win)
    assert not d.get_deep.isHidden() and "1.4 GB" in d.get_deep.text()
    d.get_deep.click()
    end = time.time() + 5
    while ctl.installing and time.time() < end:
        ctl._pump()
        time.sleep(.01)
    app.processEvents()
    assert not ctl.installing and capture.reading.installed and asked == ["glm"]
    capture.reading.buttons["deep"].click()
    assert ctl.text_level() == "deep" and capture.reading.buttons["deep"].isChecked()
    d = SettingsDialog(ctl, win)
    assert d.get_deep.isHidden()
    d.deep_model.setCurrentIndex(d.deep_model.findData("qwen"))                  # the other one: fetched when the choice is saved
    assert not d.get_deep.isHidden() and "2.3 GB" in d.get_deep.text()
    d._save()
    end = time.time() + 5
    while ctl.installing and time.time() < end:
        ctl._pump()
        time.sleep(.01)
    assert asked == ["glm", "qwen"] and dr.model_for(ctl.cfg) == "qwen"


def test_settings_survive_being_held(cfg, monkeypatch):
    settings.save_cfg({**cfg, "still_seconds": 2.0})
    assert json.loads(settings.CFG_PATH.read_text())["still_seconds"] == 2.0


def test_a_page_whose_picture_is_in_use_is_not_half_discarded(window, monkeypatch):
    """OneDrive or a picture viewer has the file open."""
    from pageturner import pages
    _app, ctl, win = window
    said = []
    ctl.log.connect(lambda text, _level: said.append(text))
    monkeypatch.setattr(pages.time, "sleep", lambda _s: None)
    ctl.select(1)
    path = ctl.pages[1]["path"]
    with open(path, "rb"):                                # Windows doesn't let it be moved now
        ctl.discard()
    ctl._pump()
    assert sorted(ctl.pages) == [1, 2, 3] and ctl.sel == 1 and any("not discarded" in t for t in said)
    monkeypatch.undo()
    pictures_read(win)
    ctl.discard()
    assert sorted(ctl.pages) == [2, 3]
