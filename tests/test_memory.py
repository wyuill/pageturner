"""When the computer has no memory left for a moment: try again, say which page of which piece, and offer it again."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2                                        # noqa: E402
import pytest                                     # noqa: E402

from pageturner import engine as E                                # noqa: E402
from pageturner.image_checks import in_words, short_of_memory          # noqa: E402
from pageturner.pages import load_meta, page_path, update_meta         # noqa: E402
from test_two_pages_ui import done, pieces, two             # noqa: E402,F401
from pageturner.ui.widgets.activity_log import ActivityLog             # noqa: E402


def full():
    e = cv2.error("OpenCV(5.1.0) alloc.cpp: error: (-4:Insufficient memory) Failed to allocate 37601280 bytes in function 'OutOfMemoryError'")
    e.code = -4
    return e


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(E, "WAITS", (0, 0, 0))


def fail(monkeypatch, eng, times, error=full):
    """The next times pages are cropped it goes wrong. Returns the pages tried."""
    real, tried = eng.process, []

    def process(prefix, n, *a, **k):
        tried.append((prefix, n))
        if len(tried) <= times:
            raise error()
        return real(prefix, n, *a, **k)
    monkeypatch.setattr(eng, "process", process)
    return tried


def said(monkeypatch, ctl):
    out = []
    monkeypatch.setattr(ctl.eng, "info", lambda text, level="info": out.append(text))
    return out


def test_what_counts_as_no_memory():
    assert short_of_memory(full()) and short_of_memory(MemoryError()) and not short_of_memory(ValueError("no")) and not short_of_memory(cv2.error("bad size"))
    assert "no memory left" in in_words(full()) and in_words(ValueError("no")) == "no"


def test_cropping_again_tries_again_when_there_is_no_memory(pieces, monkeypatch, quick):
    app, ctl, win, base = pieces
    out, room = said(monkeypatch, ctl), []
    ctl.eng.free_memory = lambda: room.append(1)
    tried = fail(monkeypatch, ctl.eng, 2)
    assert ctl.eng.redetect([1], prefix="OTHER") == [1]
    assert tried == [("OTHER", 1)] * 3 and len(room) == 2 and not out and not ctl.eng.not_redone


def test_a_page_that_keeps_failing_is_named_and_offered_again(pieces, monkeypatch, quick):
    from pageturner.ui.up_to_date import UpToDateDialog
    app, ctl, win, base = pieces
    out = said(monkeypatch, ctl)
    before = page_path(base, "OTHER", 1).read_bytes()
    fail(monkeypatch, ctl.eng, 4)
    ctl.redetect_all({"OTHER": [1]})
    done(app, ctl)
    line = next(t for t in out if "could not" in t)
    assert line.startswith("In OTHER, page 1 could not be cropped again, as the computer had no memory left. It is unchanged.") and "OpenCV" not in line
    assert page_path(base, "OTHER", 1).read_bytes() == before
    ctl.redetect_all({"BOOK": [1]})                                       # in between: can still be undone after the rest is done
    done(app, ctl)
    d = UpToDateDialog(ctl)                                               # ready to start with just that page
    assert d.which.currentText() == "Only the 1 page that could not be cropped" and "1 photo" in d.boxes["crop"].text() and d.go.isEnabled()
    d._go()
    done(app, ctl)
    assert not ctl.eng.not_redone and set(ctl.eng.redetect_undo) == {"BOOK", "OTHER"} and UpToDateDialog(ctl).which.count() == 2


@pytest.mark.parametrize("times", [2, 9])
def test_cropping_better_after_reading_waits_for_memory(pieces, monkeypatch, quick, times):
    """This is what gave "Could not redo the crop of page 84", without saying of which piece."""
    app, ctl, win, base = pieces
    out, saved, eng = said(monkeypatch, ctl), [], ctl.eng
    update_meta(base, "OTHER", 1, tidy="wait")
    monkeypatch.setattr(eng, "on_saved", lambda prefix, n, *a: saved.append((prefix, n)))
    tried = fail(monkeypatch, eng, times)
    eng.jobs.put(("__tidy__", "OTHER", 1, load_meta(base, "OTHER", 1)["original"], {"sheet": None, "lines": []}))
    for _ in range(9):
        eng.do_next()
    assert eng.jobs.empty() and saved == [("OTHER", 1)] and load_meta(base, "OTHER", 1).get("tidy") != "wait"      # read (again) either way
    if times == 2:
        assert len(tried) == 3 and not out and not eng.not_redone
    else:
        assert len(tried) == 4 and len(out) == 1 and out[0].startswith("In OTHER, page 1: could not redo the crop") and ("OTHER", 1) in eng.not_redone


def test_new_photos_go_before_what_waits_for_memory(pieces, monkeypatch):
    app, ctl, win, base = pieces
    eng, seen = ctl.eng, []
    monkeypatch.setattr(eng, "finish", lambda *a: seen.append(a[0]))
    eng.jobs.put(("__later__", E.time.time() + 60, 1, ("__tidy__", "OTHER", 1, "", {})))
    eng.jobs.put(("BOOK", 9))
    assert not eng.do_next() and eng.do_next() and seen == ["BOOK"] and not eng.do_next() and eng.jobs.qsize() == 1


def test_a_page_not_read_for_lack_of_memory_is_read_later(pieces, monkeypatch):
    app, ctl, win, base = pieces
    out, sent = said(monkeypatch, ctl), []
    monkeypatch.setattr(ctl.svc, "submit", lambda prefix, n, path, **k: sent.append((prefix, n)))
    monkeypatch.setattr(ctl.ev, "put", lambda e, real=ctl.ev.put: out.append(e["text"]) if e["type"] == "info" else real(e))
    path = str(page_path(base, "OTHER", 1))
    ctl.read_again({("OTHER", 1): None})
    for _ in range(3):
        ctl._on_ocr(("OTHER", 1, path), None, "MemoryError: Unable to allocate 40 MiB")
        assert ctl.redo_state()["total"] == 1
        ctl._pump()
    assert sent == [("OTHER", 1)] * 4 and not out
    ctl._on_ocr(("OTHER", 1, path), None, "MemoryError: Unable to allocate 40 MiB")
    ctl._pump()
    assert len(sent) == 4 and len(out) == 1 and out[0].startswith("In OTHER, page 1: its text could not be read: the computer had no memory left")


def test_an_entry_opens_the_page_of_the_piece_it_is_about(qtbot_free_app):
    log, here, other, piece = ActivityLog(), [], [], ["ONE"]
    log.open_piece = lambda: piece[0]
    log.page_clicked.connect(here.append)
    log.other_page_clicked.connect(lambda p, n: other.append((p, n)))
    log.add("Page 5 saved.")
    log.add("In TWO, page 84: could not redo the crop")
    piece[0] = "TWO"                                                      # another piece is opened
    log._clicked(log.list.item(0))
    log._clicked(log.list.item(1))
    assert other == [("ONE", 5)] and here == [84]


@pytest.fixture
def qtbot_free_app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


CLOSING = """
import sys, time
from pageturner import ocr

def busy(in_q, out_q):                      # a reader that is on a page
    time.sleep(60)

if __name__ == "__main__":
    s = ocr.OcrService({}, lambda *a: None, target=busy)
    s.start()
    for n in range(40):
        s.submit("P", n, "x", tidy={"words": "w" * 20000})
    time.sleep(1)
    s.stop()
"""


def test_closing_with_pages_still_waiting_really_ends(tmp_path):
    """It stayed in memory without a window."""
    import subprocess
    import sys
    from pathlib import Path
    (tmp_path / "closing.py").write_text(CLOSING)
    subprocess.run([sys.executable, str(tmp_path / "closing.py")], timeout=40, check=True, env={**os.environ, "PYTHONPATH": str(Path(E.__file__).resolve().parents[1])})


def test_the_model_makes_room(cfg):
    from pageturner import deep_read
    d = deep_read.DeepReader(cfg, lambda *a: None, can_run=lambda: True)
    try:
        class Server:
            stopped = False

            def stop(self):
                self.stopped = True
        s = d.server = Server()
        d.make_room()
        for _ in range(50):
            if s.stopped:
                break
            E.time.sleep(.1)
        assert s.stopped and d.server is None
    finally:
        d.stop()
