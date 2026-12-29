import atexit
import copy
import hashlib
import os
import shutil
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
EXAMPLES = ROOT / ".examples"

from pageturner import secret  # noqa: E402
from pageturner import settings  # noqa: E402

# Your own settings and keys are out of reach of all tests, also between two of them and in threads that are still finishing
AWAY = Path(tempfile.mkdtemp(prefix="pageturner_tests_"))
atexit.register(shutil.rmtree, AWAY, ignore_errors=True)
REAL = settings.CFG_PATH
settings.CFG_PATH, settings.SHARED_PATH = AWAY / "cfg.json", AWAY / "shared_config.json"
secret._path = lambda name: AWAY / "keys" / f"{name}.key"


@pytest.fixture(autouse=True)
def _private_settings_files(tmp_path):
    """Every test saves settings in its own temp folder. Not with the monkeypatch of the test: a test that calls its undo() would undo
    this too, and closing its window then wrote over the real settings."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(settings, "CFG_PATH", tmp_path / "cfg.json")
        mp.setattr(settings, "SHARED_PATH", tmp_path / "shared_config.json")
        mp.setattr(secret, "_path", lambda name: tmp_path / "keys" / f"{name}.key")
        yield


@pytest.fixture
def cfg(tmp_path):
    c = dict(settings.DEFAULTS)
    c.update(base_dir=str(tmp_path / "out"), backup_dir="", poll_seconds=0.02, edit_read_seconds=0,
             deep_read_dir=str(tmp_path / "engines"))          # not the readers and models installed on this computer
    return c


@pytest.fixture
def held(monkeypatch):
    """held["on"] = True: the notes file cannot be written, as while OneDrive is copying it."""
    from pageturner import own_files
    state, real = {"on": False}, own_files.replace_file

    def replace(a, b, tries=6):
        if state["on"]:
            raise PermissionError("held by another program")
        real(a, b, tries)
    monkeypatch.setattr(own_files, "replace_file", replace)
    return state


# ---------------------------------------------------------------- the real window, offscreen
_edges = {}


@pytest.fixture
def window(cfg, tmp_path, monkeypatch):
    from pageturner import page_detect
    find = page_detect.find_page

    def once(img, *a, **kw):
        """The page's edges in a photo seen before are the same again: finding them takes most of the time of these tests."""
        key = hashlib.sha1(img.tobytes()).hexdigest(), repr((a, kw))
        if key not in _edges:
            _edges[key] = find(img, *a, **kw)
        return copy.deepcopy(_edges[key])
    monkeypatch.setattr(page_detect, "find_page", once)
    from test_engine import Phone2, make_photos
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from pageturner.ui.controller import Controller
    from pageturner.ui.main_window import MainWindow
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
    win._ask_unsaved = lambda _n: "now"             # nobody is there to answer
    win.close()


@pytest.fixture
def review(window):
    from pageturner.wordlist import word_term
    from test_editing_ui import TEXT, lines
    app, ctl, win = window
    ctl.hub.terms = [word_term("Smith")]
    for n in (1, 2):
        ctl.hub.add("BOOK", n, ctl.pages[n]["path"], {"lines": lines(TEXT), "readable": 0.9, "words": 9, "unread": [], "rv": 9})
    win.show_workspace(1)
    ctl.select(1)
    app.processEvents()
    return app, ctl, win, win.workspace("Review")


@pytest.fixture
def engine(tmp_path, monkeypatch):
    """A page for the deep reader, which is taken to be installed."""
    from pageturner import deep_read as dr
    monkeypatch.setattr(dr, "engine_paths", lambda cfg: {"server": "x", "model": "y", "mmproj": "z"})
    img = np.full((400, 300, 3), 255, np.uint8)
    p = tmp_path / "P_0001.jpg"
    cv2.imwrite(str(p), img)
    return p

def pytest_unconfigure():
    shutil.rmtree(AWAY, ignore_errors=True)               # atexit is not always reached by the workers of pytest-xdist
