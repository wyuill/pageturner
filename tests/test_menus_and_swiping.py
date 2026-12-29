"""The "..." menus, the search box called up in Capture, and scrolling with a finger."""
import time

import pytest
from PySide6.QtCore import QPoint, QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractScrollArea, QCheckBox, QLabel, QScroller, QToolButton


def words(menu):
    return [a.text().split("\t")[0] for a in menu.actions() if a.text()]


def text(*lines):
    return {"lines": [{"text": t, "conf": 0.95, "box": [0.1, 0.1 + 0.05 * i, 0.9, 0.14 + 0.05 * i]} for i, t in enumerate(lines)], "rv": 2, "readable": 0.95}


def test_the_settings_menu_is_short_and_nothing_is_lost(window):
    _app, ctl, win = window
    cog = next(b for b in win.findChildren(QToolButton) if b.toolTip() == "Settings and tools").menu()
    assert words(cog) == ["Settings\u2026", "Word list and file list\u2026", "This piece\u2026", "Open the piece's folder", "Crop and read again\u2026", "Before you leave\u2026"]
    cap, review = win.workspace("Capture"), win.workspace("Review")
    assert {"Add photos from this computer\u2026", "Copy photos not saved yet"} <= set(words(cap.actions.more.menu()))
    assert not [w for w in words(cap.actions.more.menu()) if "Rotate" in w or "Discard" in w]       # they have buttons and keys
    assert {"Split pages that look like two\u2026", "Read text on unread pages"} == set(words(review.all_more.menu()))
    ctl.set_book("EMPTY")                                    # photos can be added to a piece without pages
    ctl._pump()
    cap.actions.more.menu().aboutToShow.emit()
    state = {a.text(): a.isEnabled() for a in cap.actions.more.menu().actions()}
    assert cap.actions.more.isEnabled() and state["Add photos from this computer\u2026"] and not state["Read the text again"]
    ctl.set_book("BOOK")
    ctl._pump()
    review.all_more.menu().aboutToShow.emit()
    assert review.read_all.isEnabled() and not review.split_all.isEnabled()            # none looks like two


def test_search_choices_are_in_a_menu_on_the_same_row(window):
    _app, ctl, win = window
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], text("Sergeant Smith"))
    ctl.hub.add("BOOK", 2, ctl.pages[2]["path"], text("Mrs Smyth"))
    ctl.hub.flush()
    win.show_workspace(1)
    ctl.select(1)
    find = win.workspace("Review").find
    find.focus()
    _app.processEvents()
    assert find.q.placeholderText() == "Find in this piece\u2026" and find.height() < 60
    find.similar.setChecked(True)
    find.q.setText("Smith")
    find.search()
    assert [h["n"] for h in find.hits] == [1, 2]
    find.similar.trigger()
    assert [h["n"] for h in find.hits] == [1] and "exactly" in find.q.placeholderText()
    find.similar.trigger()
    find.where["page"].trigger()
    assert find.scope == "page" and [h["n"] for h in find.hits] == [1] and "this page" in find.q.placeholderText()


def test_searching_in_capture(window):
    app, ctl, win = window
    cap = win.workspace("Capture")
    ctl.hub.add("BOOK", 2, ctl.pages[2]["path"], text("nothing", "Captain Rowe"))
    ctl.hub.flush()
    ctl.select(1)
    win._find()                                            # Ctrl+F
    assert cap.finder.isVisible() and win.current == 0
    cap.finder.find.q.setText("Rowe")
    cap.finder.find.search()
    app.processEvents()
    assert ctl.sel == 2 and cap.text.search                # it goes to the page and marks the word
    cap.finder.close()
    cap.finder.find.q.clear()
    cap.finder.find.search()
    assert not cap.text.search
    more = cap.text.more_btn
    assert all(a.isEnabled() for a in more.menu().actions()) and words(more.menu()) == ["Correct the text\u2026", "Copy the text", "Copy a citation", "Notes and tags\u2026", "Word list\u2026"]
    cap.text.copy()
    assert "Captain Rowe" in app.clipboard().text()
    cap._open_notes()
    assert win.page_dlg.isVisible() and win.page_dlg.tabs.currentIndex() == 1
    win.page_dlg.close()


