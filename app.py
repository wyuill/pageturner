#!/usr/bin/env python3
"""PageTurner: photograph book and archive pages with an Android phone, check each one, read the text.

    python app.py           normal use (phone over adb; settings in capture_config.json)
    python app.py --demo    try it without a phone: example photos from .examples act as the camera
"""
import argparse, multiprocessing as mp, sys
from pathlib import Path


def main():
    import applog
    import settings
    ap = argparse.ArgumentParser(description=f"PageTurner {settings.VERSION}")
    ap.add_argument("--version", action="version", version=f"PageTurner {settings.VERSION}")
    ap.add_argument("--demo", action="store_true", help="run without a phone, using example photos")
    ap.add_argument("--demo-images", default=str(Path(__file__).resolve().parent / ".examples"))
    ap.add_argument("--size", help="window size WxH (for testing layouts)")
    ap.add_argument("--screenshot", help="save a screenshot of the window to this file after a few seconds, then quit")
    a = ap.parse_args()

    applog.start(settings.VERSION)
    if a.demo:                                    # never touch the real settings or save folder in demo mode
        settings.CFG_PATH = settings.APP_DIR / "demo_config.json"
    cfg = settings.load_cfg()
    if a.demo:
        cfg["base_dir"] = str(settings.APP_DIR / "demo_output")
        cfg["backup_dir"] = ""
        cfg["viewfinder_rect"] = None
        cfg["still_seconds"] = 0.6
        cfg["wait_for_whole_page"] = False        # the example photos are mostly cut off: show the red warnings
        settings.save_cfg(cfg)

    if sys.platform == "win32":                   # own taskbar button + icon, instead of Python's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("PageTurner.Capture")
        except Exception:
            pass

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication

    from ui import theme
    from phone import FakePhone, Phone
    from ui.controller import Controller
    from ui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("PageTurner")
    app.setApplicationVersion(settings.VERSION)
    app.setStyle("Fusion")
    app.setFont(QFont(theme.FONT.split(",")[0].strip('" '), 11))
    for f in (theme.LOGO_ICO, theme.LOGO):
        if f.exists():
            app.setWindowIcon(QIcon(str(f)))
            break
    theme.apply_palette(app)
    app.setStyleSheet(theme.QSS)
    from ui.touch_help import TouchTips
    app._touch_tips = TouchTips(app)          # press and hold for help on touch screens (no hover there)
    from ui.key_focus import KeyFocus
    app._key_focus = KeyFocus(app, lambda: app._touch_tips.by_key)        # show where the keyboard is
    if a.demo:
        imgs = sorted(Path(a.demo_images).glob("*.jpg"))
        phone = FakePhone(cfg, imgs)
    else:
        phone = Phone(cfg)
    sys.setswitchinterval(0.001)              # the window gets its turn sooner while text is matched in the background
    ctl = Controller(cfg, phone, demo=a.demo)
    win = MainWindow(ctl)
    if a.size:
        w, h = (int(v) for v in a.size.lower().split("x"))
        win.resize(w, h)
        win.show()
    elif cfg.get("window_geometry"):
        win.show()
    else:
        win.showMaximized()
    ctl.start()
    if a.screenshot:
        def snap():
            win.grab().save(a.screenshot)
            win.close()
        QTimer.singleShot(int(float(cfg.get("_shot_delay", 6)) * 1000), snap)
    sys.exit(app.exec())


if __name__ == "__main__":
    mp.freeze_support()
    main()
