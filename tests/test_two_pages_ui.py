"""Splitting and joining pages in the real window, offscreen, and bringing pages up to date."""
import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2                                        # noqa: E402
import pytest                                     # noqa: E402
from PySide6.QtCore import Qt                     # noqa: E402
from PySide6.QtTest import QTest                  # noqa: E402

from pageturner import ocr                                        # noqa: E402
from pageturner import page_detect                                # noqa: E402
from pageturner.pages import half, load_meta, numbers, page_path, update_meta          # noqa: E402
from test_editing_ui import lines, shown         # noqa: E402
from pageturner.ui.two_pages import second_first, shown_axis  # noqa: E402

TWO = {"axis": "lr", "at": .5}
A, B = half(2, 1), half(2, 2)


def read(ctl, n, texts=("some text",), **more):
    """The reader has read a page."""
    ctl.hub.add("BOOK", n, ctl.pages[n]["path"], {"lines": lines(texts), "readable": .9, "unread": [], "rv": 2, "rotation": "none",
                                                 "engine": "rapidocr", "two": None, **more})
    ctl.ev.put({"type": "match", "prefix": "BOOK", "n": n, "fresh": True})
    ctl._pump()


def work(app, ctl):
    while ctl.eng.do_next():
        pass
    ctl._pump()
    app.processEvents()


@pytest.fixture
def two(review, monkeypatch):
    """Three pages that have been read; the second looks like two. There is room on the disk, however full this computer's is."""
    monkeypatch.setattr("pageturner.ui.up_to_date.shutil.disk_usage", lambda p: type("U", (), {"free": 10 ** 12}))
    app, ctl, win, r = review
    ctl.eng.counter, ctl.eng.last_saved = 4, 3
    ctl.pages[3].update(raw_codes=[])
    ctl.pages[2].update(raw_codes=[])
    read(ctl, 3, ["the last page"])
    read(ctl, 2, ["left right"], two=TWO)
    ctl.select(2)
    app.processEvents()
    return app, ctl, win, r


def test_a_warning_and_a_question_in_review(two):
    app, ctl, win, r = two
    p = ctl.pages[2]
    assert p["codes"] == ["two_pages"] and ctl.tile_level(p) == "check" and ctl.tile_reason(p) == "Two pages?"
    assert r.two_bar.isVisibleTo(r) and "side by side" in r.two_lbl.text()
    assert 2 in ctl.issues()[1] and ctl.suggested() == [2]
    ctl.one_page(2)
    assert not ctl.pages[2]["codes"] and not r.two_bar.isVisibleTo(r) and load_meta(ctl.cfg["base_dir"], "BOOK", 2)["one_page"]
    read(ctl, 2, two=TWO)                                                 # read again: not asked again
    assert not ctl.suggested()


def test_keeping_the_page_or_the_piece_setting_clears_the_warning(two):
    app, ctl, win, r = two
    ctl.set_piece_setting("ignore", ["two_pages"])
    assert not ctl.pages[2]["codes"]
    ctl.set_piece_setting("ignore", [])
    assert ctl.pages[2]["codes"]
    ctl.keep(2)
    assert ctl.pages[2]["level"] == "ok" and not ctl.suggested() and not r.two_bar.isVisibleTo(r)


def test_splitting_in_review_and_undoing_it(two):
    app, ctl, win, r = two
    said, uid2, uid3 = [], ctl.uid(2, create=True), ctl.uid(3, create=True)
    ctl.toast.connect(lambda text, undo: said.append((text, undo)))
    ctl.update_notes(3, note="about the last page")
    ctl.start_item(3, "The last item")
    ctl.select(2)
    r.notes.note.setPlainText("typed and not saved yet")
    assert ctl.split_page(2)
    assert sorted(ctl.pages) == [1, A, 3] and ctl.pages[A]["n"] == A and ctl.pages[A]["path"].endswith("BOOK_0002_1.jpg") and ctl.sel == A
    work(app, ctl)
    assert sorted(ctl.pages) == [1, A, B, 3] and ctl.pages[B]["halves"] and ctl.hub.get("BOOK", A) is None and ctl.sel == A
    assert ctl.uid(A) == uid2 and ctl.entry(A)["note"] == "typed and not saved yet" and ctl.notes.doc("BOOK")["pages"][uid2]["n"] == A
    # the page after it is as it was
    assert shown(ctl, 3) == ["the last page"] and ctl.uid(3) == uid3 and ctl.entry(3)["note"] == "about the last page" and ctl.item_at(3)
    assert not ctl.can_split(A) and ctl.can_join(B) and ctl.eng.counter == 4
    text, undo = said[-1]
    assert text == "Page 2 split into 2_1 and 2_2"
    undo()
    work(app, ctl)
    assert sorted(ctl.pages) == [1, 2, 3] and ctl.sel == 2 and ctl.uid(2) == uid2 and ctl.eng.counter == 4
    assert ctl.entry(2)["note"] == "typed and not saved yet" and not ctl.pages[2]["halves"] and ctl.pages[2]["one_page"]


