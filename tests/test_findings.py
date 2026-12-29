"""Findings: subjects with a write-up and a table of findings, whose sources are pages here or anything typed."""
import csv
import json

import pytest

from pageturner import backup
from pageturner import findings
from pageturner import own_files
from test_names import page
from test_names_ui import open_tab


@pytest.fixture
def store(cfg):
    return findings.FindingsStore(cfg)


def row(i, date="", text="x", **more):
    return {"id": str(i), "date": date, "text": text, "tags": [], "source": {"cite": ""}, **more}


# ---------------------------------------------------------------- the store
def test_findings_are_in_date_order_whatever_is_typed():
    typed = ["June 1944", "spring", "20 June 1944", "about 1910", "6/6/44", "1943-45", "1944", "July 1789", "14th June 1789", "Spring 1944", ""]
    got = [r["date"] for r in findings.in_order([row(i, d) for i, d in enumerate(typed)])]
    assert got == ["14th June 1789", "July 1789", "about 1910", "1943-45", "1944", "Spring 1944", "June 1944", "6/6/44", "20 June 1944", "spring", ""]


def test_a_subject_is_saved_and_only_what_changed_is_written(store, cfg):
    sid = store.create("  Alan   Martin ", "person")
    assert store.save_row(sid, row(1, "1944", "joined"))
    assert store.update(sid, text="# Him") and store.save_row(sid, row(1, "1945", "left"))
    d = findings.FindingsStore(cfg).get(sid)
    assert (d["name"], d["text"], [r["text"] for r in d["findings"]]) == ("Alan Martin", "# Him", ["left"])
    assert store.find("ALAN martin") == sid and store.find("alan martin", but=sid) is None
    assert store.remove_row(sid, "1") and not store.get(sid)["findings"]


def test_a_subject_that_is_gone_is_not_made_again(store):
    sid = store.create("Alan")
    store.path(sid).unlink()
    with pytest.raises(OSError):
        store.update(sid, text="typed late")
    assert not store.path(sid).exists()


def test_the_copy_to_read(store):
    a, b, c = store.create("Alan: Martin?"), store.create("CON"), store.create("alan- martin-")
    store.save_row(a, row(1, "6 June 1944", "a | b\nc", source={"cite": "WO 1", "prefix": "P", "uid": "u"}))
    p = store.write_copy(a, lambda s: 7)
    text = p.read_text(encoding="utf-8")
    assert p.name == "Alan- Martin-.md" and "| 6 June 1944 | a \\| b<br>c |  | WO 1 | P page 7 |" in text and "PageTurner made this copy" in text
    assert store.write_copy(b).stem.lower() != "con" and store.write_copy(c).name.lower() != p.name.lower()      # Windows takes them to be one
    store.write_copy(a)
    store.update(a, name="Someone else")
    store.write_copy(a)
    assert not p.exists() and (store.folder() / "Someone else.md").exists()
    (store.folder() / "Mine.md").write_text("my own file")                  # one you put there is not written over
    store.update(a, name="Mine")
    store.write_copy(a)
    assert (store.folder() / "Mine.md").read_text() == "my own file"
    store.delete(a)
    assert store.ids() == sorted([b, c]) and not list(store.folder().glob("Mine ?*.md"))
    store.restore(a)
    assert store.get(a)["findings"][0]["source"]["uid"] == "u"


def test_the_list_for_excel(store, tmp_path):
    sid = store.create("Alan")
    store.save_row(sid, row(1, "1944", "- ill", tags=["a", "b"], source={"cite": "WO 1", "prefix": "P", "uid": "u"}))
    findings.write_csv(tmp_path / "x.csv", store.get(sid), lambda s: 3)
    rows = list(csv.reader(open(tmp_path / "x.csv", encoding="utf-8-sig")))
    assert rows == [findings.CSV_COLS, ["Alan", "1944", " - ill", "", "WO 1", "P", "3", "a; b"]]


def test_findings_are_in_the_backup(cfg, tmp_path):
    cfg["backup_dir"] = str(tmp_path / "copy")
    s = findings.FindingsStore(cfg)
    sid = s.create("Alan")
    s.write_copy(sid)
    assert (tmp_path / "copy" / "_findings" / f"{sid}.json").exists()       # as it is saved
    assert {f.name for f in backup.shared_work(cfg["base_dir"])} == {f"{sid}.json"}       # the copy can always be made again


