"""Words selected in the page text are marked on the photo, and the other way round."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest

from search import span_box
from test_editing_ui import TEXT, deep, lines
from ui import theme
from ui.widgets.image_view import rot_box
from ui.widgets.text_panel import places


def pick(view):
    return [b[0] for b in view.boxes if b[2] == "pick"]


def choose(text, words):
    """Select words in the text box, as with the mouse."""
    cur = text.browser.document().find(words)
    assert cur.hasSelection()
    text.browser.setTextCursor(cur)


def spot(view, x, y):
    r = view._img_rect()
    return QPoint(round(r.left() + x * r.width()), round(r.top() + y * r.height()))


def drag(view, a, b, key=Qt.KeyboardModifier.NoModifier):
    port = view.viewport()
    QTest.mousePress(port, Qt.MouseButton.LeftButton, key, spot(view, *a))
    QTest.mouseMove(port, spot(view, *b))
    QTest.mouseRelease(port, Qt.MouseButton.LeftButton, key, spot(view, *b))


def test_where_the_letters_of_a_line_are():
    assert places("\xa0Smith\xa0 of  Bari \u270e", "Smith of  Bari")[:7] == [0, 0, 1, 2, 3, 4, 5]
    assert places("ab c", " ab   c") == [1, 2, 3, 6, 7]                       # the box shows fewer spaces
    assert places("", "") == [0]


def test_words_selected_in_the_text_are_marked_on_the_photo(review):
    app, ctl, win, r = review
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], {"lines": lines(["Capt Smith to Bari", "Two guns"]), "readable": .9, "unread": [], "rv": 9})
    deep(ctl, "a third line")
    r.text.show("BOOK", 1)
    ls = ctl.hub.get("BOOK", 1)["ocr"]["lines"]
    choose(r.text, "to Bari")                                             # after a match, which has room around it
    assert r.text.picks() == [("ocr", 0, 11, 18)] and pick(r.page.view) == [pytest.approx(span_box(ls[0], 11, 18))]
    assert [b[1] for b in r.page.view.boxes if b[2] == "pick"] == [theme.PICK_C]
    cur = r.text.browser.textCursor()                                     # on to the next line
    cur.setPosition(r.text.browser.document().find("Two").selectionEnd(), QTextCursor.MoveMode.KeepAnchor)
    r.text.browser.setTextCursor(cur)
    assert r.text.picks() == [("ocr", 0, 11, 18), ("ocr", 1, 0, 3)] and len(pick(r.page.view)) == 2
    choose(r.text, "third")
    assert r.text.picks() == [("deep", 0, 2, 7)] and len(pick(r.page.view)) == 1
    choose(r.text, "slower reader")                                       # not text of the page
    assert not r.text.picks() and not pick(r.page.view)


def test_the_selection_stays_when_the_page_is_drawn_again_and_goes_with_it(review):
    app, ctl, win, r = review
    choose(r.text, "guns")
    was = pick(r.page.view)
    r.text.focus_hit(-1)
    r.text.show("BOOK", 1)
    r.page.show_page(1)
    ctl.cycle_highlight()
    assert r.text.selected_word() == "guns" and pick(r.page.view) == was and len(was) == 1
    ctl.select(2)
    app.processEvents()
    assert not r.text.picks() and not pick(r.page.view)


@pytest.mark.parametrize("rot", ["none", "cw", "ccw", "180"])
def test_clicking_a_line_on_the_photo_selects_it(review, rot):
    app, ctl, win, r = review
    ctl.pages[1]["rotation"] = rot
    r.page.show_page(1)
    app.processEvents()
    v, ls = r.page.view, ctl.hub.get("BOOK", 1)["ocr"]["lines"]
    x0, y0, x1, y1 = rot_box(ls[1]["box"], rot)
    QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(v, (x0 + x1) / 2, (y0 + y1) / 2))
    assert r.text.picks() == [("ocr", 1, 0, len(TEXT[1]))] and pick(v) == [pytest.approx((x0, y0, x1, y1))]
    x, y = rot_box((.5, .8, .5, .8), rot)[:2]
    QTest.mouseClick(v.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(v, x, y))      # beside the text
    assert not r.text.picks() and not pick(v)


def test_dragging_over_words_on_the_photo_selects_them(review):
    app, ctl, win, r = review
    v = r.page.view

    def at(line, words):
        a = TEXT[line].index(words)
        x0, y0, x1, y1 = span_box({"text": TEXT[line], "box": lines(TEXT)[line]["box"]}, a, a + len(words))
        return (x0 + x1) / 2, (y0 + y1) / 2
    drag(v, at(1, "Wxyz"), at(1, "to"))
    assert r.text.selected_word() == "Wxyz to"
    drag(v, at(2, "Two"), at(1, "to"))                                    # backwards, over two lines
    assert r.text.selected_word() == "to Bari Two" and len(pick(v)) == 2
    v.scale(2.5, 2.5)
    v.zoomed = True
    v.setDragMode(v.DragMode.ScrollHandDrag)
    drag(v, at(1, "Wxyz"), at(1, "Bari"))                                 # zoomed in, dragging moves the photo
    assert r.text.selected_word() == "to Bari Two" and v._pick is None
    v.centerOn(v.pix.boundingRect().width() * .5, v.pix.boundingRect().height() * .17)
    drag(v, at(1, "Wxyz"), at(1, "to"), Qt.KeyboardModifier.ShiftModifier)
    assert r.text.selected_word() == "Wxyz to"


def test_the_big_view_and_capture(review):
    app, ctl, win, r = review
    win.open_page([("BOOK", 1), ("BOOK", 2)], 0)
    d = win.page_dlg
    app.processEvents()
    choose(d.text, "guns")
    assert len(pick(d.view)) == 1
    d.view.picked.emit((.3, .115), None)
    assert d.text.selected_word() == "Headquarters"
    d.step(1)
    assert not pick(d.view) and not d.text.picks()
    d.close()
    win.show_workspace(0)
    c = win.workspace("Capture")
    ctl.select(1)
    app.processEvents()
    choose(c.text, "guns")
    assert len(pick(c.page.view)) == 1
    opened = []
    c.page.view.clicked.connect(lambda: opened.append(1))
    c.page.view._press = c.page.view._pick = None
    QTest.mouseClick(c.page.view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot(c.page.view, .3, .115))
    assert opened and c.text.selected_word() == "guns"                    # there a click still opens the page
    win.page_dlg.close()