def test_halves_in_the_window(two):
    """Going through the pages, picking one in the strip and in the activity list, citing, and the lists for Excel."""
    app, ctl, win, r = two
    ctl.split_page(2)
    work(app, ctl)
    read(ctl, B, ["right half"])
    ctl.select(1)
    seen = []
    for _ in range(3):
        ctl.step_page(1)
        app.processEvents()
        seen.append((ctl.sel, r.page.n))
    assert seen == [(A, A), (B, B), (3, 3)] and ctl.beside(B) == [3, A] and ctl.beside(1) == [A] and ctl.beside(3) == [B]
    from pageturner.ui.widgets.activity_log import ActivityLog
    log, clicked = ActivityLog(), []
    log.page_clicked.connect(ctl.select)
    log.other_page_clicked.connect(lambda piece, n: clicked.append((piece, n)))
    for text, page in (("Page 2_2: check it", B), ("Page 2 saved.", A), ("Page 3 saved.", 3)):      # 2 is now 2_1
        log.add(text)
        log._clicked(log.list.item(log.list.count() - 1))
        assert ctl.sel == page
    log.add("In OTHER, page 4_1: the deep read found it")
    log._clicked(log.list.item(log.list.count() - 1))
    assert clicked == [("OTHER", half(4, 1))]
    assert ctl.citation_for([A]).endswith("image 2_1") and ctl.citation_for([1, A, B, 3]).endswith("images 1\u20133")
    ctl.hub.write_csvs()
    with open(os.path.join(ctl.cfg["base_dir"], "ocr_pages.csv"), encoding="utf-8-sig") as f:
        assert "BOOK,2_2,BOOK_0002_2.jpg" in f.read()
    ctl.select(B)
    ctl.rotate(B)
    ctl.keep(B)
    ctl.discard(B)
    assert sorted(ctl.pages) == [1, A, 3] and load_meta(ctl.cfg["base_dir"], "BOOK", A)["rotation"] == "none"


def test_the_text_is_still_right_after_a_restart(two):
    from pageturner.results import Results
    app, ctl, win, r = two
    ctl.split_page(2)
    work(app, ctl)
    read(ctl, B, ["right half"])
    ctl.update_notes(B, note="x")
    again = Results(ctl.cfg)
    again.load_saved()
    assert {n: pg["ocr"]["lines"][0]["text"] for (_p, n), pg in again.pages.items() if n != 1} == {B: "right half", 3: "the last page"}
    assert again.get("BOOK", B)["n"] == B and again.get("BOOK", B)["file"] == "BOOK_0002_2.jpg"
    ctl._load_pages()
    assert sorted(ctl.pages) == [1, A, B, 3] and str(max(k for k in ctl.pages if k < 3)) == "2_2" and ctl._uids_of("BOOK")[B] == ctl.uid(B)
    ctl.eng.prefix = "OTHER"                                              # the same from its files, when another piece is open
    assert ctl._uids_of("BOOK")[B] == load_meta(ctl.cfg["base_dir"], "BOOK", B)["uid"]
    ctl.eng.prefix = "BOOK"


def test_a_reading_that_comes_in_late_is_not_used(two):
    app, ctl, win, r = two
    path = ctl.pages[2]["path"]
    ctl.queued.add(("BOOK", 2))
    ctl.photo_read[("BOOK", 2)] = ctl._taken(path)
    ctl.split_page(2)
    work(app, ctl)
    ctl._on_ocr(("BOOK", 2, path), {"lines": lines(["old"]), "readable": 1, "rotation": "none"}, None)
    ctl._on_deep("BOOK", 2, {"lines": [], "chunks": []})
    assert ctl.hub.get("BOOK", 2) is None and ctl.hub.get("BOOK", A) is None


def test_a_page_is_not_split_twice(two):
    app, ctl, win, r = two
    assert ctl.split_page(2) and not ctl.split_page(A)                    # it is still being done
    while ctl.eng.do_next():                                              # done, but the window has not heard of it yet
        pass
    assert not ctl.split_page(A)
    work(app, ctl)
    assert sorted(ctl.pages) == [1, A, B, 3] and ctl.eng.counter == 4


def test_not_while_a_photo_is_worked_on(two):
    app, ctl, win, r = two
    ctl.eng.jobs.put(("__nothing__",))
    assert not ctl.split_page(2) and sorted(ctl.pages) == [1, 2, 3] and shown(ctl, 3) == ["the last page"]
    ctl.eng.jobs.get_nowait()
    ctl.exporting = True
    assert not ctl.split_page(2)
    ctl.exporting = False
    assert ctl.split_page(2)


