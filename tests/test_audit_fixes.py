"""Edge cases: exporting and copying when something is wrong, CSVs opened in Excel, awkward piece references, odd answers
from the internet and the phone, and instructions on the screen that can be followed."""
import csv
import http.client
import io
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from pageturner import export_pdf, ocr, page_rules, settings, translate, updates
from pageturner.excel import safe_row
from pageturner.phone import Phone
from pageturner.results import Results
from pageturner.ui.workspaces import names_tabs
from pageturner.wordlist import word_term
from test_editing_ui import lines
from test_engine import engine, make_photos, shoot


def test_excel_takes_no_text_for_a_sum():
    assert safe_row(["- 2 -", "=1+1", "+44", "@x", "Smith", "", -3, 4.5]) == [" - 2 -", " =1+1", " +44", " @x", "Smith", "", -3, 4.5]


def test_matches_csv_keeps_lines_that_begin_like_a_sum(cfg, tmp_path):
    results = Results(cfg)
    results.terms = [word_term("Smith")]
    results.add("BOOK", 1, tmp_path / "BOOK_0001.jpg", {"lines": lines(["=Smith and others"])})
    results.flush()
    with open(tmp_path / "out" / "matches.csv", newline="", encoding="utf-8-sig") as f:
        assert [row["line_text"] for row in csv.DictReader(f)] == [" =Smith and others"]


def test_notes_csv_keeps_notes_that_begin_like_a_sum(cfg, tmp_path):
    e, _ev = engine(cfg, make_photos(tmp_path))
    e.notes.update("BOOK", "abc", 1, note="- not legible")
    assert e.notes.write_csv(tmp_path / "notes.csv", ["BOOK"])
    with open(tmp_path / "notes.csv", newline="", encoding="utf-8-sig") as f:
        assert [row["text"] for row in csv.DictReader(f)] == [" - not legible"]


def test_a_pdf_is_made_even_if_its_backup_copy_cannot_be(cfg, tmp_path):
    e, _ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    (tmp_path / "not_a_folder").write_text("x")
    cfg["backup_dir"] = str(tmp_path / "not_a_folder")
    said = []
    pages = [{"n": 1, "path": str(tmp_path / "out" / "BOOK" / "BOOK_0001.jpg")}]
    pdfs, summary = export_pdf.export_book(cfg, "BOOK", pages, {}, on_backup_failed=said.append)
    assert pdfs[0].exists() and summary.exists()
    assert len(said) == 1


@pytest.mark.parametrize("typed, folder", [("aux", "aux-"), ("CON.1", "CON-.1"), ("lpt1", "lpt1-"), ("CONSUL", "CONSUL"), ("COM 1", "COM_1")])
def test_a_reference_windows_keeps_for_itself_gets_a_folder_all_the_same(typed, folder):
    assert settings.safe_prefix(typed) == folder
    assert settings.safe_prefix(folder) == folder


def test_a_very_long_reference_does_not_end_in_a_dot():
    assert settings.safe_prefix("a" * 79 + ".b") == "a" * 79


def test_one_backup_copy_that_fails_does_not_hold_up_the_others(cfg, tmp_path, monkeypatch):
    e, _ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    shoot(e, 0)
    cfg["backup_dir"] = str(tmp_path / "backup")
    (tmp_path / "backup").mkdir()
    e.backup_todo = {("BOOK", 1), ("BOOK", 2)}
    real = e._backup_copy

    def copy(src, prefix, sub=""):
        if src.name == "BOOK_0001.jpg":
            raise PermissionError("held")
        real(src, prefix, sub)
    monkeypatch.setattr(e, "_backup_copy", copy)
    e.retry_backups()
    assert e.backup_todo == {("BOOK", 1)}
    assert (tmp_path / "backup" / "BOOK" / "BOOK_0002.jpg").exists()


@pytest.mark.parametrize("answer", [b'{"translations": []}', b'{"translations": [{}]}', b'[]'])
def test_an_odd_answer_from_deepl_is_said_plainly(monkeypatch, answer):
    monkeypatch.setattr(translate.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(answer))
    with pytest.raises(translate.DeepLError):
        translate.deepl(["Bonjour."], "key:fx")


def test_a_broken_answer_from_github_is_an_ordinary_failure(monkeypatch):
    def broken(*a, **k):
        raise http.client.IncompleteRead(b"")
    monkeypatch.setattr(updates.urllib.request, "urlopen", broken)
    with pytest.raises(OSError):
        updates.latest()


def test_the_phones_screen_setting_is_put_back_when_it_was_never_set(cfg, monkeypatch):
    phone, sent = Phone(cfg), []

    def adb(*args, timeout=20):
        sent.append(args)
        return b"null\n"
    monkeypatch.setattr(phone, "adb", adb)
    phone.stay_awake()
    phone.restore_stay_awake()
    assert sent[-1] == ("shell", "settings", "put", "global", "stay_on_while_plugged_in", "0")


def test_no_message_sends_you_to_a_menu_that_is_not_there():
    assert "More" not in ocr.GAVE_UP and "Read the text again" in ocr.GAVE_UP


