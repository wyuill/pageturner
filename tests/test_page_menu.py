"""The "..." under the photo: what can be done with a page that has no button of its own."""
import pytest
from PySide6.QtWidgets import QAbstractButton, QMenu

from pageturner.ui.widgets import filmstrip


def entries(reader):
    reader.more.menu().aboutToShow.emit()
    return {a.text().rstrip("\u2026"): a for a in reader.more.menu().actions() if a.text()}


@pytest.fixture
def reader(window):
    app, ctl, win = window
    win.show_workspace(1)
    ctl.select(1)
    app.processEvents()
    return app, ctl, win, win.workspace("Review")


def test_it_has_what_has_no_button_and_nothing_twice(reader):
    app, ctl, win, rev = reader
    assert list(entries(rev)) == ["Split into two pages", "Read the text again", "Discard page"]
    ctl.cfg["crop_sheet"] = True
    there = entries(rev)
    assert "Crop to the whole open file" in there
    named = {b.text() or b.accessibleName() for b in rev.page.findChildren(QAbstractButton) if b.isVisible()}
    assert not named & set(there)


def test_each_acts_on_the_page_shown(reader, monkeypatch):
    app, ctl, win, rev = reader
    done = []
    ctl.cfg["crop_sheet"] = True
    ctl.select(2)
    monkeypatch.setattr(ctl, "reread", lambda n: done.append(("read", n)))
    monkeypatch.setattr(ctl, "recrop", lambda n, whole_file: done.append(("crop", n, whole_file)))
    monkeypatch.setattr("pageturner.ui.widgets.page_menu.split", lambda _ctl, n, _parent: done.append(("split", n)))
    for a in entries(rev).values():
        if a.text() != "Discard page":
            a.trigger()
    assert sorted(done) == [("crop", 2, True), ("read", 2), ("split", 2)]
    entries(rev)["Discard page"].trigger()
    assert 2 not in ctl.pages and 1 in ctl.pages


def test_a_split_page_can_be_made_one_again(reader, monkeypatch):
    app, ctl, win, rev = reader
    ctl.pages[1]["halves"] = [1, 2]
    joined = []
    monkeypatch.setattr(ctl, "join_page", joined.append)
    there = entries(rev)
    assert "Split into two pages" not in there
    there["Make it one page again"].trigger()
    assert joined == [1]


def test_it_is_off_while_the_corners_are_set_and_without_a_page(reader):
    app, ctl, win, rev = reader
    assert rev.more.isEnabled()
    rev.start_crop()
    assert not rev.more.isEnabled()
    rev.cancel_crop()
    assert rev.more.isEnabled()
    ctl.set_book("EMPTY")
    ctl._pump()
    assert not rev.more.isEnabled() and entries(rev) == {}


def test_in_the_pop_up_a_page_of_another_piece_cannot_be_discarded(window):
    app, ctl, win = window
    from test_page_popup import maybe
    maybe(ctl, "OTHER", 1, "OTHER_0001.jpg")                 # the open piece has a page 1 too
    win.open_page([("OTHER", 1), ("BOOK", 2)], 0)
    v = win.page_dlg.reader
    assert not v.more.isEnabled() and entries(v) == {}
    v.step(1)
    assert v.more.isEnabled()
    entries(v)["Discard page"].trigger()
    assert 2 not in ctl.pages and 1 in ctl.pages
    assert not win.page_dlg.isVisible()                      # Undo is in the main window


def test_the_row_has_room_for_it(reader):
    app, ctl, win, rev = reader
    for w in (1280, 1100):
        win.resize(w, 720)
        for _ in range(5):
            app.processEvents()
        assert rev.more.geometry().right() <= rev.page.width() and rev.more.isVisible()
        assert rev.more.geometry().left() >= rev.tools[-1].geometry().right()


def test_the_small_picture_has_the_same(reader, monkeypatch):
    app, ctl, win, rev = reader
    seen = []

    class Shown(QMenu):
        def exec(self, *_a):
            seen.extend(a.text().rstrip("\u2026") for a in self.actions())
    monkeypatch.setattr(filmstrip, "QMenu", Shown)
    grid = rev.grid
    grid._menu(grid.visualRect(grid.model_.index(0)).center())
    assert set(entries(rev)) <= set(seen)
