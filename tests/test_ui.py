"""The real window, offscreen: notes, pins, highlight states, search, items and filters are wired together."""
import copy
import hashlib
import os
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from test_engine import Phone2, make_photos      # noqa: E402


_edges = {}


@pytest.fixture
def window(cfg, tmp_path, monkeypatch):
    import page_detect
    find = page_detect.find_page

    def once(img, *a, **kw):
        """The page's edges in a photo seen before are the same again: finding them takes most of the time of these tests."""
        key = hashlib.sha1(img.tobytes()).hexdigest(), repr((a, kw))
        if key not in _edges:
            _edges[key] = find(img, *a, **kw)
        return copy.deepcopy(_edges[key])
    monkeypatch.setattr(page_detect, "find_page", once)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from ui.controller import Controller
    from ui.main_window import MainWindow
    cfg.update(auto_ocr=False, live_ocr=False, deep_read=False)
    ctl = Controller(cfg, Phone2(cfg, make_photos(tmp_path)), demo=True)
    win = MainWindow(ctl)
    ctl.set_book("BOOK")
    originals = tmp_path / "out" / "BOOK" / "_originals"
    originals.mkdir(parents=True, exist_ok=True)
    for n, photo in enumerate(sorted(tmp_path.glob("*.jpg")), 1):
        orig = originals / f"BOOK_{n:04d}_orig.jpg"
        orig.write_bytes(photo.read_bytes())
        ctl.eng.process("BOOK", n, str(orig), phone_name=photo.name)
    ctl._pump()
    win.resize(1280, 720)
    win.show()
    app.processEvents()
    yield app, ctl, win
    win.close()


def test_notes_pins_items_and_filters(window):
    app, ctl, win = window
    assert sorted(ctl.pages) == [1, 2, 3]
    win.show_workspace(1)
    ctl.select(1)
    review = win.workspace("Review")
    review.notes.note.setPlainText("hello")
    review.notes.tags.setText("war diary, x")
    review.notes._edited()
    ctl.select(2)                                   # moving on saves what was typed
    assert ctl.entry(1)["note"] == "hello" and ctl.entry(1)["tags"] == ["war diary", "x"]
    assert ctl.entry(2)["note"] == ""

    ctl.select(1)
    review.notes._placed(0.25, 0.5)
    (pin, k, x, y, _), = ctl.pins_on_page(1)
    assert k == 1 and (x, y) == pytest.approx((0.25, 0.5), abs=0.01)
    ctl.move_pin(1, pin, 0.6, 0.4)
    assert ctl.pins_on_page(1)[0][2:4] == pytest.approx((0.6, 0.4), abs=0.01)
    assert [p[0] for p in review.view.pins] == [pin]

    ctl.start_item(2, "March")
    model = review.grid.model_
    model.set_item(ctl.item_ranges()[0][0]["start_uid"])
    assert model.rows == [2, 3]
    model.set_item("")
    model.set_tag("x")
    assert model.rows == [1]
    model.set_tag("")

    review.find.q.setText("hello")
    review.find.search()
    assert review.find.count.text() == "1 of 1"
    review.grid.grab()                              # tiles with markers paint without errors


def test_nothing_changes_pages_while_redetecting(window):
    app, ctl, win = window
    ctl.redetecting = True
    ctl.set_book("OTHER")
    ctl.discard(1)
    ctl.rotate(1)
    assert ctl.eng.prefix == "BOOK" and 1 in ctl.pages and ctl.pages[1]["rotation"] == "none"
    ctl.redetecting = False


def test_typed_note_is_saved_when_the_window_closes_and_listed_with_its_item(window):
    app, ctl, win = window
    win.show_workspace(1)
    ctl.select(2)
    ctl.start_item(2, "March")
    notes = win.workspace("Review").notes
    notes.note.setPlainText("just typed")
    notes._edited()
    win.close()
    assert ctl.entry(2)["note"] == "just typed"
    ctl.write_notes_csv()
    text = (Path(ctl.cfg["base_dir"]) / "notes.csv").read_text(encoding="utf-8-sig")
    assert "BOOK,2,note,just typed,,March" in text


def test_highlight_states_and_popup(window):
    app, ctl, win = window
    seen = []
    for _ in range(3):
        seen.append(ctl.highlight())
        ctl.cycle_highlight()
    assert sorted(seen) == ["all", "matches", "none"]
    win.open_page([("BOOK", 1), ("BOOK", 2)], 0)
    win.page_dlg.step(1)
    win.page_dlg.close()


def test_outside_capture_the_banner_is_only_about_photos_being_taken(window):
    app, ctl, win = window
    step = {"key": "phone", "level": "check", "banner": "The phone is not connected"}
    win._step(step)
    assert not win.banner.isHidden()
    win.show_workspace(1)
    win._step(step)
    assert win.banner.isHidden()
    ctl.eng.running = True
    win._step(step)
    assert win.banner.isHidden()
    win._step({"key": "auto", "level": "info", "banner": "Turn the page"})
    assert not win.banner.isHidden()
    ctl.eng.running = False