def test_a_page_that_is_not_read_can_be_read_from_where_that_is_said(window, monkeypatch):
    app, ctl, win = window
    win.show_workspace(1)
    ctl.select(1)
    app.processEvents()
    panel = win.workspace("Review").text
    assert "Read this page now" in panel.browser.toPlainText()
    asked = []
    monkeypatch.setattr(ctl, "reread", asked.append)
    from PySide6.QtCore import QUrl
    panel.browser.anchorClicked.emit(QUrl("read:"))
    assert asked == [1]


@pytest.mark.parametrize("codes, settings_, left", [
    (["cut_left", "uneven", "blurry"], {"loose_sheets": True}, ["blurry"]),
    (["cut_top", "spread_cut", "covered"], {"ignore": ["cut"]}, ["covered"]),
    (["edge_left", "duplicate"], {"ignore": ["edge"]}, ["duplicate"])])
def test_which_warnings_count_for_a_piece(codes, settings_, left):
    assert page_rules.piece_rules(codes, settings_) == left


def test_the_one_thing_to_do_first_is_said_first():
    assert page_rules.page_level([]) == "ok"
    assert page_rules.page_level(["blurry"]) == "check"
    assert page_rules.page_level(["blurry", "cut_left"]) == "problem"
    assert page_rules.advice_for(["cut_left", "covered"]) == page_rules.PROBLEM_TEXT["covered"]
    assert page_rules.advice_for(["blurry", "copy_failed"]) == page_rules.PROBLEM_TEXT["copy_failed"]
    assert page_rules.advice_for(["blurry"]) == page_rules.CHECK_TEXT["blurry"]


@pytest.mark.parametrize("folder", ["CON.1", "a" * 79 + "_"])
def test_a_piece_saved_before_the_rules_for_names_changed_is_still_opened(cfg, folder):
    (Path(cfg["base_dir"]) / folder).mkdir(parents=True)
    assert settings.piece_name(cfg["base_dir"], folder + ("b" if len(folder) == 80 else "")) == folder


def test_a_discarded_page_is_set_aside_in_the_backup_too_and_comes_back_on_undo(cfg, tmp_path):
    cfg["backup_dir"] = str(tmp_path / "backup")
    e, _ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    backup = tmp_path / "backup" / "BOOK"
    page, record = backup / "BOOK_0001.jpg", backup / "_meta" / "BOOK_0001.json"
    assert page.exists() and record.exists()
    moved = e.discard_page(1)
    assert not page.exists() and not record.exists()
    assert (backup / "_discarded" / moved.name).exists()                 # set aside, never deleted
    assert e.undo_discard(1, moved)
    assert page.exists() and record.exists()


def test_a_backup_drive_that_is_not_there_is_tried_only_once(cfg, tmp_path, monkeypatch):
    e, _ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    shoot(e, 0)
    cfg["backup_dir"] = str(tmp_path / "unplugged")
    e.backup_todo = {("BOOK", 1), ("BOOK", 2)}
    tried = []

    def copy(src, prefix, sub=""):
        tried.append(src.name)
        raise OSError("no drive")
    monkeypatch.setattr(e, "_backup_copy", copy)
    e.retry_backups()
    assert len(tried) == 1 and len(e.backup_todo) == 2


@pytest.mark.parametrize("key", ["abc\n:fx", "kéy", "two words"])
def test_a_key_that_cannot_be_one_is_said_to_be_wrong(key):
    with pytest.raises(translate.DeepLError, match="key"):
        translate.deepl(["Bonjour."], key)


def test_the_export_says_when_its_backup_copy_fails(window, tmp_path):
    app, ctl, _win = window
    said = []
    ctl.eng.info = lambda text, level="info", **kw: said.append(text)
    (tmp_path / "not_a_folder").write_text("x")
    ctl.cfg["backup_dir"] = str(tmp_path / "not_a_folder")
    ctl.export()
    end = time.time() + 60
    while ctl.exporting and time.time() < end:
        app.processEvents()
        ctl._pump()
        time.sleep(0.02)
    assert any("PDF is saved, but could not be copied" in t for t in said)
    assert any(t.startswith("Export complete") for t in said)


def test_the_names_csv_keeps_text_that_begins_like_a_sum(tmp_path):
    name = SimpleNamespace(kind="person", label="-Smith", mentions=[("BOOK", 1, 0, 0, 0, 0, "=Smith")], date=None, place=None)
    names_tabs.write_csv(tmp_path / "n.csv", [(name, {("BOOK", 1): 1})])
    with open(tmp_path / "n.csv", newline="", encoding="utf-8-sig") as f:
        row = next(csv.DictReader(f))
    assert row["name"] == " -Smith" and row["as_written"] == " =Smith"


def test_the_hint_under_the_photo_does_not_ask_for_a_right_click_that_does_nothing(window):
    _app, _ctl, win = window
    from PySide6.QtWidgets import QLabel
    hints = [w.text() for w in win.workspace("Review").findChildren(QLabel) if "double-click to zoom" in w.text()]
    assert hints and all("right-click" not in t and "Delete" in t for t in hints)
