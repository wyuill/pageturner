#!/usr/bin/env python3
"""PageTurner: photograph book and archive pages with an Android phone, check each one, read the text.

    python app.py           normal use (phone over adb; settings in capture_config.json)
    python app.py --demo    try it without a phone: example photos from .examples act as the camera
"""
import argparse, hashlib, multiprocessing as mp, sys
from pathlib import Path


def only_one(cfg_path):
    """A lock held until PageTurner is closed, or None if another PageTurner with the same settings has it. One that was left behind by
    a crash does not count."""
    from PySide6.QtCore import QDir, QLockFile
    lock = QLockFile(f"{QDir.tempPath()}/pageturner-{hashlib.md5(str(cfg_path).lower().encode()).hexdigest()[:12]}.lock")
    lock.setStaleLockTime(0)
    return lock if lock.tryLock(200) or lock.error() != QLockFile.LockError.LockFailedError else None


def main():
    from pageturner import applog
    from pageturner import settings
    ap = argparse.ArgumentParser(description=f"PageTurner {settings.VERSION}")
    ap.add_argument("--version", action="version", version=f"PageTurner {settings.VERSION}")
    ap.add_argument("--demo", action="store_true", help="run without a phone, using example photos")
    ap.add_argument("--demo-images", default=str(Path(__file__).resolve().parent / ".examples"))
    ap.add_argument("--size", help="window size WxH (for testing layouts)")
    ap.add_argument("--screenshot", help="save a screenshot of the window to this file after a few seconds, then quit")
    ap.add_argument("--check", metavar="FILE", help="see whether everything PageTurner needs is there, write the answer to this file, and quit")
    a = ap.parse_args()
    if a.check:
        from pageturner import selfcheck
        sys.exit(selfcheck.main(a.check))

    settings.USER_DIR.mkdir(parents=True, exist_ok=True)
    applog.start(settings.VERSION)
    if a.demo:                                    # never touch the real settings or save folder in demo mode
        settings.CFG_PATH = settings.USER_DIR / "demo_config.json"
    cfg = settings.load_cfg()
    if a.demo:
        cfg["base_dir"] = str(settings.USER_DIR / "demo_output")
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
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from pageturner.ui import theme

    app = QApplication(sys.argv)
    app.setApplicationName("PageTurner")
    lock = only_one(settings.CFG_PATH)
    if lock is None:
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.information(None, "PageTurner", "PageTurner is already open. Two at a time would both take photos and give their pages the same numbers.")
        return
    app.setApplicationVersion(settings.VERSION)
    app.setStyle("Fusion")
    theme.load_fonts(app)
    for f in (theme.LOGO_ICO, theme.LOGO):
        if f.exists():
            app.setWindowIcon(QIcon(str(f)))
            break
    theme.apply_palette(app)
    from pageturner.ui.splash import Splash
    splash = Splash()                         # before the slow imports: the window takes a second or two
    splash.show()
    app.processEvents()

    from pageturner.phone import FakePhone, Phone
    from pageturner.ui.controller import Controller
    from pageturner.ui.key_focus import KeyFocus
    from pageturner.ui.main_window import MainWindow
    from pageturner.ui.touch_help import TouchTips
    from pageturner.ui.touch_scroll import TouchScroll
    if a.demo:
        imgs = sorted(Path(a.demo_images).glob("*.jpg"))
        phone = FakePhone(cfg, imgs)
    else:
        phone = Phone(cfg)
    sys.setswitchinterval(0.001)              # the window gets its turn sooner while text is matched in the background
    ctl = Controller(cfg, phone, demo=a.demo)
    win = MainWindow(ctl)
    win.show_home()
    # only now: with these in place first, building the window takes twice as long
    app.setStyleSheet(theme.QSS)
    app._touch_tips = TouchTips(app)          # press and hold for help on touch screens (no hover there)
    app._touch_scroll = TouchScroll(app)      # and swipe to scroll
    app._key_focus = KeyFocus(app, lambda: app._touch_tips.by_key)        # show where the keyboard is
    if a.size:
        w, h = (int(v) for v in a.size.lower().split("x"))
        win.resize(w, h)
        win.show()
    elif cfg.get("window_geometry"):
        win.show()
    else:
        win.showMaximized()
    app.processEvents()                       # the window is there before the logo goes
    splash.close()
    ctl.start()
    if not a.screenshot:
        QTimer.singleShot(4000, ctl.look_for_update)          # once the window is up and the photos are found
    if a.screenshot:
        def snap():
            win.grab().save(a.screenshot)
            win.close()
        QTimer.singleShot(int(float(cfg.get("_shot_delay", 6)) * 1000), snap)
    sys.exit(app.exec())


if __name__ == "__main__":
    mp.freeze_support()
    main()
