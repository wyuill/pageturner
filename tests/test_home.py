"""The Home screen: three choices, which piece, and the way back to where you were."""
import shutil
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from pageturner import recent, settings
from pageturner.ui.workspaces.home import ALL, ANALYSIS, CAPTURE, HOME, REVIEW


def until(app, ctl, done):
    end = time.time() + 10
    while not done() and time.time() < end:
        ctl._pump()
        app.processEvents()
        time.sleep(0.01)
    assert done()


@pytest.fixture
def home(window):
    app, ctl, win = window
    h = win.workspaces[HOME]

    def go():
        h.known = False
        win.show_workspace(CAPTURE)
        win.show_home()
        until(app, ctl, lambda: h.known and not h.looking)
        return h
    return app, ctl, win, go


def another(ctl, name, pages=1):
    """One more piece in the save folder, with copies of the first page."""
    from pathlib import Path
    base = Path(ctl.cfg["base_dir"])
    (base / name).mkdir()
    for n in range(1, pages + 1):
        shutil.copy(base / "BOOK" / "BOOK_0001.jpg", base / name / f"{name}_{n:04d}.jpg")


def names(h):
    return [it.text().split("\n")[0] for it in h.shown()]


def test_pieces_are_listed_the_one_opened_last_first(tmp_path):
    for name in ("A", "B", "C", "_notes", "EMPTY"):
        (tmp_path / name).mkdir()
        if name in "ABC":
            (tmp_path / name / f"{name}_0001.jpg").write_bytes(b"x")
    cfg = {}
    for name in ("C", "A", "c"):
        recent.opened(cfg, name)
    assert cfg["recent"] == ["c", "A"]
    assert [p["prefix"] for p in recent.pieces(tmp_path, cfg["recent"])] == ["C", "A", "B"]
    assert recent.pieces(tmp_path / "none") == []


def test_what_you_opened_stays_on_this_computer():
    recent.opened(dict(settings.DEFAULTS), "WO 95")
    assert settings.DEFAULTS["recent"] == []
    assert not {"recent", "last_screen"} & set(settings.shareable(dict(settings.DEFAULTS)))


def test_without_photos_only_taking_them_is_offered(home):
    app, ctl, win, go = home
    h = go()
    assert h.check.isEnabled() and h.search.isEnabled()
    h._looked([])
    assert not h.check.isEnabled() and not h.search.isEnabled() and h.photos.isEnabled()
    assert "first" in h.check.says.text()


def test_one_piece_is_not_asked_about(home):
    app, ctl, win, go = home
    go().check.click()
    assert win.current == REVIEW
    go().search.click()
    assert win.current == ANALYSIS and not win.workspace("Analysis").search.all.isChecked()


def test_choosing_which_piece(home):
    app, ctl, win, go = home
    another(ctl, "OTHER", 3)
    h = go()
    h.check.click()
    assert win.current == HOME and h.steps.currentIndex() == 1 and h.q.isHidden()
    assert names(h) == ["BOOK", "OTHER"] and "3 pages" in h.list.item(1).text()
    h.list.itemClicked.emit(h.list.item(1))
    ctl._pump()
    assert ctl.eng.prefix == "OTHER" and win.current == REVIEW and len(ctl.pages) == 3

    h = go()
    h.search.click()
    assert h.list.item(0).data(Qt.ItemDataRole.UserRole) == ALL and names(h)[1] == "OTHER"          # now the last one opened
    h.list.itemActivated.emit(h.list.item(0))
    assert win.current == ANALYSIS and win.workspace("Analysis").search.all.isChecked() and ctl.eng.prefix == "OTHER"


def test_typing_a_new_reference(home):
    app, ctl, win, go = home
    ctl.files = [{"ref": "AB 1/2", "title": "War diary", "rank": 1, "dates": ""}]
    h = go()
    h.photos.click()
    assert names(h) == ["BOOK", "AB 1/2   War diary"]
    h.go.click()
    assert win.current == HOME                               # nothing typed yet
    h.q.setText("diary")
    assert names(h) == ["AB 1/2   War diary"]
    h.q.setText("WO 170/692")
    assert not names(h)
    QTest.keyClick(h.q, Qt.Key.Key_Return)
    ctl._pump()
    assert win.current == CAPTURE and ctl.eng.prefix == "WO_170-692" and not ctl.pages
    h = go()
    assert h.carry_on.title.text() == "Carry on taking photos of WO 170/692"


def test_another_piece_stops_taking_photos(home):
    """Or the page that is under the camera would be saved in the piece you only want to look at."""
    app, ctl, win, go = home
    another(ctl, "OTHER")
    h = go()
    ctl.eng.running = True
    h._open("check", "BOOK")
    assert ctl.eng.running                                   # the same piece: carries on
    h._open("check", "OTHER")
    assert not ctl.eng.running and ctl.eng.prefix == "OTHER"


def test_not_while_pages_are_being_cropped(home, monkeypatch):
    app, ctl, win, go = home
    another(ctl, "OTHER")
    h = go()
    ctl.eng.running = True
    monkeypatch.setattr(type(ctl), "redetecting", True, raising=False)
    ctl.redetecting = True
    h._open("check", "OTHER")
    ctl.redetecting = False
    assert win.current == HOME and ctl.eng.prefix == "BOOK" and ctl.eng.running
    ctl.eng.running = False


def test_carry_on_goes_back(home):
    app, ctl, win, go = home
    for screen, words in ((ANALYSIS, "searching"), (REVIEW, "checking the photos of"), (CAPTURE, "taking photos of")):
        win.show_workspace(CAPTURE)
        win.show_workspace(screen)
        win.show_home()
        assert win.workspaces[HOME].carry_on.title.text() == f"Carry on {words} BOOK"
        win.workspaces[HOME].carry_on.click()
        assert win.current == screen


