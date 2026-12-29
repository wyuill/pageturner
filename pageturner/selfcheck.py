"""app.py --check FILE: whether this copy of PageTurner is whole. For the program made by tools/build_exe.py, where a part that was left
out only shows when it is used: the window, the files it needs, and reading a page in the reader's own process."""
import importlib
import os
import queue
import tempfile
import traceback
from pathlib import Path


def _files():
    for part in ("export_pdf", "ner", "translate", "file_list"):       # and what they need
        importlib.import_module(f"pageturner.{part}")
    from pageturner import settings
    from pageturner.ui import theme
    wanted = [settings.SHARED_PATH, settings.APP_DIR / "word_list_template.csv", settings.APP_DIR / "file_list_template.xlsx",
              theme.LOGO, theme.LOGO_ICO, theme.ASSETS / "world.json.gz", theme.ASSETS / "guide" / "app-1-start.png"]
    gone = [str(f) for f in wanted if not f.exists()]
    if gone or len(theme.FONT_FILES) != 4:
        raise OSError(f"missing: {gone or 'fonts'}")


def _window():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from pageturner import settings
    from pageturner.phone import FakePhone
    from pageturner.ui import theme
    app = QApplication.instance() or QApplication([])
    theme.load_fonts(app)
    from pageturner.ui.controller import Controller
    from pageturner.ui.main_window import MainWindow
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        settings.CFG_PATH = Path(tmp) / "cfg.json"
        cfg = dict(settings.DEFAULTS, base_dir=tmp)
        win = MainWindow(Controller(cfg, FakePhone(cfg, []), demo=True))
        win.show()
        app.processEvents()
        if win.grab().isNull():
            raise OSError("the window is empty")
        win.hide()


def _reading():
    import cv2
    import numpy as np
    from pageturner import ocr
    got = queue.Queue()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        page = np.full((700, 1000, 3), 245, np.uint8)
        for i in range(3):
            cv2.putText(page, "CAPTAIN ROWE", (120, 200 + 150 * i), cv2.FONT_HERSHEY_SIMPLEX, 2, (30, 30, 30), 4, cv2.LINE_AA)
        path = Path(tmp) / "page.jpg"
        cv2.imwrite(str(path), page)
        service = ocr.OcrService({}, lambda *a: got.put(a))
        service.start()
        try:
            service.submit("CHECK", 1, path)
            _token, res, err = got.get(timeout=120)
        finally:
            service.stop()
    if err or not any("ROWE" in line["text"].upper() for line in res["lines"]):
        raise OSError(err or "the text of a page was not read")


def main(out):
    said, bad = [], 0
    for name, step in (("files", _files), ("window", _window), ("reading", _reading)):
        try:
            step()
            said.append(f"{name}: ok")
        except Exception:
            bad = 1
            said.append(f"{name}: FAILED\n{traceback.format_exc()}")
    Path(out).write_text("\n".join(said) + "\n", encoding="utf-8")
    return bad