def test_the_lists_can_be_added_from_where_they_are_used(window, monkeypatch):
    app, ctl, win = window
    from PySide6.QtWidgets import QMenu
    from pageturner.ui import main_window
    from pageturner.ui.settings_dialog import LISTS, SettingsDialog
    asked = []
    monkeypatch.setattr(main_window, "SettingsDialog", lambda _c, _w, at: type("S", (), {"exec": lambda _s: asked.append(at)})())
    cap = win.workspace("Capture")
    ctl.set_book("EMPTY")                                    # no page, so no text: the word list can still be chosen
    ctl._pump()
    state = {a.text(): a.isEnabled() for a in cap.text.more_btn.menu().actions()}
    assert state["Word list\u2026"] and not state["Copy the text"]
    next(a for a in cap.text.more_btn.menu().actions() if a.text() == "Word list\u2026").trigger()
    next(l for l in cap.check.findChildren(QLabel) if "'lists'" in l.text()).linkActivated.emit("lists")
    win.book.showPopup()                                     # nothing to pick from: it says how to get a list
    app.processEvents()
    m = next(m for m in win.book.findChildren(QMenu) if m.isVisible() and "file list" in "".join(words(m)))
    m.actions()[0].trigger()
    m.close()
    assert asked == [LISTS] * 3
    win.open_settings()                                      # an error after it is closed is only seen when called like this
    assert asked[3:] == [""]
    ctl.files = [{"rank": 1, "ref": "ABC 1", "title": "One"}]
    win._fill_books()
    win.book.showPopup()
    app.processEvents()
    assert win.book.view().isVisible() and win.book.count() == 1
    win.book.hidePopup()

    s = SettingsDialog(ctl, win, LISTS)
    s.show()
    for _ in range(3):
        app.processEvents()
    assert s.nav.currentItem().text() == LISTS and s.area.verticalScrollBar().value() > 0 and s.files.visibleRegion().boundingRect().height()
    s.reject()


def test_the_getting_started_card_fills_its_panel(window):
    app, ctl, win = window
    page, check = win.workspace("Capture").page, win.workspace("Capture").check

    def under():
        app.processEvents()
        return page.height() - page.body.geometry().bottom()
    assert page.status.isVisible() and page.checks.isVisible() and under() > 40          # a page, and what was found about it
    ctl.set_book("EMPTY")
    ctl._pump()
    assert check.isVisible() and under() < 20 and check.height() == page.body.height()
    ctl.set_book("BOOK")
    ctl._pump()
    app.processEvents()
    assert not check.isVisible() and page.status.isVisible() and page.checks.isVisible()


def test_the_logo_while_it_opens(window):
    from pageturner.ui.splash import Splash
    app, _ctl, _win = window
    splash, t = Splash(), time.time()
    splash.show()
    app.processEvents()
    assert splash.isVisible() and not splash.pixmap().isNull() and time.time() - t < 0.5        # it must not be what is waited for
    splash.close()


def test_the_activity_list_can_be_made_taller(window):
    app, _ctl, win = window
    side = win.workspace("Capture").side
    side.setSizes([10, 1000])
    app.processEvents()
    assert side.sizes()[1] > side.sizes()[0] * 1.8
    side.setSizes([1000, 10])
    app.processEvents()
    assert side.sizes()[0] > side.sizes()[1] * 1.8


def test_the_guides_are_links_and_do_not_open_by_themselves(window, monkeypatch):
    import app as start
    _app, _ctl, win = window
    asked = []
    monkeypatch.setattr("pageturner.ui.main_window.Guide", lambda which, _parent: type("G", (), {"exec": lambda _s: asked.append(which)})())
    links = next(l for l in win.workspace("Capture").check.findChildren(QLabel) if "href" in l.text())
    for which in ("photos", "app"):
        links.linkActivated.emit(which)
    assert asked == ["photos", "app"]
    assert "guide" not in open(start.__file__, encoding="utf-8").read().lower()