def test_a_copy_open_in_another_program_stops_nothing(store, monkeypatch):
    sid = store.create("Alan")
    copy = store.write_copy(sid)
    with monkeypatch.context() as m:
        m.setattr(findings.Path, "unlink", lambda self, missing_ok=False: (_ for _ in ()).throw(PermissionError("open in Word")))
        store.update(sid, name="Martin")
        store.write_copy(sid)
        assert copy.exists()
    store.write_copy(sid)
    assert not copy.exists() and store.get(sid)["old_copies"] == []           # tidied away next time
    with monkeypatch.context() as m:
        m.setattr(findings.Path, "unlink", lambda self, missing_ok=False: (_ for _ in ()).throw(PermissionError("open in Word")))
        store.delete(sid)
    assert store.ids() == []


def test_finding_words_in_findings():
    d = {"name": "Alan", "text": "born in Hull", "findings": [row(1, "1944", "To hospital", tags=["Illness"], source={"cite": "WO 170"})]}
    assert all(findings.matches(d, q) for q in ("alan", "HULL", "wo 170", "illness hospital", "")) and not findings.matches(d, "leeds")


# ---------------------------------------------------------------- with pages
def martin(ctl, app, win):
    """Pages that mention one person, whose names have been found."""
    for n, text in {1: "Capt. A. Martin joined 6 June 1944", 2: "Capt. A. Martin to hospital", 3: "Capt. A. Martin returned, 2 August 1944"}.items():
        ctl.hub.add("BOOK", n, ctl.pages[n]["path"], page(text)["ocr"])
    ctl.names.stop()
    ctl.names.stopping, ctl.names.tools, ctl.names.gaz, ctl.names.finder = False, "test", None, None
    ctl.names.run_once()
    ctl._pump()
    return next(n for n in ctl.names.names if n.kind == "person")


def test_from_a_name_to_findings_and_the_pages_not_used_yet(window):
    app, ctl, win = window
    win.write_about(martin(ctl, app, win))
    tab = win.workspace("Analysis").findings
    sid = tab.sid
    tab.views.setCurrentIndex(2)
    assert ctl.subject(sid)["kind"] == "person" and set(tab.keys) == {("BOOK", 1), ("BOOK", 2), ("BOOK", 3)}
    win.write_about(next(n for n in ctl.names.names if n.kind == "person"))
    assert tab.sid == sid and len(ctl.subjects()) == 1                       # not a second one
    tab.views.setCurrentIndex(2)
    # from the row of a page: what it says, its date and its reference are filled in
    tab._open(f"find:{tab.keys.index(('BOOK', 1))}")
    d = win.finding_dlg
    assert d.date.text() == "6 June 1944" and "joined" in d.text.toPlainText() and "image 1" in d.cite.text() and "Add to" in d.ok.text()
    d.save()
    assert not d.isVisible() and set(tab.keys) == {("BOOK", 2), ("BOOK", 3)}
    tab.views.setCurrentIndex(1)
    assert tab.table.rowCount() == 1
    tab.views.setCurrentIndex(2)
    tab._open(f"leave:{tab.keys.index(('BOOK', 2))}")
    assert tab.keys == [("BOOK", 3)] and "1 left out" in tab.info.text()
    tab.info.linkActivated.emit("back")
    assert len(tab.keys) == 2
    # the name is called something else now: still found
    ctl.correct_names({k: "person|Alan Martyn" for k in ctl.subject(sid)["link"]["keys"]})
    ctl.names.run_once()
    ctl._pump()
    assert [n.label for n in ctl.linked_names(ctl.subject(sid)["link"])] == ["Alan Martyn"] and len(tab.keys) == 2


def test_a_tag_can_be_a_subject_without_finding_names(window):
    app, ctl, win = window
    ctl.set_tags("BOOK", 2, ["Illness"])
    sid = ctl.new_subject("Illness", "tag", {"kind": "tag", "label": "illness", "keys": []})
    ctl.names.names = []
    tab = open_tab(win, "findings")
    tab.show_subject(sid, 2)
    assert tab.keys == [("BOOK", 2)]
    tab._open("find:0")
    assert win.finding_dlg.text.toPlainText() == ""                          # the tag is yours: it is not on the page to be quoted
    from pageturner.ui.workspaces.findings_tab import LinkDialog
    assert [n.label for n in LinkDialog(ctl, "illness").names] == ["Illness"]


def test_only_words_of_the_page_are_quoted(window):
    app, ctl, win = window
    martin(ctl, app, win)
    ctl.update_notes(2, note="I think he was malingering")
    tab = open_tab(win, "search")
    tab.meaning.setChecked(False)
    for q, says in (("malingering", ""), ("hospital", "Capt. A. Martin to hospital")):
        tab.q.setText(q)
        tab.refresh()
        assert tab.quotes[0]() == says
    full = open_tab(win, "full")
    assert full.links and not any(q() for q in full.quotes.values())


