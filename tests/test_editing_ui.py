"""Correcting a page's text in the real window, offscreen: the button, the right-click, undo, putting back, and leaving the page."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest                                     # noqa: E402
from PySide6.QtCore import QPoint, Qt             # noqa: E402
from PySide6.QtTest import QTest                  # noqa: E402

from test_ui import window                        # noqa: E402,F401

TEXT = ["Headquarters", "Capt Wxyz to Bari", "Two guns recieved"]


def lines(texts, y=0.1):
    return [{"text": t, "box": [0.1, y + 0.05 * i, 0.9, y + 0.03 + 0.05 * i], "conf": 0.9} for i, t in enumerate(texts)]


@pytest.fixture
def review(window):                               # noqa: F811
    from wordlist import word_term
    app, ctl, win = window
    ctl.hub.terms = [word_term("Smith")]
    for n in (1, 2):
        ctl.hub.add("BOOK", n, ctl.pages[n]["path"], {"lines": lines(TEXT), "readable": 0.9, "words": 9, "unread": [], "rv": 9})
    win.show_workspace(1)
    ctl.select(1)
    app.processEvents()
    return app, ctl, win, win.workspace("Review")


def shown(ctl, n=1, reader="ocr"):
    return [l["text"] for l in ctl.hub.get("BOOK", n)[reader]["lines"]]


def deep(ctl, *texts, sure=0.9):
    ctl.hub.add_deep("BOOK", 1, {"engine": "x", "v": 2, "seconds": 1, "chunks": [{"band": [0, 0.5, 1, 0.7], "text": "\n".join(texts), "seconds": 1, "sure": sure}],
                                 "lines": [{**l, "chunk": 0, "sure": sure} for l in lines(texts, 0.5)]})


def test_correct_save_undo(review):
    app, ctl, _win, r = review
    said = []
    ctl.toast.connect(lambda msg, undo: said.append((msg, undo)))
    r.text.edit_btn.click()
    editor = r.text.editor
    assert r.text.editing and not r.find.isVisible() and editor.edits["ocr"].toPlainText().split("\n") == TEXT
    editor.edits["ocr"].setPlainText("Headquarters\nCapt Smith to Bari")
    QTest.keyClick(editor.edits["ocr"], Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    app.processEvents()
    assert not r.text.editing and r.find.isVisible()
    assert shown(ctl) == ["Headquarters", "Capt Smith to Bari"]
    assert [h["term"] for h in ctl.hub.get("BOOK", 1)["match"]["hits"]] == ["Smith"]           # matched again
    assert "Capt Smith to Bari" in " ".join(r.text.browser.toPlainText().split())
    assert len(ctl.find("Smith", "BOOK")) == 1 and not ctl.find("guns", "BOOK", 1)             # and found, or no longer
    msg, undo = said[-1]
    assert "corrected" in msg
    undo()
    assert shown(ctl) == TEXT and not ctl.find("Smith", "BOOK")


def test_put_back_and_cancel(review, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    _app, ctl, _win, r = review
    assert ctl.correct_text("BOOK", 1, {"ocr": ["Other"]})
    r.text.edit()
    r.text.editor.put_back()
    assert r.text.editor.edits["ocr"].toPlainText().split("\n") == TEXT
    assert r.text.editor.save() and shown(ctl) == TEXT and ctl.notes.text_fixes("BOOK", ctl.uid(1)) == {}
    r.text.edit()
    r.text.editor.edits["ocr"].setPlainText("typed by mistake")
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Cancel)
    QTest.keyClick(r.text.editor.edits["ocr"], Qt.Key.Key_Escape)
    assert r.text.editing                                                                     # said no: carry on
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_k: QMessageBox.StandardButton.Discard)
    QTest.keyClick(r.text.editor.edits["ocr"], Qt.Key.Key_Escape)
    assert not r.text.editing and shown(ctl) == TEXT


@pytest.mark.parametrize("leave", ["another page", "another tab", "closing"])
def test_what_was_typed_is_kept_on_leaving(review, leave):
    _app, ctl, win, r = review
    r.text.edit()
    r.text.editor.edits["ocr"].setPlainText("Headquarters")
    {"another page": lambda: ctl.select(2), "another tab": lambda: win.show_workspace(2), "closing": win.close}[leave]()
    assert not r.text.editing and shown(ctl) == ["Headquarters"] and shown(ctl, 2) == TEXT


def test_the_line_under_the_mouse(review, monkeypatch):
    """Right-click, then "Remove this line" or "Correct this line"."""
    app, ctl, _win, r = review
    b = r.text.browser

    def at(text):
        cur = b.document().find(text)
        assert not cur.isNull()
        return b.cursorRect(cur).center() - QPoint(3, 0)
    assert r.text._line_at(at("guns")) == ("ocr", 2) and r.text._line_at(at("Headquarters")) == ("ocr", 0)
    assert b.toPlainText().split("\n")[:3] == TEXT                                            # nothing invisible in what you copy
    ctl.correct_text("BOOK", 1, {"ocr": ["Smith was here", "Lt Smith too", *TEXT]})               # lines with a match, also as the first word
    app.processEvents()
    assert r.text._line_at(at("was here")) == ("ocr", 0) and r.text._line_at(at("too")) == ("ocr", 1)
    ctl.as_it_was_read("BOOK", 1)
    app.processEvents()
    chosen = []
    monkeypatch.setattr(r.text, "_popup", lambda menu, _at: next(a for a in menu.actions() if a.text().startswith(chosen[-1])).trigger())
    chosen.append("Remove this line")
    r.text._menu(at("guns"))
    app.processEvents()
    assert shown(ctl) == TEXT[:2]
    chosen.append("Correct this line")
    r.text._menu(at("Wxyz"))
    assert r.text.editing and r.text.editor.edits["ocr"].textCursor().blockNumber() == 1
    QTest.qWait(120)
    assert r.page.line == pytest.approx([0.1, 0.15, 0.9, 0.18])                               # outlined on the photo
    r.text.editor.cancel()


def test_made_up_lines_are_shown_and_put_back_on_request(review):
    app, ctl, _win, r = review
    deep(ctl, "Capt Smith", "born 2008", sure=0.2)
    r.text.show("BOOK", 1)
    assert shown(ctl, reader="deep") == [] and "Left out: 2 lines" in r.text.browser.toPlainText()
    from PySide6.QtCore import QUrl
    r.text._link(QUrl("guess:show"))
    assert "born 2008" in r.text.browser.toPlainText()
    r.text._link(QUrl("guess:0"))
    app.processEvents()
    assert shown(ctl, reader="deep") == ["Capt Smith"] and "Left out: 1 line " in r.text.browser.toPlainText()


def test_remove_all_of_the_deep_read(review):
    _app, ctl, _win, r = review
    deep(ctl, "Capt Smith", "to Bari")
    r.text.edit("deep", 1)
    assert r.text.editor.edits["deep"].textCursor().blockNumber() == 1
    r.text.editor._replace("deep", [])
    assert r.text.editor.save() and shown(ctl, reader="deep") == [] and shown(ctl) == TEXT


def test_in_capture_it_opens_the_big_viewer(review):
    app, ctl, win, _r = review
    win.show_workspace(0)
    cap = win.workspace("Capture").text
    cap.show("BOOK", 1)
    cap.edit_btn.click()
    d = win.page_dlg
    assert d.isVisible() and d.text.editing and not cap.editing and not cap.edit_btn.isChecked()
    d.text.editor.edits["ocr"].setPlainText("Headquarters")
    d.close()                                                                                  # kept, as when leaving a page
    app.processEvents()
    assert shown(ctl) == ["Headquarters"]


def test_corrections_follow_a_discarded_page_back(review):
    _app, ctl, _win, _r = review
    said = []
    ctl.correct_text("BOOK", 1, {"ocr": ["Capt Smith"]})
    ctl.toast.connect(lambda msg, undo: said.append(undo))
    ctl.discard(1)
    assert ctl.hub.get("BOOK", 1) is None
    said[-1]()
    fixes = ctl.notes.text_fixes("BOOK", ctl.uid(1))
    assert [f["now"] for f in fixes["ocr"]].count(["Capt Smith"]) == 1


def test_text_read_from_a_photo_that_has_gone_is_not_used(review):
    from pathlib import Path
    _app, ctl, _win, _r = review
    path = ctl.pages[2]["path"]
    ctl.photo_read[("BOOK", 2)] = ctl._taken(path)
    ctl.hub.discard("BOOK", 2)
    gone = Path(path)
    gone.rename(gone.with_suffix(".away"))
    ctl._on_ocr(("BOOK", 2, path), {"lines": lines(TEXT), "readable": 1}, None)
    assert ctl.hub.get("BOOK", 2) is None


def test_one_event_that_fails_does_not_hold_up_the_rest(review, monkeypatch, caplog):
    _app, ctl, _win, _r = review
    seen, real = [], ctl._event
    monkeypatch.setattr(ctl, "_event", lambda e: 1 / 0 if e["type"] == "odd" else (seen.append(e["type"]), real(e))[1])
    ctl.ev.put({"type": "odd"})
    ctl.ev.put({"type": "info", "text": "after", "level": "info"})
    ctl._pump()
    assert "info" in seen and "ZeroDivisionError" in caplog.text


def test_where_the_keyboard_is(review):
    from ui.key_focus import KeyFocus
    app, _ctl, _win, r = review
    by_key = [True]
    k = KeyFocus(app, lambda: by_key[0])
    try:
        for b, key in ((r.text.edit_btn, True), (r.text.copy_btn, False)):
            by_key[0] = key
            b.setFocus()
            app.processEvents()
            assert (k.ring is not None) == (b.hasFocus() and key)
        by_key[0] = True
        r.text.edit_btn.setFocus()
        assert k.ring.geometry() == r.text.edit_btn.rect() and not r.text.edit_btn.grab().isNull()
    finally:
        app.focusChanged.disconnect(k._changed)
        k._clear()


def test_nothing_is_cut_off_at_1366(review):
    app, ctl, win, r = review
    win.resize(1366, 768)
    app.processEvents()
    assert r.find.q.width() >= 200                                                            # room to see what you type
    ctl.cfg["split_spread"] = True
    win.show_workspace(0)
    bar = win.workspace("Capture").actions
    bar._load()
    app.processEvents()
    ov = bar.ov
    assert ov.lineEdit().width() >= ov.fontMetrics().horizontalAdvance(ov.text())


def test_a_page_that_can_be_cropped_better_is_read_again_first(review, monkeypatch):
    from pages import load_meta, update_meta
    _app, ctl, _win, _r = review
    path, sent = ctl.pages[2]["path"], []
    update_meta(ctl.cfg["base_dir"], "BOOK", 2, tidy="wait")
    monkeypatch.setattr(ctl.svc, "submit", lambda *a, **k: sent.append(k))
    monkeypatch.setattr(ctl.eng, "to_tidy", lambda prefix, n: {"original": "x"})
    ctl.submit_ocr("BOOK", 2, path, force=True)
    assert sent[0]["tidy"] == {"original": "x"}                       # the reader is asked to look at the crop
    ctl.hub.discard("BOOK", 2)
    read = {"lines": lines(TEXT), "readable": 1, "rotation": "none"}
    ctl._on_ocr(("BOOK", 2, path), {**read, "slopes": [[.2, y, .8, y + .05] for y in (.3, .5, .7)]}, None)
    assert ctl.hub.get("BOOK", 2) is None and ctl.eng.jobs.get_nowait()[0] == "__tidy__"
    ctl._on_ocr(("BOOK", 2, path), {**read, "tidy": {"sheet": None}}, None)       # nothing to gain: the text is used
    pg = ctl.hub.get("BOOK", 2)
    assert "tidy" not in pg["ocr"] and load_meta(ctl.cfg["base_dir"], "BOOK", 2)["tidy"] is None


def test_a_better_crop_does_not_pull_you_to_that_page(review):
    _app, ctl, _win, _r = review
    ctl.select(1)
    ctl.follow_latest = True
    ctl._on_page({"prefix": "BOOK", "n": 2, "level": "ok", "codes": [], "raw_codes": [], "advice": "", "notes": "",
                  "path": ctl.pages[2]["path"], "original": None, "tidied": True})
    assert ctl.sel == 1
