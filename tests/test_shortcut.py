"""tools/make_shortcut.py: the icon that opens PageTurner."""
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows shortcuts")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

READ = """$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:PT_LINK)
$s.TargetPath; $s.Arguments; $s.WorkingDirectory; $s.IconLocation
$f = (New-Object -ComObject Shell.Application).Namespace((Split-Path $env:PT_LINK)).ParseName((Split-Path $env:PT_LINK -Leaf))
$f.ExtendedProperty('System.AppUserModel.ID')"""


def test_the_shortcut_opens_this_copy(tmp_path):
    import make_shortcut as ms
    root = tmp_path / "It's a folder (1) & $more"
    for f in (".venv/Scripts/pythonw.exe", "app.py", "assets/logo.ico"):
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        (root / f).write_bytes(b"")
    link = ms.make(tmp_path, root)
    assert ms.powershell(READ, PT_LINK=link).splitlines() == [
        str(root / ".venv" / "Scripts" / "pythonw.exe"), f'"{root / "app.py"}"', str(root), f"{root / 'assets' / 'logo.ico'},0", ms.APP_ID]
    assert ms.APP_ID in (ms.ROOT / "app.py").read_text(encoding="utf-8")


def test_not_installed_yet(tmp_path):
    import make_shortcut as ms
    with pytest.raises(OSError, match="Install PageTurner first"):
        ms.make(tmp_path, tmp_path)
    assert not list(tmp_path.glob("*.lnk"))