def test_automatic_splitting_while_you_carry_on(two):
    app, ctl, win, r = two
    said, typed = [], []
    ctl.log.connect(lambda text, _level: said.append(text))
    ctl.numbers_changing.connect(lambda: typed.append(1))
    ctl.cfg["two_pages"] = "auto"
    ctl.pages[2]["auto_split"] = ctl.pages[3]["auto_split"] = True
    ctl.eng.running, ctl.eng.counter = True, 4
    with ctl.eng.capture_lock:                                            # a photo is being taken
        read(ctl, 2, two=TWO)
        ctl._second()
        assert ctl.to_split == {2} and sorted(ctl.pages) == [1, 2, 3] and not typed      # and what you are doing is not disturbed
    ctl._second()
    work(app, ctl)
    assert sorted(ctl.pages) == [1, A, B, 3] and not ctl.to_split and any("is now pages 2_1 and 2_2" in t for t in said)
    read(ctl, 3, two=TWO)                                                 # straight away
    work(app, ctl)
    c, d = half(3, 1), half(3, 2)
    assert sorted(ctl.pages) == [1, A, B, c, d] and not ctl.to_split and ctl.eng.counter == 4 and ctl.eng.running
    assert [load_meta(ctl.cfg["base_dir"], "BOOK", n)["pages"] for n in (A, B, c, d)] == [[A, B], [A, B], [c, d], [c, d]]


def test_the_button_for_automatic_splitting(window):
    app, ctl, win = window
    bar = win.workspace("Capture").actions
    auto = bar.lay_b[0][0]
    assert not auto.isVisibleTo(bar)
    ctl.cfg.update(two_pages="auto", layout_auto=True)
    bar.refresh()
    assert auto.isVisibleTo(bar) and auto.isChecked()
    for width in (1280, 1366):
        win.resize(width, 720)
        app.processEvents()
        assert bar.layout().sizeHint().width() <= bar.width() and win.width() == width
    bar.lay_b[1][0].click()
    assert not ctl.cfg["layout_auto"] and not ctl.cfg["split_spread"]
    auto.click()
    assert ctl.cfg["layout_auto"] and not ctl.cfg["split_spread"]


@pytest.mark.parametrize("rotation, axis, shown_as, swapped", [("none", "lr", "lr", False), ("180", "lr", "lr", True), ("cw", "lr", "tb", False),
                                                               ("ccw", "lr", "tb", True), ("cw", "tb", "lr", True), ("ccw", "tb", "lr", False)])
def test_the_first_page_is_the_one_that_comes_first_as_shown(rotation, axis, shown_as, swapped):
    from pageturner.geometry import turn
    assert shown_axis(axis, rotation) == shown_as and shown_axis(shown_as, rotation) == axis and second_first(axis, rotation) == swapped
    first, second = ((.25, .5), (.75, .5)) if axis == "lr" else ((.5, .25), (.5, .75))
    i = 0 if shown_as == "lr" else 1
    assert (turn(*first, rotation)[i] > turn(*second, rotation)[i]) == swapped


def test_choosing_where_to_split(two):
    from PySide6.QtWidgets import QLabel
    from pageturner.ui.split_dialog import SplitDialog
    app, ctl, win, r = two
    ctl.pages[2].update(rotation="180", rotation_set=True)
    update_meta(ctl.cfg["base_dir"], "BOOK", 2, rotation="180", rotation_set=True)
    d = SplitDialog(ctl, 2)
    assert any("2_1 and 2_2" in w.text() for w in d.findChildren(QLabel))
    assert d.how.checkedButton().text() == "Side by side"
    d.show()
    assert not d.grab().isNull()                                          # drawn without an error
    d.photo.set_at(.3)                                                    # as shown, upside down: .7 of the photo
    d._go()
    work(app, ctl)
    m = load_meta(ctl.cfg["base_dir"], "BOOK", A)
    assert abs(m["split_at"] - .7) < .001 and m["side"] == "second" and m["fold"] and m["pages"] == [B, A]


def test_pages_read_before_are_looked_at_too(two, monkeypatch):
    app, ctl, win, r = two
    pg = ctl.hub.get("BOOK", 3)
    del pg["ocr"]["two"]
    ctl.pages[3]["original"] = ctl.pages[2]["original"]
    monkeypatch.setattr(page_detect, "two_pages", lambda img, read: TWO)

    class Now:
        def __init__(self, target, **_k):
            self.start = target
    monkeypatch.setattr("pageturner.ui.two_pages.threading.Thread", Now)
    ctl.look_for_two()
    ctl._pump()
    assert ctl.pages[3]["two"] == TWO and ctl.suggested() == [1, 2, 3]