def test_a_name_that_is_something_else_already(window):
    app, ctl, win = window
    name = martin(ctl, app, win)
    place = ctl.new_subject(name.label, "place", {"kind": "place", "label": "Martin", "keys": []})
    win.write_about(name)
    tab = win.workspace("Analysis").findings
    assert tab.sid != place and ctl.subject(tab.sid)["name"] == f"{name.label} (person)"


def test_page_keys_do_nothing_in_analysis(window, monkeypatch):
    from PySide6.QtGui import QShortcut
    app, ctl, win = window
    done = []
    for f in ("take_photo", "retake", "keep", "start_capture", "next_issue", "step_page"):
        monkeypatch.setattr(ctl, f, lambda *a, f=f: done.append(f))
    monkeypatch.setattr(win, "_typing", lambda: False)
    keys = {s.key().toString(): s for s in win.findChildren(QShortcut)}
    win.show_workspace(2)
    for k in ("Space", "P", "R", "K", "N", "Left"):
        keys[k].activated.emit()
    assert not done
    win.show_workspace(1)
    keys["K"].activated.emit()
    assert done == ["keep"]


def test_where_else_a_tag_is(window):
    app, ctl, win = window
    ctl.set_tags("BOOK", 2, ["Illness"])
    a, b = ctl.new_subject("Alan"), ctl.new_subject("Bari")
    for s in (a, b):
        ctl.save_finding(s, {"text": "x", "tags": ["illness"]})
    tab = open_tab(win, "findings")
    words = [x.text() for x in tab.tags_menu(["illness"]).actions()]
    assert words[0].startswith("1 page ") and words[1].startswith("2 subjects")
    win.show_tag("illness")
    assert win.page_dlg.keys == [("BOOK", 2)]


def test_typing_does_not_rebuild_the_tab_and_the_list_keeps_its_place(window):
    app, ctl, win = window
    ids = [ctl.new_subject(f"Subject {i:02d}") for i in range(40)]
    tab = open_tab(win, "findings")
    tab.show_subject(ids[0])
    tab.subjects.verticalScrollBar().setValue(120)
    at = tab.subjects.verticalScrollBar().value()
    seen = []
    ctl.findings_changed.connect(seen.append)
    tab.box.edit.setPlainText("typing")
    tab.flush()
    assert not seen and ctl.findings.get(ids[0])["text"] == "typing"
    ctl.set_subject(ids[1], name="Subject 01b")
    assert seen and at > 5 and tab.subjects.verticalScrollBar().value() == at


def test_a_new_session_suggests_the_subject_written_about_last(window):
    app, ctl, win = window
    ctl.new_subject("Alan")
    win.last_subject = None
    win.add_finding(("BOOK", 1), "words")
    assert win.finding_dlg.about.currentText() == "Alan"
    win.finding_dlg.before = None


def test_nothing_waits_for_a_subject_that_was_deleted(window, held):
    app, ctl, win = window
    sid = ctl.new_subject("Alan")
    held["on"] = True
    ctl.set_subject(sid, text="late")
    assert not ctl.save_waiting_notes()
    held["on"] = False
    assert ctl.delete_subject(sid) and ctl.save_waiting_notes()


def test_a_source_follows_its_page(window):
    app, ctl, win = window
    tab = open_tab(win, "findings")
    sid = ctl.new_subject("Alan")
    ctl.save_finding(sid, {"text": "x", "source": ctl.as_source("BOOK", 2)})
    tab.show_subject(sid, 1)
    source = ctl.subject(sid)["findings"][0]["source"]
    assert ctl.page_of(source) == 2
    ctl._renamed(2, 9)
    assert ctl.page_of(source) == 9
    ctl.notes.join("BOOK", source["uid"], ctl.uid(1), 1)                     # its page became part of page 1
    assert ctl.page_of(source) == 1
    ctl.discard(1)
    ctl._pump()
    assert ctl.page_of(source) is None and ctl.subject(sid)["findings"]
    tab.refresh()
    assert tab.table.item(0, 3).data(0x100) is None


def test_the_write_up_is_kept_while_the_file_is_held(window, held):     
    app, ctl, win = window
    sid = ctl.new_subject("Alan")
    other = ctl.new_subject("Bari")
    tab = open_tab(win, "findings")
    tab.show_subject(sid)
    held["on"] = True
    tab.box.edit.setPlainText("A long write-up")
    tab.show_subject(other)
    assert tab.box.edit.toPlainText() == ""
    tab.show_subject(sid)
    assert tab.box.edit.toPlainText() == "A long write-up" and ctl.findings.get(sid)["text"] == ""
    win.findings_dialog().add(sid, {"text": "found"})
    win.finding_dlg.save()
    assert win.finding_dlg.isVisible() and "Not saved" in win.finding_dlg.said.text() and win.finding_dlg.text.toPlainText() == "found"
    held["on"] = False
    win.finding_dlg.save()
    assert not win.finding_dlg.isVisible() and ctl.save_waiting_notes()
    d = json.loads(ctl.findings.path(sid).read_text(encoding="utf-8"))
    assert d["text"] == "A long write-up" and [r["text"] for r in d["findings"]] == ["found"] and ctl.findings.get(other)["text"] == ""


