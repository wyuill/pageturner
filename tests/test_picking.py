"""Words selected in the page text are marked on the photo, and the other way round."""
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtTest import QTest

from pageturner.search import span_box
from test_editing_ui import TEXT, deep, lines
from pageturner.ui import theme
from pageturner.ui.widgets.image_view import rot_box
from pageturner.ui.widgets.text_panel import places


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


def both_read(ctl, r):
    """Two lines both readers read, one only the fast reader could, and one only the deep reader could. The deep read's lines are spread
    evenly over its area, so their places are not those of the words."""
    fast = [{"text": t, "conf": .9, "box": b} for t, b in (("Printed at the top", [.1, .05, .5, .08]), ("Capt Smlth to Bari", [.1, .40, .5, .43]),
                                                            ("31 March 1945", [.1, .44, .3, .46]))]
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], {"lines": fast, "readable": .9, "unread": [], "rv": 9})
    read = ["Handwritten words", "Capt Smith to Bari", "31 March 1945"]
    ctl.hub.add_deep("BOOK", 1, {"engine": "x", "v": 9, "rotation": "none", "seconds": 1, "chunks": [{"band": [.05, .2, .95, .5], "text": "\n".join(read), "seconds": 1}],
                                 "lines": [{"text": t, "box": [.05, .2 + .1 * i, .95, .3 + .1 * i], "chunk": 0, "sure": .99} for i, t in enumerate(read)]})
    r.text.show("BOOK", 1)
    r.page.show_page(1)
    return fast


def test_the_deep_read_is_selected_where_there_is_one(review):
    app, ctl, win, r = review
    fast = both_read(ctl, r)
    r.text.pick_at((.3, .415), None, "none")                              # where the deep read's own place would be its third line
    assert r.text.picks() == [("deep", 1, 0, 18)] and pick(r.page.view) == [pytest.approx(fast[1]["box"])]
    r.text.pick_at((.3, .06), None, "none")                               # not deep read
    assert r.text.picks() == [("ocr", 0, 0, 18)]
    r.text.pick_at((.3, .25), None, "none")                               # only the deep reader could read this
    assert r.text.picks() == [("deep", 0, 0, 17)] and pick(r.page.view) == [pytest.approx([.05, .2, .95, .3])]
    assert r.text.selected_word() == "Handwritten words"                  # without the sign in front of it
    r.text.pick_at((.25, .415), (.29, .45), "none")                       # over words, on to the next line
    assert r.text.selected_word() == "Smith to Bari 31 March 1945"
    r.text.pick_at((.29, .45), (.25, .415), "none")                       # and backwards
    assert r.text.selected_word() == "Smith to Bari 31 March 1945"
    r.text.pick_at((.47, .06), (.25, .415), "none")                        # from what only the fast reader read into the deep read
    assert r.text.selected_word() == "top Handwritten words Capt Smith"
    choose(r.text, "Smith")                                               # marked where the word is
    assert r.text.picks() == [("deep", 1, 5, 10)] and pick(r.page.view) == [pytest.approx(span_box(fast[1], 5, 10))]


def test_the_deep_read_is_in_place_of_the_fast_read(review):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QHelpEvent
    from pageturner.ui.widgets.text_panel import QToolTip, plain_text
    app, ctl, win, r = review
    both_read(ctl, r)
    said = r.text.browser.toPlainText().replace("\xa0", " ").replace("  ", " ")                # there is room around a match
    assert said.startswith("Printed at the top\n\u25c6 Handwritten words\nCapt Smith to Bari\n31 March 1945\n") and "Smlth" not in said
    assert "Capt Smlth to Bari" in r.text._fast_tip(1) and "Capt Smlth to Bari" in r.text._fast_tip(0)
    port, at = r.text.browser.viewport(), r.text.browser.cursorRect(r.text.browser.document().find("Handwritten")).center()
    app.sendEvent(port, QHelpEvent(QEvent.Type.ToolTip, at, port.mapToGlobal(at)))
    assert "Capt Smlth to Bari" in QToolTip.text()
    assert "Smlth" not in plain_text(ctl.hub.get("BOOK", 1))
    r.find.q.setText("Smlth")                                             # what is looked for is shown all the same
    r.find.search()
    app.processEvents()
    assert "[Capt Smlth to Bari]" in r.text.browser.toPlainText()
    assert [(h["source"], h["line"]) for h in ctl.find("Bari", "BOOK", 1)] == [("deep", 1), ("ocr", 1)]