# ---------------------------------------------------------------- a finger
@pytest.fixture
def finger(window):
    from pageturner.ui.touch_scroll import TouchScroll
    app, ctl, win = window
    touch = TouchScroll(app)
    for area in win.findChildren(QAbstractScrollArea):       # they were shown before it was there
        touch.add(area)
    dev = QTest.createTouchDevice()

    def wait(n=4):
        for _ in range(n):
            app.processEvents()
            time.sleep(0.016)

    def at(top, points):
        QTest.touchEvent(top, dev).press(0, points[0], top).commit()
        wait(1)
        for p in points[1:]:
            QTest.touchEvent(top, dev).move(0, p, top).commit()
            wait(1)
        QTest.touchEvent(top, dev).release(0, points[-1], top).commit()
        end = time.time() + 5
        while any(s.state() != QScroller.State.Inactive for s in QScroller.activeScrollers()) and time.time() < end:
            wait(2)                                         # it rolls on for a moment
        wait()
    yield app, ctl, win, at, wait
    app.removeEventFilter(touch)


def test_a_swipe_scrolls_and_presses_nothing(finger):
    _app, ctl, win, at, wait = finger
    from pageturner.ui.settings_dialog import SettingsDialog
    s = SettingsDialog(ctl, win)
    s.show()
    s.activateWindow()
    wait(10)
    bar, box = s.area.verticalScrollBar(), next(b for b in s.findChildren(QCheckBox) if b.isVisible())
    was, p = box.isChecked(), box.mapTo(s, QPoint(10, box.height() // 2))
    at(s, [p - QPoint(0, 14 * k) for k in range(12)])
    assert bar.value() > 60 and box.isChecked() == was
    bar.setValue(0)
    wait(10)
    at(s, [p])                                             # a tap still presses it
    assert box.isChecked() != was
    QTest.wheelEvent(s.windowHandle(), QPointF(box.mapTo(s, QPoint(200, 5))), QPoint(0, -120))
    wait()
    assert bar.value() > 0
    s.reject()


def test_a_swipe_in_the_activity_list_opens_no_page(finger):
    _app, _ctl, win, at, wait = finger
    log, opened = win.workspace("Capture").log, []
    for i in range(40):
        log.add(f"Page {i + 1} saved.")
    log.page_clicked.connect(opened.append)
    win.activateWindow()
    wait(10)
    vp, bar = log.list.viewport(), log.list.verticalScrollBar()
    bar.setValue(bar.maximum() // 2)
    was, p = bar.value(), vp.mapTo(win, QPoint(vp.width() // 2, vp.height() - 6))
    at(win, [p - QPoint(0, (vp.height() - 12) * k // 10) for k in range(11)])
    assert bar.value() > was + 20 and not opened
    at(win, [vp.mapTo(win, QPoint(90, 20))])
    assert len(opened) == 1


def test_the_search_bar_comes_and_goes(window):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    app, ctl, win = window
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], text("Sergeant Smith"))
    win.show_workspace(1)
    ctl.select(1)
    r = win.workspace("Review")
    app.processEvents()
    button = r.text.corner.buttons[r.text.browser]
    assert not r.find.isVisible() and button.isVisible()
    button.click()
    app.processEvents()
    assert r.find.isVisible() and not button.isVisible()
    r.find.q.setText("Smith")
    r.find.search()
    assert r.text.search
    QTest.keyClick(r.find.q, Qt.Key.Key_Escape)
    app.processEvents()
    assert not r.find.isVisible() and button.isVisible() and not r.text.search        # what was found goes with it
    r.tabs.setCurrentIndex(1)
    win._find()                                                           # Ctrl+F
    assert r.tabs.currentIndex() == 0 and r.find.isVisible()
    note = r.notes.note_box
    r.tabs.setCurrentIndex(1)
    app.processEvents()
    assert not any(b.isVisible() for b in note.corner.bar.findChildren(type(button)))
    note.corner.buttons[note.edit].click()
    app.processEvents()
    assert note.corner.bar.isVisible() and not note.corner.buttons[note.edit].isVisible()


def test_the_text_in_review_can_have_nearly_all_of_the_height(window):
    app, ctl, win = window
    win.show_workspace(1)
    app.processEvents()
    parts = win.workspace("Review").grid.parentWidget().parentWidget()
    parts.setSizes([1, 2000])
    app.processEvents()
    assert parts.sizes()[1] > 3 * parts.sizes()[0]
