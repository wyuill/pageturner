"""What you type is never lost: a notes file held by another program, and keys pressed in the lists of Analysis."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

import own_files
from test_names_ui import open_tab


@pytest.fixture
def held(monkeypatch):
    """held["on"] = True: the notes file cannot be written, as while OneDrive is copying it."""
    state, real = {"on": False}, own_files.replace_file

    def replace(a, b):
        if state["on"]:
            raise PermissionError("held by another program")
        real(a, b)
    monkeypatch.setattr(own_files, "replace_file", replace)
    return state


def test_delete_in_analysis_never_discards_a_page(window):
    app, ctl, win = window
    tab = open_tab(win, "names")
    win.activateWindow()
    tab.table.setFocus()
    before = sorted(ctl.pages)
    QTest.keyClick(tab.table, Qt.Key.Key_Delete)
    app.processEvents()
    win._delete()                                                # the key as the window gets it
    assert sorted(ctl.pages) == before


def test_a_note_that_cannot_be_saved_yet_is_kept_and_saved_later(window, held):
    app, ctl, win = window
    win.show_workspace(1)
    panel = win.workspace("Review").notes
    ctl.select(1)
    held["on"] = True
    panel.note.setPlainText("A long paragraph about page 1")
    panel.flush()
    ctl.select(2)
    assert panel.note.toPlainText() == ""
    ctl.select(1)
    assert panel.note.toPlainText() == "A long paragraph about page 1"      # not saved yet, and not lost
    assert ctl.notes.entry("BOOK", ctl.uid(1))["note"] == "" and ctl.notes_waiting
    held["on"] = False
    assert ctl.save_waiting_notes()
    assert ctl.notes.entry("BOOK", ctl.uid(1))["note"] == "A long paragraph about page 1" and not ctl.notes_waiting


def test_tags_and_pins_wait_too_and_closing_asks(window, held, monkeypatch):
    app, ctl, win = window
    held["on"] = True
    assert not ctl.notes.set_text_fixes("BOOK", ctl.uid(1), {"ocr": [{"text": "x"}]})       # said to be not saved: no error
    ctl.set_tags("BOOK", 1, ["cover"])
    pin = ctl.add_pin(1, 0.5, 0.5)
    ctl.set_pin_note(1, pin, "the stamp")
    assert ctl.tags_of("BOOK", 1) == ["cover"] and [p["note"] for p in ctl.entry(1)["pins"]] == ["the stamp"]
    asked = []
    monkeypatch.setattr(win, "_ask_notes", lambda: asked.append(1) or False)
    win._ask_unsaved = lambda _n: "now"
    assert not win.close() and asked
    held["on"] = False
    assert ctl.save_waiting_notes()
    e = ctl.notes.entry("BOOK", ctl.uid(1))
    assert e["tags"] == ["cover"] and [p["note"] for p in e["pins"]] == ["the stamp"]


def test_notes_that_cannot_be_read_are_not_shown_as_none(window, monkeypatch):
    app, ctl, win = window
    ctl.update_notes(1, note="precious")
    win.show_workspace(1)
    panel = win.workspace("Review").notes
    ctl.select(2)
    own_files._cache.clear()
    with monkeypatch.context() as m:
        m.setattr(own_files.OwnFiles, "_read", staticmethod(lambda p: (_ for _ in ()).throw(PermissionError("in use"))))
        ctl.select(1)
        assert panel.body.isHidden() and "cannot be read" in panel.off.text()
        assert ctl.add_pin(1, 0.5, 0.5) is None
    panel.show_page("BOOK", 1)
    assert not panel.body.isHidden() and panel.note.toPlainText() == "precious"


def test_undo_still_works_after_a_note_has_saved_itself(window):
    app, ctl, win = window
    win.show_workspace(1)
    panel = win.workspace("Review").notes
    ctl.select(1)
    panel.note.insertPlainText("first")
    panel.flush()
    app.processEvents()
    panel.note.undo()
    assert panel.note.toPlainText() == ""


def test_the_file_is_kept_as_it_was_before_each_day(cfg):
    from notes import NotesStore
    s = NotesStore(cfg)
    s.update("P [1]", "a", 1, note="long write-up")
    folder = s.path("P [1]").parent / "_earlier"
    folder.mkdir()
    for d in range(1, 13):
        (folder / f"P [1] 2020-01-{d:02d}.json").write_text("{}")
    s.update("P [1]", "a", 1, note="")
    s.update("P [1]", "a", 1, note="x")
    kept = sorted(f.name for f in folder.iterdir())
    assert len(kept) == own_files.EARLIER and "long write-up" in (folder / kept[-1]).read_text(encoding="utf-8")
    assert s.pieces() == ["P [1]"]