# ---------------------------------------------------------------- up to date
def test_what_an_older_version_did(two, monkeypatch):
    app, ctl, win, r = two
    assert ctl.outdated() == {"crop": [], "text": [], "deep": []}
    monkeypatch.setattr(page_detect, "VERSION", page_detect.VERSION + 1)
    ctl.hub.get("BOOK", 3)["ocr"]["reader"] = "rapidocr 1.0"
    ctl.hub.get("BOOK", 2)["ocr"]["reader"] = ocr.reader_name("rapidocr")
    ctl._load_pages()
    out = ctl.outdated()
    assert out["crop"] == [("BOOK", n) for n in ctl.eng.redetect_candidates(ctl.pages)] and out["text"] == [("BOOK", 3)]
    said = []
    monkeypatch.setattr(ctl, "_log", lambda text, level="info": said.append(text))
    ctl.said_outdated.clear()
    ctl.say_if_outdated()
    ctl.say_if_outdated()
    assert len(said) == 1 and "3 pages were cropped and 1 page was read" in said[0]
    from pageturner.ui.up_to_date import UpToDateDialog
    d = UpToDateDialog(ctl)
    assert not d.go.isEnabled() and "3 photos" in d.boxes["crop"].text() and d.undo.isHidden() and d.look.isEnabled()
    d.which.setCurrentIndex(1)                                            # only those done by an older version
    assert "1 page" in d.boxes["text"].text() and not d.boxes["deep"].isEnabled()
    d.boxes["crop"].setChecked(True)                                      # they are read again as well, and it says so
    assert d.boxes["text"].isChecked() and not d.boxes["text"].isEnabled()
    sent, crops = [], []
    monkeypatch.setattr(ctl.svc, "submit", lambda prefix, n, *a, **k: sent.append(n))
    monkeypatch.setattr(ctl, "redetect_all", crops.append)
    d.boxes["crop"].setChecked(False)
    assert not d.go.isEnabled() and d.boxes["text"].isEnabled()
    d.boxes["text"].setChecked(True)
    d._go()
    assert sent == [3] and not crops and shown(ctl, 3) == ["the last page"]              # the present text stays until then
    d = UpToDateDialog(ctl)
    assert not d.go.isEnabled() and "2 pages" not in d.boxes["crop"].text()
    d.boxes["crop"].setChecked(True)
    d._go()
    assert crops == [{"BOOK": [1, 2, 3]}] and sent == [3]                                          # read again anyway once they are cropped


def test_a_crop_set_by_hand_is_never_out_of_date(two, monkeypatch):
    app, ctl, win, r = two
    monkeypatch.setattr(page_detect, "VERSION", 99)
    assert ctl.crop_outdated({"original": "x"}) and not ctl.crop_outdated({"original": "x", "manual_quad": True})
    assert not ctl.crop_outdated({"original": "x", "whole": True, "cropped": False}) and not ctl.crop_outdated({})


@pytest.fixture
def pieces(two):
    """The same, with a second piece of one page that is not open and has been read."""
    import shutil
    from pathlib import Path
    app, ctl, win, r = two
    base = Path(ctl.cfg["base_dir"])
    (base / "OTHER" / "_originals").mkdir(parents=True)
    shutil.copy(ctl.pages[1]["path"], page_path(base, "OTHER", 1))
    m = load_meta(base, "BOOK", 1)
    shutil.copy(base / "BOOK" / m["original"], base / "OTHER" / "_originals" / "OTHER_0001.jpg")
    update_meta(base, "OTHER", 1, **{**m, "original": "_originals/OTHER_0001.jpg", "made": 1, "uid": "other1"})
    ctl.hub.add("OTHER", 1, page_path(base, "OTHER", 1), {"lines": lines(["other text"]), "readable": .9, "unread": [], "rv": 2,
                                                          "rotation": "none", "engine": "rapidocr", "two": None})
    return app, ctl, win, base


def done(app, ctl):
    ctl._redetect_thread.join(120)                                       # it takes long when the computer is busy
    ctl._pump()
    app.processEvents()
    assert not ctl.redetecting


def test_cropping_every_piece_again(pieces, monkeypatch):
    from pageturner.ui.up_to_date import UpToDateDialog
    app, ctl, win, base = pieces
    sent, ctl.cfg["auto_ocr"] = [], True
    monkeypatch.setattr(ctl.svc, "submit", lambda prefix, n, *a, **k: sent.append((prefix, n)))
    before = page_path(base, "OTHER", 1).read_bytes()
    d = UpToDateDialog(ctl)
    d.which.setCurrentIndex(1)
    assert not d.boxes["crop"].isEnabled() and "None" in d.tips["crop"].text()              # nothing to do in the open piece
    d.where.setCurrentIndex(1)
    assert "1 photo" in d.boxes["crop"].text() and "GB" in d.tips["crop"].text()
    d.which.setCurrentIndex(0)
    pg = ctl.hub.pages.pop(("BOOK", 1))                                   # never read: counted as well
    d._count()
    assert "4 pages" in d.boxes["text"].text() and "1 of them has no text" in d.tips["text"].text()
    d.boxes["crop"].setChecked(True)
    assert "4 photos" in d.boxes["crop"].text() and "4 pages" in d.boxes["text"].text()
    ctl.hub.pages[("BOOK", 1)] = pg
    d.show()
    app.processEvents()
    assert all(t.height() >= t.heightForWidth(t.width()) for t in d.tips.values())        # none of it is cut off
    d._go()
    assert ctl.redetecting and ctl._wait_for_redetect() and win.work.work["crop"]["on"] and "of 4 done" in win.work.status()
    QTest.mouseClick(win.work, Qt.MouseButton.LeftButton)
    assert win.work.popup.isVisible() and win.work.popup.stop.isVisible() and "of 4 done" in win.work.popup.text.text()
    done(app, ctl)
    assert not win.work.popup.stop.isVisible() and not win.work.work["crop"]["on"] and "Cropping again: nothing" in win.work.popup.text.text()
    win.work.popup.close()
    assert load_meta(base, "OTHER", 1)["made"] == page_detect.VERSION
    assert sent == [("BOOK", 1), ("BOOK", 2), ("BOOK", 3), ("OTHER", 1)]  # the open piece first, and all of it is read again
    assert ctl.hub.get("OTHER", 1) is None and ctl.outdated(all_pieces=True)["crop"] == []
    sent.clear()
    d = UpToDateDialog(ctl)
    assert not d.undo.isHidden()
    d.undo.click()
    assert win.work.work["crop"]["on"] and not win.work.can_stop()
    done(app, ctl)
    assert page_path(base, "OTHER", 1).read_bytes() == before and load_meta(base, "OTHER", 1)["made"] == 1 and len(sent) == 4
    assert sorted(ctl.pages) == [1, 2, 3]