def test_a_match_the_deep_read_missed_is_still_shown(review):
    from pageturner.ui.widgets.text_panel import plain_text
    app, ctl, win, r = review
    fast = both_read(ctl, r)
    fast[1]["text"] = "Capt Smith to Bari"                                # Smith is on the word list
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], {"lines": fast, "readable": .9, "unread": [], "rv": 9})
    chunk = {"band": [.05, .2, .95, .5], "text": "x", "seconds": 1}
    say = lambda t: ctl.hub.add_deep("BOOK", 1, {"engine": "x", "v": 9, "rotation": "none", "seconds": 1, "chunks": [chunk],
                                                 "lines": [{"text": t, "box": [.05, .2, .95, .5], "chunk": 0, "sure": .99}]})
    say("Capt Jones to Bari")
    r.text.show("BOOK", 1)
    assert "\u25c6 Capt Jones to Bari\n[\xa0" not in r.text.browser.toPlainText() and "[Capt" in r.text.browser.toPlainText()
    assert "[Capt Smith to Bari]" in plain_text(ctl.hub.get("BOOK", 1)) and [len(g["idx"]) for g in r.text.groups] == [1]
    say("Capt Smith to Bari")
    r.text.show("BOOK", 1)
    assert "[" not in plain_text(ctl.hub.get("BOOK", 1)) and [len(g["idx"]) for g in r.text.groups] == [1]        # counted once


def test_the_page_in_order():
    from pageturner.deep_read import in_place
    line = lambda y, x=.5: {"text": "words", "box": [x - .1, y, x + .1, y + .02]}
    ocr = {"rotation": "none", "lines": [line(.1), line(.3), line(.32), line(.6)]}
    deep = {"chunks": [{"band": [.2, .28, .8, .35]}, {"band": [.2, .45, .8, .5]}, {"band": [.2, .8, .8, .9]}, {"band": [.2, .59, .8, .65]}],
            "lines": [{"text": t, "box": [0, 0, 1, 1], "chunk": k} for t, k in (("a", 0), ("b", 0), ("c", 1), ("d", 2))]}
    assert in_place(ocr, deep) == [("ocr", [0]), ("deep", [0, 1]), ("under", [1, 2]), ("deep", [2]), ("ocr", [3]), ("deep", [3])]     # nothing was read in the last area
    assert in_place(ocr, None) == [("ocr", [0, 1, 2, 3])] and in_place({"lines": []}, None) == []
    from pageturner.ocr import _unrotate
    turned = {"rotation": "cw", "lines": [{**l, "box": list(_unrotate(*l["box"], "cw"))} for l in ocr["lines"]]}
    assert in_place(turned, deep) == in_place(ocr, deep)


@pytest.mark.parametrize("sideways", [False, True])
def test_which_lines_both_readers_read(sideways):
    from pageturner.search import place_of, same_lines
    turn = (lambda b: [b[1], b[0], b[3], b[2]]) if sideways else list
    fast = [{"text": t, "box": turn(b)} for t, b in (("26 Jan", [.1, .22, .2, .24]), ("Two NCOs to BARl", [.25, .22, .5, .24]), ("7", [.1, .3, .12, .32]))]
    deep = [{"text": "26 Jan Two NCOs to BARI", "box": turn([.05, .2, .9, .3])}, {"text": "nothing like it", "box": turn([.05, .3, .9, .4])},
            {"text": "added by you", "box": [0, 0, 0, 0]}]
    same = same_lines(fast, deep, [("deep", [0, 1, 2]), ("under", [0, 1, 2])])
    assert same == {0: 0, 1: 0}
    assert place_of(fast, deep, same, 0) == turn([.1, .22, .5, .24]) and place_of(fast, deep, same, 1) == deep[1]["box"]
    assert place_of(fast, deep, {0: 0}, 0) == turn([.05, .22, .9, .24])   # it saw only the beginning of the line
