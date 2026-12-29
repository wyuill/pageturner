"""Fetching adb, the program from Google that talks to the phone. It comes straight from Google, as Google's terms do not let others pass it
on: https://developer.android.com/studio/terms"""
import zipfile

from pageturner import applog
from pageturner.deep_install import download, quiet

# to move to a newer version, change both. Google lists them in https://dl.google.com/android/repository/repository2-3.xml (with a SHA-1)
URL = "https://dl.google.com/android/repository/platform-tools_r37.0.4-win.zip"
SHA = "03970b47fa3fa4115287c1ed1a47226bbee4d7af467abf42b31ddcdbac02722a"


def install(progress=quiet):
    """Puts it where phone.find_adb looks. Raises OSError with a plain reason."""
    top = applog.folder()
    z = top / URL.rsplit("/", 1)[1]
    download(URL, z, SHA, progress, "the phone tool")
    with zipfile.ZipFile(z) as zf:
        zf.extractall(top)                       # a folder platform-tools
    z.unlink()