@pytest.mark.parametrize("auto", [True, False])
def test_deep_read_can_be_switched_on_where_pages_are_done_again(pieces, monkeypatch, auto):
    from pageturner.ui.up_to_date import UpToDateDialog
    app, ctl, win, base = pieces
    monkeypatch.setattr(ctl, "_deep_installed", lambda: True)
    asked = []
    monkeypatch.setattr(ctl.deep, "submit", lambda prefix, n, *a, **k: asked.append((prefix, n)))
    ctl.cfg.update(auto_ocr=auto, deep_read=False)
    d = UpToDateDialog(ctl)
    deep = d.boxes["deep"]
    assert not deep.isEnabled() and d.deep_switch.isEnabled() and not d.deep_switch.isChecked() and "Switch deep read on" in d.tips["deep"].text()
    d.boxes["text"].setChecked(True)
    assert not deep.isChecked() and "deep read" not in d.tips["text"].text()
    d.deep_switch.click()                                                 # what was ticked stays, and the deep read goes with it
    assert ctl.cfg["deep_read"] and ctl.cfg["auto_ocr"] == auto and d.boxes["text"].isChecked() and deep.isChecked()
    for n in (1, 2, 3):
        ctl.hub.get("BOOK", n)["deep"] = {"chunks": [], "lines": [], "v": 99}                # nothing hard was on them, but they are read anew
    d._count()
    d.boxes["text"].setChecked(True)
    assert deep.isChecked() and not deep.isEnabled() and "as soon as" in d.tips["deep"].text() and "0" not in deep.text()
    d.boxes["text"].setChecked(False)
    assert not deep.isChecked() and not deep.isEnabled() and "None" in d.tips["deep"].text()
    for n in (1, 2, 3):
        del ctl.hub.get("BOOK", n)["deep"]
    d._count()
    assert not deep.isChecked() and deep.isEnabled() and "3 pages" in deep.text()       # though they have never been deep read
    d.deep_switch.click()
    assert not ctl.cfg["deep_read"] and ctl.cfg["auto_ocr"] == auto and not deep.isEnabled() and not d.go.isEnabled()
    d.deep_switch.click()
    d.where.setCurrentIndex(1)
    assert "4 pages" in deep.text()
    deep.setChecked(True)
    asked.clear()
    d._go()
    assert sorted(asked) == [("BOOK", 1), ("BOOK", 2), ("BOOK", 3), ("OTHER", 1)]


def test_reading_again_waits_its_turn_and_can_be_stopped(pieces, monkeypatch):
    app, ctl, win, base = pieces
    ctl.cfg["redo_threads"], sent = 2, []
    waiting = {}                                                          # as the reader: it has what it was sent until answer()

    def submit(prefix, n, path, **k):
        sent.append((prefix, n, k.get("threads", 0)))
        waiting[(prefix, n)] = str(path)

    def answer(key):
        ctl._on_ocr((*key, waiting.pop(key)), {"lines": lines(["new"]), "readable": .9, "unread": [], "rv": 2, "rotation": "none", "engine": "rapidocr",
                                              "two": None, "seconds": 1}, None)
        ctl._pump()
    monkeypatch.setattr(type(ctl.svc), "pending", property(lambda _s: len(waiting)))
    monkeypatch.setattr(ctl.svc, "submit", submit)
    ctl.settled = 0
    ctl.deep.jobs[("OTHER", 1)] = {}
    assert ctl._deep_can_run()
    ctl.bring_up_to_date(text=ctl.outdated(every=True, all_pieces=True)["text"])
    assert win.redo_win.isVisible() and "0 of 4 pages" in win.redo_win.says.text() and win.redo_win.stop.text() == "Stop reading"
    assert sent == [("BOOK", 1, 2), ("BOOK", 2, 2)] and not ctl._deep_can_run() and ("OTHER", 1) not in ctl.deep.jobs
    assert ctl.ocr_waiting == 4 and ctl.page_queue(3)["fast"] == 2
    ctl.submit_ocr("BOOK", 9, "new.jpg", force=True)                      # a new photo is before the rest, and with all of the computer
    win.redo_win.threads.setValue(1)
    answer(("BOOK", 1))
    answer(("BOOK", 2))
    assert sent[2:] == [("BOOK", 9, 0), ("BOOK", 3, 1)] and "2 of 4" in (win.redo_win.refresh() and win.redo_win.says.text())
    win.redo_win.hide()
    monkeypatch.setattr("pageturner.ui.main_window.UpToDateDialog.exec", lambda self: self._see())
    win._again()                                                          # See progress, in the window the menu opens
    assert win.redo_win.isVisible() and win.work.can_stop()
    win.redo_win.stop.click()
    assert not ctl.again_wait and not win.work.can_stop() and ("OTHER", 1) not in ctl.queued
    answer(("BOOK", 9)) if ("BOOK", 9) in waiting else None
    answer(("BOOK", 3))
    ctl._second()
    assert len(sent) == 4 and ctl.redo_state() is None and not win.redo_win.isVisible() and ctl._deep_can_run()
    assert shown(ctl, 3) == ["new"] and ctl.hub.get("OTHER", 1)["ocr"]["lines"][0]["text"] == "other text"


