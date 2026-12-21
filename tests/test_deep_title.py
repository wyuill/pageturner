"""The "Page text" heading says when the page shown is being deep read, with a rough time left."""
import os
import sys
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QObject, Signal  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


class FakeCtl(QObject):
    deep_queue = Signal(int, str)

    def __init__(self):
        super().__init__()
        self.eng = SimpleNamespace(prefix="BOOK")
        self.deep_pos = None
        self.hub = SimpleNamespace(get=lambda prefix, n: None)

    def page(self, n):
        return {"n": n}

    def page_queue(self, n):
        return {"fast": None, "deep": self.deep_pos}


def test_title_shows_deep_read_and_estimate(app):
    from ui import theme
    theme.use("govuk")
    from ui.widgets.text_panel import TextPanel
    ctl = FakeCtl()
    label = QtWidgets.QLabel("Page text")
    panel = TextPanel(ctl)
    panel.set_title(label)
    panel.key = ("BOOK", 3)
    panel._update_title()
    assert label.text() == "Page text"

    ctl.deep_pos = {"index": 0, "ahead": 0, "left": 3, "total": 4, "now": True, "eta": 200}
    ctl.deep_queue.emit(3, "")
    assert "Deep reading now (area 2 of 4)" in label.text()
    assert "about 3 min left" in label.text()

    ctl.deep_pos = {"index": 2, "ahead": 5, "left": 2, "total": 2, "now": False, "eta": 30}
    ctl.deep_queue.emit(7, "")
    assert "Deep read waiting" in label.text() and "under a minute" in label.text()

    ctl.deep_pos = None                          # finished: back to the plain heading
    ctl.deep_queue.emit(0, "")
    assert label.text() == "Page text"

    panel.key = ("OTHER", 3)                     # another piece is never deep read
    ctl.deep_pos = {"index": 0, "ahead": 0, "left": 1, "total": 1, "now": True, "eta": 10}
    panel._update_title()
    assert label.text() == "Page text"