def test_a_file_that_cannot_be_read_is_not_shown_as_an_empty_subject(window, monkeypatch):
    app, ctl, win = window
    sid = ctl.new_subject("Alan")
    ctl.set_subject(sid, text="precious")
    tab = open_tab(win, "findings")
    tab.show_subject(sid)
    own_files._cache.clear()
    with monkeypatch.context() as m:
        m.setattr(own_files.OwnFiles, "_read", staticmethod(lambda p, tries=4: (_ for _ in ()).throw(PermissionError("in use"))))
        tab.refresh()
        assert tab.sid == sid and tab.right.isHidden() and "cannot be read" in tab.start.text()
    tab.refresh()
    assert not tab.right.isHidden() and tab.box.edit.toPlainText() == "precious"


def test_the_dialog_asks_before_dropping_what_was_typed(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    app, ctl, win = window
    d = win.findings_dialog()
    win.add_finding(("BOOK", 1), "some words")
    assert "Page 1" in d.page.text() and not d.isModal() and not d.ok.isEnabled()                          # nobody to add it to yet
    d.about.setEditText("Alan Martn")
    assert "new subject" in d.ok.text() and not d.kind.isHidden()
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a: QMessageBox.StandardButton.Cancel))
    d.reject()
    d.close()
    assert d.isVisible() and not d.add(None, {"text": "another"}) and d.text.toPlainText() == "\u201csome words\u201d"
    assert not win.close()
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a: QMessageBox.StandardButton.Discard))
    d.reject()
    assert not d.isVisible() and not ctl.subjects()


def test_changing_and_removing_a_finding(window):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    app, ctl, win = window
    sid = ctl.new_subject("Alan")
    ctl.save_finding(sid, {"date": "1944", "text": "one", "source": {"cite": "see https://example.com/a."}, "tags": ["x"]})
    tab = open_tab(win, "findings")
    win.show_subject(sid)
    assert tab.table.item(0, 3).data(0x100) == "https://example.com/a" and "x" in ctl.all_tags()
    tab._change(0)
    d = win.finding_dlg
    assert not d.about.isEnabled()
    d.text.setPlainText("two")
    d.save()
    assert [r["text"] for r in ctl.subject(sid)["findings"]] == ["two"]
    pages = sorted(ctl.pages)
    win.activateWindow()
    tab.table.setFocus()
    tab.table.selectRow(0)
    QTest.keyClick(tab.table, Qt.Key.Key_Delete)
    app.processEvents()
    if ctl.subject(sid)["findings"]:                                         # the window of a test may not get keys
        tab._remove(tab._row())
    assert not ctl.subject(sid)["findings"] and sorted(ctl.pages) == pages
    win.toast._undo()
    assert [r["text"] for r in ctl.subject(sid)["findings"]] == ["two"]


def test_renaming_and_deleting_a_subject(window):
    app, ctl, win = window
    sid, other = ctl.new_subject("Alan"), ctl.new_subject("Bari")
    tab = open_tab(win, "findings")
    tab.show_subject(sid)
    tab.name.setText("bari")
    tab.name.setModified(True)
    tab._rename()
    assert tab.name.text() == "Alan" and "already" in win.toast.label.text()
    tab.name.setText("Alan Martin")
    tab.name.setModified(True)
    tab.show_subject(other)                                                  # leaving it is enough
    assert ctl.subject(sid)["name"] == "Alan Martin" and tab.name.text() == "Bari"
    tab.show_subject(sid)
    tab._delete_subject()
    assert ctl.subject(sid) is None and tab.sid == other
    win.toast._undo()
    assert tab.sid == sid and ctl.subject(sid)["name"] == "Alan Martin"


def test_another_save_folder(window, tmp_path):
    app, ctl, win = window
    sid = ctl.new_subject("Alan")
    tab = open_tab(win, "findings")
    tab.show_subject(sid)
    old = ctl.findings.path(sid)
    tab.box.edit.setPlainText("typed just before")
    ctl.numbers_changing.emit()                                              # as the settings do first
    ctl.cfg["base_dir"] = str(tmp_path / "elsewhere")
    ctl.findings_changed.emit("")
    assert tab.sid is None and tab.right.isHidden() and "typed just before" in old.read_text(encoding="utf-8")
    assert not (tmp_path / "elsewhere" / "_findings").exists()