def test_the_counts_of_pages_read_again_agree(pieces, monkeypatch):
    app, ctl, win, base = pieces
    waiting, better = {}, [("BOOK", 1), ("BOOK", 3)]

    def tidy(prefix, n, *_a):                                             # these are cropped better once they have been read
        return (prefix, n) in better and not better.remove((prefix, n))

    def answer(key):
        ctl._on_ocr((*key, waiting.pop(key)), {"lines": lines(["new"]), "readable": .9, "unread": [], "rv": 2, "rotation": "none", "engine": "rapidocr",
                                              "two": None, "seconds": 1}, None)
        ctl._pump()
    monkeypatch.setattr(type(ctl.svc), "pending", property(lambda _s: len(waiting)))
    monkeypatch.setattr(ctl.svc, "submit", lambda prefix, n, path, **k: waiting.update({(prefix, n): str(path)}))
    monkeypatch.setattr(ctl.eng, "tidy", tidy)

    def says(words):
        ctl.work.emit(ctl.work_list())
        return words in win.redo_win.says.text().replace("</b>", "") and words in win.work.work["read"]["text"]
    ctl.bring_up_to_date(text=ctl.outdated(every=True, all_pieces=True)["text"])
    assert says("Reading again: 0 of 4 pages done, under a minute left")
    answer(("BOOK", 1))
    assert says("0 of 4 pages")                                           # it is to be read once more
    ctl._on_saved("BOOK", 1, ctl.pages[1]["path"], "ok", [])
    assert says("0 of 4 pages")                                           # and is not a fifth page
    answer(("BOOK", 2))
    assert says("1 of 4 pages")
    ctl.submit_ocr("BOOK", 9, "new.jpg", force=True)
    assert says("1 of 4 pages") and "Also 1 other page to read" in win.work.work["read"]["text"]
    for _ in range(9):
        for key in list(waiting):
            answer(key)
        if ("BOOK", 3) in ctl.again_level:
            ctl._on_saved("BOOK", 3, ctl.pages[3]["path"], "ok", [])
            assert ctl.redo_state()["total"] == 4
    assert ctl.redo_state() is None and not better and "Reading again" not in ctl.work_list()[1]["text"]


def test_stopping_before_cropped_pages_are_read(pieces, monkeypatch):
    app, ctl, win, base = pieces
    sent = []
    monkeypatch.setattr(ctl.svc, "submit", lambda prefix, n, *a, **k: sent.append((prefix, n)))
    monkeypatch.setattr(ctl.svc, "broken", True)                          # nothing is handed over yet
    was = cv2.getNumThreads()
    ctl.bring_up_to_date(crop=[("BOOK", 1), ("BOOK", 2)])
    assert not ctl._deep_can_run() and win.redo_win.isVisible() and win.redo_win.stop.text() == "Stop cropping"
    done(app, ctl)
    assert not sent and len(ctl.again_wait) == 2 and cv2.getNumThreads() == was
    ctl.stop_redoing()
    monkeypatch.setattr(ctl.svc, "broken", False)
    ctl.ocr_backlog(quiet=True)                                           # by itself it leaves them alone
    assert not sent
    ctl.ocr_backlog()                                                     # asked for
    assert sent == [("BOOK", 1), ("BOOK", 2)]


def test_cropping_again_can_be_stopped_and_needs_room(pieces, monkeypatch):
    app, ctl, win, base = pieces
    said, real = [], ctl.eng.process
    ctl.log.connect(lambda text, _level: said.append(text))

    started, go_on = threading.Event(), threading.Event()

    def held(*a, **k):
        started.set()
        go_on.wait(20)
        real(*a, **k)
    monkeypatch.setattr(ctl.eng, "process", held)
    crop = ctl.outdated(every=True, all_pieces=True)["crop"]
    assert crop == [("BOOK", 1), ("BOOK", 2), ("BOOK", 3), ("OTHER", 1)]
    ctl.bring_up_to_date(crop=crop)
    assert started.wait(20)                                               # it is on the first photo
    win.work.popup.stop.click()
    assert "Stopping after this one" in win.work.status() and not win.work.can_stop()
    go_on.set()
    done(app, ctl)
    assert any("on 1 photo(s) of 4. You stopped it" in t for t in said) and load_meta(base, "OTHER", 1)["made"] == 1
    monkeypatch.setattr("pageturner.ui.up_to_date.shutil.disk_usage", lambda p: type("U", (), {"free": 10 ** 8}))
    ctl.bring_up_to_date(crop=crop)
    ctl._pump()
    assert not ctl.redetecting and any("Not started" in t for t in said) and numbers(base, "BOOK") == {1, 2, 3}


