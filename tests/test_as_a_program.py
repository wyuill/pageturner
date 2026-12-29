"""What PageTurner needs when it runs without Python: its self-check, and fetching the phone tool."""
import hashlib
import io
import subprocess
import sys
import zipfile
from pathlib import Path

from conftest import ROOT
from pageturner import phone, phone_tool


def test_the_check_passes(tmp_path):
    out = tmp_path / "said.txt"
    r = subprocess.run([sys.executable, str(ROOT / "app.py"), "--check", str(out)], timeout=200)
    assert out.read_text(encoding="utf-8").splitlines() == ["files: ok", "window: ok", "reading: ok"] and r.returncode == 0


def test_settings_are_kept_outside_the_program(tmp_path):
    code = "import sys; sys.frozen = True; from pageturner import settings as s; print(s.CFG_PATH); print(s.SHARED_PATH)"
    import os
    said = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env={**os.environ, "LOCALAPPDATA": str(tmp_path)}, capture_output=True, text=True, check=True).stdout.split("\n")
    assert Path(said[0]) == tmp_path / "PageTurner" / "capture_config.json" and Path(said[1]) == ROOT / "config.json"


def test_the_phone_tool_is_fetched_from_the_checklist(window, tmp_path, monkeypatch):
    app, ctl, win = window
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("platform-tools/adb.exe", b"x")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(phone.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(phone.shutil, "which", lambda _n: None)
    monkeypatch.setattr(phone_tool, "SHA", hashlib.sha256(data.getvalue()).hexdigest())

    class Reply(io.BytesIO):
        status, headers = 200, {"Content-Length": str(len(data.getvalue()))}
    monkeypatch.setattr("pageturner.deep_install.urllib.request.urlopen", lambda *_a, **_k: Reply(data.getvalue()))
    monkeypatch.setattr("pageturner.ui.control.downloads.threading.Thread", lambda target, daemon: type("T", (), {"start": lambda _s: target()})())
    looked = []
    monkeypatch.setattr(ctl.eng, "preflight", lambda: looked.append(phone.find_adb("adb")))
    cap = win.workspace("Capture")
    _icon, text, button = cap.check.rows["phone"]
    ctl.eng.phone.no_adb = True
    ctl.phone_info = {"connected": False}
    cap._checklist()
    assert "Google" in text.text() and button.text() == "Download"
    button.click()
    ctl._pump()
    assert looked == [str(tmp_path / "local" / "PageTurner" / "platform-tools" / "adb.exe")] and not ctl.installing
    ctl.eng.phone.no_adb = False
    cap._checklist()
    assert text.text() == "Phone connected" and button.text() == "Fix"
