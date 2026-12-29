"""Keeps an API key on this computer, encrypted for your Windows account, outside the (possibly synced) app folder and
never in the settings files."""
import ctypes
import os
from ctypes import wintypes
from pathlib import Path


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


def _crypt(data, protect):
    crypt32, kernel32 = ctypes.WinDLL("crypt32", use_last_error=True), ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.create_string_buffer(data, len(data))
    src, dst = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not call(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):        # 1: never show a prompt
        raise OSError("Windows could not " + ("encrypt" if protect else "decrypt") + " the key")
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        kernel32.LocalFree(dst.data)


def _path(name):
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return Path(base) / "PageTurner" / f"{name}.key"


def load(name):
    """The key, or "" if none is saved (or it was saved by another Windows account)."""
    try:
        return _crypt(_path(name).read_bytes(), False).decode("utf-8")
    except (OSError, AttributeError, UnicodeDecodeError):
        return ""


def save(name, key):
    p = _path(name)
    if not key:
        p.unlink(missing_ok=True)
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(_crypt(key.encode("utf-8"), True))