def test_crops_made_by_hand_are_only_replaced_if_asked(pieces, monkeypatch):
    from pageturner.ui.up_to_date import UpToDateDialog
    app, ctl, win, base = pieces
    monkeypatch.setattr(ctl.svc, "submit", lambda *a, **k: None)
    img = cv2.imread(str(ctl.eng.original_of(1)))
    h, w = img.shape[:2]
    ctl.eng.process("BOOK", 1, str(ctl.eng.original_of(1)), None, True, quad=[[20, 20], [w / 2, 20], [w / 2, h / 2], [20, h / 2]])
    ctl.eng.process("BOOK", 2, str(ctl.eng.original_of(2)), None, True, crop=False)
    ctl._pump()
    small, whole = page_path(base, "BOOK", 1).read_bytes(), page_path(base, "BOOK", 2).read_bytes()
    d = UpToDateDialog(ctl)
    assert not d.by_hand.isChecked() and "2 photos" in d.by_hand.text() and "2 photos" in d.boxes["crop"].text()      # not page 1; the whole photo stays whole
    d.boxes["crop"].setChecked(True)
    d._go()
    done(app, ctl)
    assert page_path(base, "BOOK", 1).read_bytes() == small and page_path(base, "BOOK", 2).read_bytes() == whole
    d = UpToDateDialog(ctl)
    assert not d.by_hand.isChecked()                                      # off each time
    d.by_hand.click()
    assert d.boxes["crop"].isChecked() and "3 photos" in d.boxes["crop"].text() and d.boxes["text"].isChecked()
    d.by_hand.click()
    assert "2 photos" in d.boxes["crop"].text() and d.boxes["crop"].isChecked()
    d.by_hand.click()
    d._go()
    done(app, ctl)
    one, two_ = load_meta(base, "BOOK", 1), load_meta(base, "BOOK", 2)
    assert not one["manual_quad"] and one["cropped"] and not two_["whole"] and two_["cropped"]
    assert page_path(base, "BOOK", 1).read_bytes() != small and page_path(base, "BOOK", 2).read_bytes() != whole
    d = UpToDateDialog(ctl)
    assert not d.by_hand.isEnabled() and "none" in d.by_hand.text()
    ctl.undo_redetect()
    done(app, ctl)
    assert page_path(base, "BOOK", 1).read_bytes() == small and load_meta(base, "BOOK", 1)["manual_quad"] and load_meta(base, "BOOK", 2)["whole"]


def test_hand_made_crops_by_an_older_version(two, monkeypatch):
    app, ctl, win, r = two
    monkeypatch.setattr(page_detect, "VERSION", 99)
    for m in ({"manual_quad": True}, {"whole": True, "cropped": False}, {"whole_file": True}):
        assert ctl.crop_outdated({"original": "x", **m}, by_hand=True) and not ctl.crop_outdated({"original": "x", "made": 99, "looked": True, **m}, by_hand=True)


def test_more_can_be_added_while_pages_are_read(pieces, monkeypatch):
    from pageturner.ui import main_window
    from pageturner.ui.up_to_date import UpToDateDialog
    app, ctl, win, base = pieces
    sent = []
    monkeypatch.setattr(ctl.svc, "submit", lambda prefix, n, *a, **k: sent.append((prefix, n)))
    monkeypatch.setattr(type(ctl.svc), "pending", property(lambda self: len(sent)))            # they stay with the reader
    ctl.hub.pages.pop(("BOOK", 2))
    ctl.hub.pages.pop(("OTHER", 1))
    assert ctl.never_read() == [("BOOK", 2)] and ctl.never_read(True) == [("BOOK", 2), ("OTHER", 1)]
    d = UpToDateDialog(ctl)
    assert d.now.isHidden() and "3 pages" in d.boxes["text"].text() and "1 of them has no text" in d.tips["text"].text()
    d.which.setCurrentIndex(d.which.findData("unread"))
    d.where.setCurrentIndex(1)
    assert "2 pages" in d.which.currentText() and "2 pages" in d.boxes["text"].text() and not d.boxes["crop"].isEnabled()
    ctl.read_again({("BOOK", 1): None, ("BOOK", 3): None, ("OTHER", 1): None})
    assert sent == [("BOOK", 1), ("BOOK", 3)] and ctl.redo_state()["step"] == "read"
    shown_ = []

    def choose(self):
        shown_.append(self.now_says.text())
        assert not self.now.isHidden() and "Only the 1 page with" in self.which.itemText(2)      # the other one is waiting already
        self.where.setCurrentIndex(1)
        self.boxes["text"].setChecked(True)
        self._go()
    monkeypatch.setattr(main_window.UpToDateDialog, "exec", choose)
    win._again()                                                          # the choices, not only how far it is
    assert "0 of 3 pages done" in shown_[0] and ctl.redo_state()["total"] == 4
    assert set(ctl.again_wait) | set(sent) == {("BOOK", 1), ("BOOK", 2), ("BOOK", 3), ("OTHER", 1)}
    monkeypatch.setattr(main_window.UpToDateDialog, "exec", lambda self: self._see())
    win.redo_win.hide()
    win._again()
    assert win.redo_win.isVisible()
    ctl.stop_redoing()
    assert ("BOOK", 2) in ctl.never_read(True, idle=True)                 # offered again


