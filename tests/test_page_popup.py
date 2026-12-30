"""The pop-up is Check photos without the pages: possible matches are decided there, also on a page of another piece. And the deep
read is paused from the signs at the top right."""
from pageturner import deep_read as dr
from pageturner.wordlist import word_term
from test_editing_ui import lines


def maybe(ctl, prefix, n, path):
    ctl.hub.terms = [{**word_term("Smith"), "strength": "MAYBE"}]
    ctl.hub.add(prefix, n, path, {"lines": lines(["Smith"]), "readable": 0.9, "words": 1, "unread": [], "rv": 9})


def test_a_possible_match_is_accepted_in_the_pop_up(window):
    app, ctl, win = window
    maybe(ctl, "BOOK", 1, ctl.pages[1]["path"])
    win.open_page([("BOOK", 1), ("BOOK", 2)], 0)
    v = win.page_dlg.reader
    assert v.maybe.isVisible() and v.tools[0].isEnabled()
    v.maybe.yes.click()
    assert ctl.hub.verdicts_for("BOOK", 1) == {"Smith": "yes"} and v.maybe.undo.isVisible()
    v.step(1)
    assert v.n == 2 and ctl.sel != 0 and not v.maybe.isVisible()
    win.page_dlg.close()


def test_a_page_of_another_piece_can_be_decided_but_not_changed(window):
    app, ctl, win = window
    maybe(ctl, "OTHER", 7, "OTHER_0007.jpg")
    win.open_page([("OTHER", 7)], 0)
    v = win.page_dlg.reader
    assert v.maybe.isVisible() and "Smith" in v.text.browser.toPlainText()
    assert not any(b.isEnabled() for b in v.tools if b is not v.area_btn)
    v.maybe.yes.click()
    assert ctl.hub.verdicts_for("OTHER", 7) == {"Smith": "yes"} and v.maybe.undo.isVisible()
    win.page_dlg.close()


def test_pausing_the_deep_read_from_the_signs(window, monkeypatch):
    app, ctl, win = window
    monkeypatch.setattr(dr, "engine_paths", lambda cfg: {"server": "x", "model": "y", "mmproj": "z"})
    ctl._deep_found_at = 0.0
    monkeypatch.setattr(ctl.deep, "can_run", lambda: False)         # nothing is read during the test
    ctl.cfg.update(auto_ocr=True, deep_read=True)
    reading = win.workspace("Capture").reading
    reading.look()
    win.work.open_panel()
    assert win.work.popup.deep_row.isVisible() and win.work.popup.deep.isChecked()
    win.work.popup.deep.click()
    assert ctl.text_level() == "light" and reading.buttons["light"].isChecked()
    assert win.work.popup.deep_row.isVisible() and not win.work.popup.deep.isChecked() and "paused" in win.work.work["deep"]["text"]
    win.work.popup.deep.click()
    assert ctl.text_level() == "deep" and reading.buttons["deep"].isChecked()
    reading.buttons["light"].click()                                # chosen on Take photos: no switch
    win.work.open_panel()
    assert not win.work.popup.deep_row.isVisible()
    win.work.popup.close()


def test_what_was_read_before_a_pause_is_kept(cfg, engine):
    reader = dr.DeepReader(cfg, lambda *_: None, can_run=lambda: False)
    ocr = {"lines": [{"text": "x", "box": [0.1, 0.1, 0.9, 0.15], "conf": 0.1}], "unread": [], "rotation": "none"}
    assert reader.submit("P", 1, engine, ocr)
    done = {"i": 0, "band": reader.jobs[("P", 1)]["chunks"][0], "text": "read", "seconds": 1.0, "tokens": []}
    reader.jobs[("P", 1)]["done"].append(done)
    reader.hold()
    assert not reader.jobs and reader.pending() == 0
    reader.submit("P", 1, engine, ocr)
    assert reader.jobs[("P", 1)]["done"] == [done]
    reader.stop()


def test_a_tag_takes_the_photo_to_its_word(window):
    app, ctl, win = window
    maybe(ctl, "BOOK", 1, ctl.pages[1]["path"])
    win.show_workspace(1)
    ctl.select(1)
    app.processEvents()
    r = win.workspace("Review")
    assert not r.view.zoomed
    r.tabs.setCurrentIndex(1)
    r.text.flow.itemAt(0).widget().click()
    assert r.view.zoomed and r.tabs.currentIndex() == 0


def test_deep_read_now_also_when_the_deep_read_is_off(window, monkeypatch):
    app, ctl, win = window
    monkeypatch.setattr(dr, "engine_paths", lambda cfg: {"server": "x", "model": "y", "mmproj": "z"})
    ctl._deep_found_at = 0.0
    monkeypatch.setattr(ctl.deep, "can_ask", lambda: False)
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], {"lines": [{"text": "x", "box": [0.1, 0.1, 0.9, 0.15], "conf": 0.1}], "readable": 0.1,
                                                "words": 1, "unread": [], "rv": 9})
    ctl.select(1)
    button = win.workspace("Capture").of_page.deep
    win.workspace("Capture").of_page.refresh()
    assert button.isEnabled()
    button.click()
    assert ctl.deep.waiting("BOOK", 1) and ctl.deep.hurried("BOOK", 1) and not button.isEnabled()


def test_pages_turn_both_ways(window):
    app, ctl, win = window
    page = win.workspace("Capture").page
    ctl.select(1)
    was = ctl.pages[1]["rotation"]
    page.back_btn.click()
    assert ctl.pages[1]["rotation"] != was
    page.rot_btn.click()
    assert ctl.pages[1]["rotation"] == was


def test_several_pages_are_selected_only_when_meant(window):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    app, ctl, win = window
    win.show_workspace(1)
    r = win.workspace("Review")
    ctl.select(1)
    app.processEvents()
    at = [r.grid.visualRect(r.grid.model_.index(i)).center() for i in (0, 1)]
    QTest.mousePress(r.grid.viewport(), Qt.MouseButton.LeftButton, pos=at[0])
    QTest.mouseMove(r.grid.viewport(), at[1])
    QTest.mouseRelease(r.grid.viewport(), Qt.MouseButton.LeftButton, pos=at[1])
    assert len(r.grid.selected_pages()) <= 1
    r.grid.selectAll()
    assert r.keep_sel.text().endswith("selected") and not r.keep_sel.isHidden()
    r.grid.clearSelection()
    r.grid.selectionModel().select(r.grid.model_.index(0), r.grid.selectionModel().SelectionFlag.Select)
    r.grid.selectionModel().select(r.grid.model_.index(1), r.grid.selectionModel().SelectionFlag.Select)
    ctl.select(3)                                                   # gone to another page
    assert r.keep_sel.isHidden()


def test_take_photos_shows_the_matches_as_well_as_a_warning(window):
    app, ctl, win = window
    maybe(ctl, "BOOK", 1, ctl.pages[1]["path"])
    ctl.pages[1].update(level="check", codes=["uneven"], advice="Ragged outline")
    cap = win.workspace("Capture")
    ctl.select(2)
    ctl.select(1)
    app.processEvents()
    tag = cap.tags.flow.itemAt(0).widget()
    assert "Ragged" in cap.page.status.text() and "Smith" in tag.text() and tag.isVisible()
    tag.click()
    assert win.page_dlg.isVisible() and win.page_dlg.reader.view.zoomed
    win.page_dlg.close()
