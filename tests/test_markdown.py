"""Markdown in notes: what is meant as Markdown is formatted, and nothing else that was typed disappears or changes."""
import random
import re

import pytest

from pageturner import mdtext

pytest.importorskip("PySide6.QtWidgets")


def shown(text, only_words=False):
    """What is read on the screen, one string per line, with the number or bullet of a list."""
    from PySide6.QtGui import QTextDocument
    from pageturner.ui.widgets.markdown import set_markdown
    d = QTextDocument()
    set_markdown(d, text, only_words)
    out, b = [], d.begin()
    while b.isValid():
        mark = b.textList().itemText(b) if b.textList() else ""
        mark = mark + " " if re.match(r"\d", mark) else "* " if mark else ""
        out += [(mark if not k else "") + t for k, t in enumerate(b.text().replace("\u00a0", " ").split("\u2028"))]
        b = b.next()
    return [t for t in out if t.strip()]


SAME = [                                                  # shown just as typed, line for line
    "Arrived 12 Mar\nLeft 14 Mar\nIll 15 Mar",
    "[1]: WO169/123\n[Smith]: see_other",
    "12. Allen\n14. Brown",
    "19. 4. 44 patrol\n1. 4. 44 patrol",
    "1944. began\n1945. ended",
    "5*6*7 and WO_170_12_3",
    "~1944 to ~1945 ~x~",
    "C:\\new\\*.jpg and \\\\server\\_share",
    "[sic](?) and [see](p. 4)",
    "A &amp; B &copy; <b>not bold</b> <unknown> 5 < 6",
    "# \n#5 Platoon\n#",
    "Smith\n-\nJones\n==",
    "Pte ____ and ____ (____)",
    "Smith* and Jones*",
    "2) second only",
    "Total | 5 | 6",
    "```",
    "1) a\n3) b",
    "* = wounded\n+ = killed\n- = missing",
    "Pte Smith(*), Pte Jones(*) and *.* or _?_ (_) ** x",
    "> 100 men killed\n>5 officers",
    "+ 2 officers, 30 OR",
    "# 4 Commando landed",
    "Name\n_____\nRank ____",
    "see https://example.com/a_b_c*d and _",
]


@pytest.mark.parametrize("text", SAME)
@pytest.mark.parametrize("only_words", [False, True])
def test_what_only_looks_like_markdown_is_left_alone(text, only_words):
    assert shown(text, only_words) == [t.rstrip() for t in text.split("\n")]


def test_bold_and_italics_in_all_the_usual_places():
    text = "**Smith** (*perhaps*) \u201c*him*\u201d, _so_; ***both*** and **bold with *it* in**. *[link](https://x.y/a_b)* **5 June**"
    assert shown(text) == ["Smith (perhaps) \u201chim\u201d, so; both and bold with it in. link 5 June"] == shown(text, True)
    assert shown("## 1944\n> said *he*") == ["1944", "said he"]


def test_a_click_puts_the_cursor_where_it_was():
    from pageturner.ui.widgets.markdown import same_place
    typed = "\n\n".join(f"**Para {i}** same words, *then* [link](https://example.com/{i}) end" for i in range(40))
    views = "\n".join(f"Para {i} same words, then link end" for i in range(40))
    for i in (0, 3, 27):
        at = same_place(views, views.index(f"Para {i} "), typed)
        assert typed[at:].startswith(f"Para {i}**")
        at = same_place(views, views.index(f"Para {i} ") + len(f"Para {i} same wo"), typed)
        assert typed[at:].startswith("rds, *then*") and typed[:at].count("\n\n") == i
    assert same_place("abc", 3, "**abc**") == 7 and same_place("", 0, "") == 0


def test_a_line_of_dashes_makes_no_heading_and_hides_nothing():
    from PySide6.QtGui import QTextDocument
    from pageturner.ui.widgets.markdown import set_markdown
    d = QTextDocument()
    set_markdown(d, "---\nCapt Smith\n-----\nborn 1910\n===")
    assert [t for t in d.toPlainText().split("\n") if t.strip()] == ["Capt Smith", "born 1910", "==="]
    b = d.begin()
    while b.isValid():
        assert not b.blockFormat().headingLevel()
        b = b.next()


def test_lists_keep_their_numbers_and_lines():
    assert shown("1. first\n   more of first\n2. second\n3. third") == ["1. first", "more of first", "2. second", "3. third"]
    assert shown("1. first\n2. second\nafterwards\n3. third") == ["1. first", "2. second", "afterwards", "3. third"]
    assert shown("- a\n  - b\n- c\nplain") == ["* a", "* b", "* c", "plain"]
    assert shown("1. a\n   - b\n2. c\n  - d\n3. e") == ["1. a", "* b", "2. c", "* d", "3. e"]
    assert shown("1. a\n\n 1. b") == ["1. a", "1. b"]
    assert shown("- [ ] look at WO 169\n- [x] ask") == ["* look at WO 169", "* ask"]
    assert shown("    set in\nnot") == ["    set in", "not"]