def test_cropping_while_pages_are_read(pieces, monkeypatch):
    app, ctl, win, base = pieces
    sent = []
    monkeypatch.setattr(ctl.svc, "submit", lambda prefix, n, *a, **k: sent.append((prefix, n)))
    monkeypatch.setattr(type(ctl.svc), "pending", property(lambda self: 0 if not sent else 2))
    ctl.read_again({("BOOK", n): None for n in (1, 2, 3)})
    ctl.bring_up_to_date(crop=[("BOOK", 1), ("OTHER", 1)])
    done(app, ctl)
    assert set(ctl.again_wait) | set(sent) == {("BOOK", 1), ("BOOK", 2), ("BOOK", 3), ("OTHER", 1)} and ctl.redo_state()["total"] == 4


def test_the_counts_wait_for_the_saved_text(two):
    from pageturner.ui.up_to_date import UpToDateDialog
    app, ctl, win, r = two
    ctl.hub.loading = True
    d = UpToDateDialog(ctl)
    assert d.which.findData("unread") < 0
    ctl.hub.pages.pop((ctl.eng.prefix, 1))
    assert not d.boxes["text"].isEnabled() and "being loaded" in d.now_says.text() and not d.now.isHidden()
    ctl.hub.loading = False
    ctl.work.emit(ctl.work_list())
    assert d.boxes["text"].isEnabled() and d.now.isHidden() and "Only the 1 page with" in d.which.itemText(d.which.findData("unread"))


def test_what_there_is_to_review_in_other_pieces(pieces):
    app, ctl, win, base = pieces
    r = win.workspace("Review")

    def count():
        def wait():
            for _ in range(1000):
                ctl._pump()
                if not ctl._counting and not ctl.hub.loading:
                    return
                time.sleep(.01)
        wait()                                                           # Review counts by itself too
        assert ctl.count_elsewhere() and not ctl.count_elsewhere()       # one at a time
        wait()
        by = ctl.elsewhere_found["OTHER"]
        return {k: by[k] for k in ("problem", "check", "maybe") if by[k]}

    def read(readable):
        ctl.hub.add("OTHER", 1, page_path(base, "OTHER", 1), {"lines": lines(["other text"]), "readable": readable, "unread": [], "rv": 2,
                                                              "rotation": "none", "engine": "rapidocr", "two": None})
    update_meta(base, "OTHER", 1, codes=[], approved=False)
    assert count() == {}
    ctl.hub.pages.pop(("BOOK", 1), None)
    for p in ctl.pages.values():                                          # nothing in the open piece, to begin with
        p.update(level="ok", approved=True, ocr_status="NONE")
    assert r.totals.table.isHidden()
    r.totals.bar.click()
    assert not r.totals.table.isHidden() and ctl.cfg["all_pieces_open"]

    def cell(piece, column):
        """The row and column of it, and what it says."""
        r.totals.refresh()
        row, col = r.totals.pieces.index(piece), next(c for c in range(9) if r.totals.table.horizontalHeaderItem(c).text() == column)
        return row, col, r.totals.table.item(row, col).text()
    assert r.totals.read.text().startswith(f"2 pieces \u00b7 {len(ctl.pages) + 1} pages") and "to retake" not in r.totals.read.text()
    assert cell("OTHER", "Pages")[2] == "1" and cell("OTHER", "To check")[2] == "0" and r.totals.pieces[0] == "BOOK"        # the open piece first
    before = ctl.elsewhere_found["OTHER"]
    assert (before["pages"], before["read"], before["deep"]) == (1, 1, 0)
    read(.1)
    assert count() == {"check": [1]}
    assert cell("OTHER", "To check")[2] == "1"
    update_meta(base, "OTHER", 1, codes=["cut_left"])
    assert count()["problem"] == [1] and cell("OTHER", "To retake")[2] == "1" and "1 to retake" in r.totals.read.text()
    win.show_workspace(win.workspaces.index(r))
    r.totals.press(*cell("BOOK", "To retake")[:2])                        # none: nothing happens
    assert ctl.eng.prefix == "BOOK"
    r.totals.press(*cell("OTHER", "To retake")[:2])
    ctl._pump()
    app.processEvents()
    assert ctl.eng.prefix == "OTHER" and ctl.sel == 1 and r.view.caption == "Page 1 / 1"
    assert cell("OTHER", "Piece")[::2] == (0, "OTHER  (open)")
    r.totals.press(*cell("BOOK", "Piece")[:2])                            # its name opens it
    ctl._pump()
    app.processEvents()
    assert ctl.eng.prefix == "BOOK"
    r.totals.press(*cell("OTHER", "To retake")[:2])
    ctl._pump()
    app.processEvents()
    assert ctl.issues() == ([1], [])                                      # the same as was counted
    update_meta(base, "OTHER", 1, approved=True)
    assert count() == {}
