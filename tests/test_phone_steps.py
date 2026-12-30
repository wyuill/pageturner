"""Connecting the phone, step by step."""
import pytest

from pageturner.phone import Phone, PhoneError
from pageturner.ui.widgets.phone_steps import STEPS

HEAD = "List of devices attached\n"


@pytest.mark.parametrize("said, serial, seen", [
    ("", "", "none"), ("A1\tunauthorized\n", "", "unauthorized"), ("A1\toffline\n", "", "offline"), ("A1\tdevice\n", "", "ready"),
    ("A1\tdevice\n", "B2", "other"), ("A1\tunauthorized\nB2\tdevice\n", "B2", "ready"), ("A1\tunauthorized\nB2\tdevice\n", "", "ready")])
def test_what_is_seen_of_the_phone(monkeypatch, said, serial, seen):
    p = Phone({"serial": serial})
    monkeypatch.setattr(p, "adb", lambda *_a, **_k: (HEAD + said).encode())
    assert p.connected() == (seen == "ready") and p.seen == seen


def test_a_phone_that_was_there_is_forgotten(monkeypatch):
    p = Phone({"serial": ""})
    p.seen = "ready"

    def gone(*_a, **_k):
        raise PhoneError("adb timed out")
    monkeypatch.setattr(p, "adb", gone)
    assert not p.connected() and p.seen == "none"


def test_the_steps_move_on_by_themselves(window):
    app, ctl, win = window
    cap = win.workspace("Capture")
    ctl.pages.clear()                                           # a red page comes first in the banner

    def phone(**kw):
        ctl.ev.put({"type": "phone", **kw})
        ctl._pump()
        ctl._emit_step(force=True)
        return cap.steps.now if cap.live_or_steps.currentWidget() is cap.steps else "picture"
    assert phone(connected=False, camera=False, seen="none") == "none" and not cap.steps.once.isHidden()
    ctl.eng.phone_ok = False
    assert phone(connected=False, camera=False, seen="unauthorized") == "unauthorized"
    assert "Step 2 of 3" in cap.steps.where.text() and win.banner.text.text() == "Tap Allow on your phone"
    ctl.eng.phone_ok = True
    assert phone(connected=True, camera=False, seen="ready") == "camera"
    opened = []
    ctl.launch_camera = lambda: opened.append(1)
    cap.steps.button.click()
    assert opened == [1]
    assert phone(connected=True, camera=True, seen="ready") == "picture"
    ctl.eng.running = True                                       # a camera app that is not known does not cover the picture
    assert phone(connected=True, camera=False, seen="ready") == "picture"
    assert phone(connected=False, camera=False, seen="none") == "none"           # the cable came loose
    ctl.eng.running = False


def test_each_step_says_what_to_do():
    assert all(heading and (says or key == "looking") for key, (_k, heading, says, _b) in STEPS.items())
