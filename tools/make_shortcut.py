"""Put a PageTurner icon on the desktop and in the Start menu, which opens it without the black window of pageturner.bat.

    python tools/make_shortcut.py

A shortcut holds the full path of this folder: run it again if you move the folder. To take the icons away, delete them.
"""
import argparse
import ctypes
import os
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_ID = "PageTurner.Capture"            # as in app.py: Windows then knows that the icon and the open window are the same program

# the folders and names go in as variables, so that no quote or bracket in them can be taken for a command
SCRIPT = """$ErrorActionPreference = 'Stop'
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:PT_LINK)
$s.TargetPath = $env:PT_PYTHON
$s.Arguments = '"' + $env:PT_APP + '"'
$s.WorkingDirectory = $env:PT_ROOT
$s.IconLocation = $env:PT_ICON + ',0'
$s.Description = 'Photograph book and archive pages, and read them'
$s.Save()"""


def powershell(script, **env):
    r = subprocess.run(["powershell.exe", "-NoProfile", "-Command", "[Console]::OutputEncoding = [Text.Encoding]::UTF8\n" + script], capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, **{k: str(v) for k, v in env.items()}}, creationflags=0x08000000)
    if r.returncode:
        raise OSError(r.stderr.strip() or "PowerShell could not make the shortcut")
    return r.stdout.strip()


def folders():
    """The desktop (which may be in OneDrive) and the Start menu."""
    return [Path(p) for p in powershell("[Environment]::GetFolderPath('Desktop'); [Environment]::GetFolderPath('Programs')").splitlines() if p]


class _Key(ctypes.Structure):
    _fields_ = [("id", ctypes.c_byte * 16), ("n", ctypes.c_ulong)]


class _Value(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_ushort), ("_a", ctypes.c_ushort * 3), ("text", ctypes.c_wchar_p), ("_b", ctypes.c_void_p)]


def set_app_id(link):
    """Without it, pinning PageTurner to the taskbar gives a second icon, or one that opens only Python."""
    def guid(s):
        return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(s).bytes_le)
    store, ole = ctypes.c_void_p(), ctypes.OleDLL("ole32")
    ctypes.windll.ole32.CoInitialize(None)
    try:
        ctypes.OleDLL("shell32").SHGetPropertyStoreFromParsingName(ctypes.c_wchar_p(str(link)), None, 2, guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), ctypes.byref(store))
        table = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))

        def call(i, *args, types=()):
            return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *types)(table[i])(store, *args)
        try:
            key, value = _Key(guid("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3"), 5), _Value(31, text=APP_ID)
            call(6, ctypes.byref(key), ctypes.byref(value), types=(ctypes.c_void_p, ctypes.c_void_p))       # SetValue
            call(7)                                                                                          # Commit
        finally:
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(store)                             # Release
    finally:
        ole.CoUninitialize()


def make(folder, root=ROOT):
    """A shortcut to the PageTurner in root. Returns its path."""
    python, link = root / ".venv" / "Scripts" / "pythonw.exe", Path(folder) / "PageTurner.lnk"
    if not python.exists():
        raise OSError(f"{python} is not there. Install PageTurner first: see Installing from the source in TECHNICAL.md.")
    powershell(SCRIPT, PT_LINK=link, PT_PYTHON=python, PT_APP=root / "app.py", PT_ROOT=root, PT_ICON=root / "assets" / "logo.ico")
    try:
        set_app_id(link)
    except OSError as e:                                  # the icon works all the same
        print(f"  (Windows would not note which program it is: {e})")
    return link


def main():
    argparse.ArgumentParser(description=__doc__.split("\n")[0]).parse_args()
    if sys.platform != "win32":
        sys.exit("This is for Windows.")
    try:
        for folder in folders():
            print("Made", make(folder))
    except OSError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