def test_keys_at_home(home):
    """Nothing can happen to a page that cannot be seen, and the three choices work without a mouse."""
    app, ctl, win, go = home
    h, there = go(), set(ctl.pages)
    win._delete()
    assert set(ctl.pages) == there
    assert win.book.isHidden() and win.banner.isHidden()
    QTest.keyClick(h.photos, Qt.Key.Key_Return)
    assert h.steps.currentIndex() == 1
    win.show_home()                                          # the tab again: back to the choices
    assert h.steps.currentIndex() == 0
    win.show_workspace(CAPTURE)
    assert not win.book.isHidden()


def test_adding_photos(home, monkeypatch):
    app, ctl, win, go = home
    asked = []
    monkeypatch.setattr(win, "_add_photos", lambda: asked.append(ctl.eng.prefix))
    h = go()
    h.add.click()
    h.q.setText("NEW 1")
    h.go.click()
    assert asked == ["NEW_1"] and win.current == CAPTURE


def test_the_tabs_say_what_they_do(home):
    app, ctl, win, go = home
    assert [win.tabs.button(i).text() for i in (HOME, CAPTURE, REVIEW, ANALYSIS)] == ["Home", "Take photos", "Check photos", "Explore the text"]
    assert win.tabs.button(HOME).x() < win.tabs.button(CAPTURE).x()


def test_the_piece_box_says_which_piece_is_open(home):
    """Or pressing Enter in it would go back to the one it still showed, and photos would be put there."""
    app, ctl, win, go = home
    another(ctl, "OTHER")
    ctl.files = [{"ref": "AB 1/2", "title": "War diary", "rank": 1, "dates": ""}]
    ctl.files_loaded.emit(ctl.files)
    win.book.setCurrentIndex(0)
    win._book_picked(0)
    ctl._pump()
    assert ctl.eng.prefix == "AB_1-2" and "War diary" in win.book.currentText()
    go()._open("check", "OTHER")
    ctl._pump()
    assert win.book.currentText() == "OTHER"
    win._book_entered()
    assert ctl.eng.prefix == "OTHER"
    ctl.set_book("AB 1/2")
    ctl._pump()
    assert "War diary" in win.book.currentText()


@pytest.mark.parametrize("how", ["key", "click"])
def test_a_half_typed_reference_is_not_a_piece(home, how, monkeypatch):
    app, ctl, win, go = home
    win.show_workspace(CAPTURE)
    win.activateWindow()
    win.book.setFocus()
    app.processEvents()
    QTest.keyClicks(win.book.lineEdit(), "AB 1")
    if how == "click":
        monkeypatch.setattr(win, "_pressing_home", lambda: True)          # there is no real mouse here
        QTest.mouseClick(win.tabs.button(HOME), Qt.MouseButton.LeftButton)
    else:
        win.show_home()
    ctl._pump()
    assert win.current == HOME and ctl.eng.prefix == "BOOK" and win.book.currentText() == "BOOK"


def test_a_save_folder_that_is_gone_is_not_the_same_as_no_photos(home, tmp_path):
    app, ctl, win, go = home
    h = go()
    assert h.gone.isHidden() and ctl.cfg["had_pages"]
    there, ctl.cfg["base_dir"] = ctl.cfg["base_dir"], str(tmp_path / "unplugged")
    go()
    assert not h.gone.isHidden() and "unplugged" in h.gone_says.text() and "cannot be found" in h.check.says.text() and not h.check.isEnabled()
    ctl.cfg["base_dir"] = there
    go()
    assert h.gone.isHidden() and h.check.isEnabled()
    assert not recent.lost({"base_dir": str(tmp_path / "new")})              # a new install


def test_it_says_that_it_is_looking(home):
    app, ctl, win, go = home
    h = go()
    h.found, h.known = [], False
    h.choose("check")
    assert not h.started.isHidden() and "Looking" in h.started.text()
    h.look()
    until(app, ctl, lambda: h.known)
    assert names(h) == ["BOOK"] and h.started.text() == "Choose one"


@pytest.mark.parametrize("typed, meant", [("WO170/692", "WO 170/692"), ("wo 170 692", "WO 170/692"), ("W0 170/692", None), ("WP 170/692", "WO 170/692"),
                                          ("WO 170/693", None), ("WO 17/692", None), ("Diary", None)])
def test_a_slip_in_a_reference(typed, meant):
    assert recent.like(typed, ["AB 1", "WO 170/692", "Diaries"]) == meant


def test_did_you_mean(home):
    app, ctl, win, go = home
    another(ctl, "AB_12-3", 2)
    ctl.notes.set_setting("AB_12-3", "reference", "AB 12/3")
    h = go()
    h.photos.click()
    h.q.setText("AB12/3")
    h.go.click()
    assert win.current == HOME and not h.same.isHidden() and "AB 12/3" in h.same_says.text() and "2 pages" in h.same_says.text()
    h.same_yes.click()
    assert ctl.eng.prefix == "AB_12-3" and win.current == CAPTURE
    h = go()
    h.photos.click()
    assert h.same.isHidden()
    h.q.setText("AB12/3")
    h.go.click()
    h.same_no.click()
    assert ctl.eng.prefix == "AB12-3"


def test_the_piece_list_opens_wide_enough_to_read(home):
    app, ctl, win, go = home
    ctl.files = [{"ref": "AB 1/2", "title": "War diary of the headquarters, with orders and maps", "rank": 1, "dates": ""}]
    ctl.files_loaded.emit(ctl.files)
    win.show_workspace(CAPTURE)
    win.book.setFixedWidth(150)
    win.book.showPopup()
    assert win.book.view().width() >= win.book.view().sizeHintForColumn(0) > 150
    win.book.hidePopup()