def test_markdown_is_formatted():
    from PySide6.QtGui import QTextDocument
    from pageturner.ui.widgets.markdown import set_markdown
    d = QTextDocument()
    set_markdown(d, "# Career\nJoined **1939**, *perhaps* [here](https://example.com)\n\n| When | Where |\n|---|---|\n| 1944 | Bari |\nafter\n> quoted\nnot quoted")
    h = d.toHtml()
    assert "<h1" in h and re.search(r"font-weight:[67]00[^>]*>1939", h) and re.search(r"font-style:italic[^>]*>perhaps", h)
    assert 'href="https://example.com"' in h and h.count("<td") == 4
    words = d.toPlainText().split("\n")
    assert "after" in words and "not quoted" in words and "# Career" not in words
    assert shown("**Smith** at [x](https://x.y)\n- not a list\n3. nor this", True) == ["Smith at x", "- not a list", "3. nor this"]


def test_a_picture_in_a_note_is_never_fetched():
    assert "<img" not in _html("![x](file:///C:/x.png) ![y](https://example.com/y.png)")


def _html(text):
    from PySide6.QtGui import QTextDocument
    from pageturner.ui.widgets.markdown import set_markdown
    d = QTextDocument()
    set_markdown(d, text)
    return d.toHtml()


def test_no_words_or_figures_ever_go_missing():
    """Notes made up of the bits that trip Markdown up: every word and figure is still there, in order, and so is every line."""
    rnd = random.Random(7)
    bits = ["Smith", "1944", "12.", "1.", "2.", "3)", "4/5/44", "-", "--", "---", "+", "*", "_", "**", "(*)", "____", "=", "===", "#", "##", "#5", "|", ">", "5*6", "a_b_c", "(?)", "[1]:",
            "[y]", "]", "[", "(", ")", "\\", "C:\\x", "&amp;", "~", ":", ";", "!", "?", "  ", "    ", "\t", "\n", "\n", "\n", "\n\n", "Bari", "\u00a3", "<b>", "</i>"]
    for _ in range(1500):
        text = "".join(rnd.choice(bits) + rnd.choice(["", " ", " "]) for _k in range(rnd.randint(1, 14)))
        for only_words in (False, True):
            got = " ".join(shown(text, only_words))
            assert re.findall(r"[^\W_]+", got) == re.findall(r"[^\W_]+", text), (text, mdtext.prepare(text), got)


def open_notes(panel):
    from PySide6.QtWidgets import QTabWidget
    w = panel
    while not isinstance(w, QTabWidget):
        w = w.parentWidget()
    w.setCurrentWidget(panel)


def test_a_note_is_formatted_until_it_is_clicked(window):
    from PySide6.QtCore import QEvent, QPoint, Qt
    from PySide6.QtGui import QFocusEvent
    from PySide6.QtTest import QTest
    app, ctl, win = window
    win.show_workspace(1)
    panel = win.workspace("Review").notes
    open_notes(panel)
    ctl.update_notes(1, note="**Smith** was here\n[site](https://example.com)")
    ctl.select(1)
    app.processEvents()
    box = panel.note_box
    assert box.currentWidget() is box.view and box.view.toPlainText().startswith("Smith was here") and panel.note.toPlainText().startswith("**Smith**")
    QTest.mouseClick(box.view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(30, 12))
    assert box.currentWidget() is box.edit and box.editing
    for reason in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason):       # its own menu, another program
        app.sendEvent(box.edit, QFocusEvent(QEvent.Type.FocusOut, reason))
        assert box.currentWidget() is box.edit
    panel.note.setPlainText("*new*")
    app.sendEvent(box.edit, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.MouseFocusReason))
    assert box.currentWidget() is box.view and box.view.toPlainText() == "new" and ctl.entry(1)["note"] == "*new*"
    app.sendEvent(box.view, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.OtherFocusReason))      # given it by the program: not to edit
    assert box.currentWidget() is box.view
    app.sendEvent(box.view, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
    assert box.currentWidget() is box.edit
    panel.note.setPlainText("")
    box.show_formatted()
    assert box.currentWidget() is box.edit                       # nothing to format: somewhere to type


def test_dragging_over_a_note_selects_and_does_not_edit(window):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from pageturner.ui.widgets.markdown import MarkdownBox
    app, _ctl, _win = window
    box = MarkdownBox()
    box.resize(300, 200)
    box.edit.setPlainText("Some words to copy from here")
    box.show()
    v = box.view.viewport()
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=QPoint(6, 12))
    QTest.mouseMove(v, QPoint(120, 12))
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=QPoint(120, 12))
    assert box.currentWidget() is box.view
    box.close()


