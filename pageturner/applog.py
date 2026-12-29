"""A log of what went wrong, for when PageTurner misbehaves: with no console window there is nowhere else to see it.

%LOCALAPPDATA%/PageTurner/pageturner.log, kept small. It holds error messages and where in the program they happened (which can
include file names), never the text of your pages. Nothing sends it anywhere.
"""
import faulthandler
import logging
import os
import platform
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

log = logging.getLogger("pageturner")
_crash = None                    # kept open: written to if Python itself stops


def folder():
    return Path(os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")) / "PageTurner"


def path():
    return folder() / "pageturner.log"


def start(version=""):
    """Write errors to the log from now on: those reported by the program, those nobody caught, and crashes. The app still
    runs if the log cannot be written."""
    global _crash
    try:
        folder().mkdir(parents=True, exist_ok=True)
        h = RotatingFileHandler(path(), maxBytes=500_000, backupCount=1, encoding="utf-8")
        crash = folder() / "crash.log"
        _crash = open(crash, "w" if crash.exists() and crash.stat().st_size > 200_000 else "a", encoding="utf-8")
        faulthandler.enable(_crash)
    except OSError:
        return False
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(threadName)s: %(message)s"))
    log.addHandler(h)
    log.setLevel(logging.INFO)
    log.info("PageTurner %s started (Python %s, %s)", version, platform.python_version(), platform.platform())
    before = sys.excepthook

    def uncaught(kind, e, tb):
        if not issubclass(kind, KeyboardInterrupt):
            log.error("not caught", exc_info=(kind, e, tb))
        before(kind, e, tb)

    def in_thread(a):
        if a.exc_type is not SystemExit:
            log.error("not caught in %s", a.thread.name if a.thread else "a thread", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    sys.excepthook, threading.excepthook = uncaught, in_thread
    return True