def test_export_lists_items_and_writes_notes(window):
    app, ctl, win = window
    ctl.cfg["pdf_notes"] = True
    ctl.start_item(2, "March")
    ctl.update_notes(2, note="seen", tags=["cover"])
    ctl.export()
    out = Path(ctl.cfg["base_dir"]) / "BOOK" / "_export"
    summary, deadline = out / "BOOK_summary.txt", time.time() + 30
    while time.time() < deadline and not (list(out.glob("*.pdf")) and (out / "notes.csv").exists()):
        app.processEvents()
        time.sleep(0.05)
    assert "Page 2: March" in summary.read_text(encoding="utf-8")
    assert "seen" in (out / "notes.csv").read_text(encoding="utf-8-sig")


def test_piece_dialog_saves_and_redetect_dialog_previews(window):
    app, ctl, win = window
    from ui.piece_dialog import PieceDialog, RedetectDialog
    d = PieceDialog(ctl, win)
    d.loose.setChecked(True)
    d.crop.setCurrentIndex(d.crop.findData("box"))
    d.ignore["blurry"].setChecked(True)
    d._save()
    assert ctl.piece_settings() == {"loose_sheets": True, "crop": "box", "ignore": ["blurry"]}
    r = RedetectDialog(ctl, win)
    assert r.pages == [1, 2, 3] and not r.after.pixmap().isNull()
    r._step(1)
    assert "After re-detecting" in r.after_t.text()


def test_delete_key_removes_the_pin_not_the_page_and_pin_text_is_kept_whole(window):
    app, ctl, win = window
    win.show_workspace(1)
    win.activateWindow()
    ctl.select(1)
    review = win.workspace("Review")
    review.notes._placed(0.5, 0.5)
    review.notes.pins.item(0).setText("12. Lt Smith listed")
    assert ctl.pins_on_page(1)[0][4] == "12. Lt Smith listed"
    review.notes.pins.setCurrentRow(0)
    review.view.setFocus()
    app.processEvents()
    win._delete()
    assert 1 in ctl.pages and ctl.pins_on_page(1) == []


def test_before_you_leave_repairs_the_backup(window, tmp_path):
    app, ctl, win = window
    from ui.leaving_dialog import LeavingDialog

    def wait(d):
        deadline = time.time() + 20
        while not d.again.isEnabled() and time.time() < deadline:
            app.processEvents()
            time.sleep(0.02)
        return " ".join(t for _l, t in d.results)

    (tmp_path / "bak").mkdir()
    ctl.cfg["backup_dir"] = str(tmp_path / "bak")
    d = LeavingDialog(ctl, win)
    assert "missing from the backup" in wait(d) and d.fix.isEnabled()
    d.run(repair=True)
    assert "are in the backup and identical" in wait(d) and not d.fix.isEnabled()


def test_dates_tab_lists_and_opens(window):
    app, ctl, win = window
    photo = ctl.pages[1]["path"]
    ctl.hub.add("BOOK", 1, photo, {"lines": [{"text": "Moved on 6 June 1944.", "box": [0.1, 0.1, 0.9, 0.2], "conf": 0.9}]})
    win.show_workspace(2)
    analysis = win.workspace("Analysis")
    analysis.tabs.setCurrentWidget(analysis.dates)
    analysis.dates.refresh()
    assert "6 June 1944" in analysis.dates.list.toPlainText() and analysis.dates.keys == [("BOOK", 1)]
    analysis.dates._open("open:0")
    assert win.page_dlg.isVisible() and win.page_dlg.keys == [("BOOK", 1)]
    win.page_dlg.close()


def test_copy_citation_for_one_or_several_pages(window):
    app, ctl, win = window
    ctl.cfg["archive_name"] = "TNA"
    ctl.start_item(2, "March")
    ctl.select(1)
    win.copy_citation()
    assert app.clipboard().text() == "TNA, BOOK, image 1"
    win.show_workspace(1)
    win.workspace("Review").grid.selectAll()
    win.copy_citation()
    assert app.clipboard().text() == "TNA, BOOK, March, images 1\u20133"


def test_citation_settings_are_saved(window):
    app, ctl, win = window
    from ui.settings_dialog import SettingsDialog
    d = SettingsDialog(ctl, win)
    d.w["archive_name"].setText("IWM")
    d._save()
    assert ctl.cfg["archive_name"] == "IWM"


def test_citation_uses_the_reference_as_typed_and_works_in_the_big_viewer(window):
    app, ctl, win = window
    ctl.set_book("WO 170/692")
    ctl._pump()
    assert ctl.eng.prefix != "WO 170/692"
    ctl.pages = {1: ctl._blank(1)}
    assert ctl.citation_for([1]) == "WO 170/692, image 1"
    ctl.set_book(ctl.eng.prefix)                        # picking the folder name later keeps what was typed
    assert ctl.citation_for([1]) == "WO 170/692, image 1"
    ctl.set_book("BOOK")
    ctl._pump()
    win.open_page([("BOOK", 2)], 0)
    win.page_dlg.cite()
    assert app.clipboard().text() == "BOOK, image 2"
    win.page_dlg.close()