def test_pins_are_formatted_and_as_high_as_their_text(window):
    app, ctl, win = window
    win.show_workspace(1)
    ctl.select(1)
    pin = ctl.add_pin(1, 0.5, 0.5)
    panel = win.workspace("Review").notes
    open_notes(panel)
    ctl.set_pin_note(1, pin, "short")
    panel._load()
    app.processEvents()
    low = panel.pins.sizeHintForRow(0)
    ctl.set_pin_note(1, pin, "**a much longer** note " * 12)
    panel._load()
    assert panel.pins.sizeHintForRow(0) > low * 1.8
    panel.pins.grab()
    ctl.delete_pin(1, pin)
    panel._load()
    assert panel.pins.isHidden()


def test_a_long_note_is_shown_from_its_top(window):
    from pageturner.ui.widgets.markdown import MarkdownBox
    app, _ctl, _win = window
    box = MarkdownBox()
    box.resize(300, 80)
    box.show()
    box.edit.setPlainText("\n\n".join(f"Paragraph {i}" for i in range(40)))
    app.processEvents()
    assert box.view.verticalScrollBar().maximum() > 100 and box.view.verticalScrollBar().value() == 0
    box.close()


@pytest.mark.parametrize("what, before, after", [
    ("bold", "Capt |Smith| was", "Capt |**Smith**| was"),
    ("bold", "Capt |**Smith**| was", "Capt |Smith| was"),
    ("bold", "Capt **|Smith|** was", "Capt |Smith| was"),
    ("bold", "Capt Sm||ith was", "Capt |**Smith**| was"),
    ("bold", "a || b", "a **||** b"),
    ("italic", "a |**b**| c", "a |***b***| c"),
    ("italic", "a |*b*| c", "a |b| c"),
    ("bold", "|- one \n- two|", "|- **one** \n- **two**|"),
    ("bold", "|- **one**\n- **two**|", "|- one\n- two|"),
    ("link", "see |the file| now", "see [the file](|https://|) now"),
    ("link", "see |https://a.org/b| now", "see [||](https://a.org/b) now"),
    ("heading", "one\ntw||o\nthree", "one\n# tw||o\nthree"),
    ("heading", "# tw||o", "tw||o"),
    ("heading", "4 Comm||ando", "## 4 Comm||ando"),
    ("list", "|one\n\ntwo|", "|- one\n\n- two|"),
    ("list", "|- one\n- two|", "|one\ntwo|"),
    ("numbers", "|- one\n- two|\nx", "|1. one\n2. two|\nx"),
    ("list", "||", "- ||"),
    ("list", "one\n||", "one\n- ||"),
    ("table", "one||", "one\n| |Date| | Event |\n|---|---|\n|  |  |"),
])
def test_what_the_buttons_do(what, before, after):
    def split(t):
        if what == "table" and "Date" in t:
            i = t.index("|Date|")
            return t.replace("|Date|", "Date"), i, i + 4
        i = t.index("|")
        j = t.index("|", i + 1)
        return t[:i] + t[i + 1:j] + t[j + 1:], i, j - 1
    assert mdtext.mark(*split(before), what) == split(after)


@pytest.mark.parametrize("line, more", [("- one", "- "), ("  * one", "  * "), ("- ", ""), ("1. one", "2. "), ("1. one\n2. two", "3. "), ("12. Smith", None),
                                        ("words", None), ("1. 4. 44", None), ("-5 degrees", None), ("3) x", None)])
def test_a_list_goes_on_with_enter(line, more):
    assert mdtext.next_item(line) == more


def test_the_buttons_above_a_box():
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget
    from pageturner.ui.widgets.markdown import MarkdownBox
    app = QApplication.instance() or QApplication([])
    w, box = QWidget(), MarkdownBox()
    lay = QVBoxLayout(w)
    bar = box.bar()
    lay.addWidget(bar)
    lay.addWidget(box)
    w.show()
    app.processEvents()
    buttons = {b.accessibleName().split(" (")[0]: b for b in bar.findChildren(QPushButton)}
    assert len(buttons) == 8 and len(MarkdownBox(only_words=True).bar().findChildren(QPushButton)) == 4         # with the one that puts them away
    box.edit.setPlainText("Capt Smith was here")
    box.show_formatted()
    assert box.currentWidget() is box.view
    cur = box.view.document().find("Smith")
    box.view.setTextCursor(cur)
    buttons["Bold"].click()                                               # what is selected in the formatted text
    assert box.edit.toPlainText() == "Capt **Smith** was here" and box.currentWidget() is box.edit
    box.edit.undo()
    assert box.edit.toPlainText() == "Capt Smith was here"
    QTest.keyClick(box.edit, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(box.edit, Qt.Key.Key_I, Qt.KeyboardModifier.ControlModifier)
    assert box.edit.toPlainText() == "Capt Smith was *here*"
    box.edit.setPlainText("- one")
    QTest.keyClick(box.edit, Qt.Key.Key_End, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(box.edit, Qt.Key.Key_Return)
    QTest.keyClicks(box.edit, "two")
    QTest.keyClick(box.edit, Qt.Key.Key_Return)
    QTest.keyClick(box.edit, Qt.Key.Key_Return)
    assert box.edit.toPlainText() == "- one\n- two\n"
    w.close()
