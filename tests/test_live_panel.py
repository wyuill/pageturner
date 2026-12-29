"""The live 'did the page turn?' score must reach the Capture panel (through the controller, not just the engine)."""
import os
import sys

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def test_live_similarity_reaches_the_capture_panel(app, tmp_path):
    from pageturner import settings
    from pageturner.phone import FakePhone
    from pageturner.ui.controller import Controller
    from pageturner.ui.main_window import MainWindow
    cfg = dict(settings.DEFAULTS) if hasattr(settings, "DEFAULTS") else settings.load_cfg()
    cfg.update(base_dir=str(tmp_path), backup_dir="", live_ocr=False, deep_read=False, auto_ocr=False, word_list="")
    ctl = Controller(cfg, FakePhone(cfg, []), demo=True)
    win = MainWindow(ctl)
    cap = win.workspaces[0]
    quad = [[0.25, 0.1], [0.75, 0.1], [0.75, 0.9], [0.25, 0.9]]
    base = {"type": "live", "img": np.zeros((480, 640, 3), np.uint8), "quad": quad, "cut": [], "covered": False,
            "confident": True, "light": 150, "glare": 0.0, "same_page": 12}
    try:
        ctl.ev.put({**base, "same": 0.2, "armed": True})        # 98% alike: the page has not been turned
        ctl._pump()
        assert "Page 12 again?" in cap.live_status.text()
        ctl.ev.put({**base, "same": 6.0, "armed": True})        # 40% alike: a new page
        ctl._pump()
        assert "40% like page 12" in cap.live_status.text()
    finally:
        ctl.shutdown()
        win.close()
