"""The real phone over adb, with adb itself stood in for: what is sent, and what is made of the answers."""
import subprocess

import pytest

from pageturner import phone as phone_module
from pageturner.phone import Phone, PhoneError


class Adb:
    """answers: {the first words of a command: bytes, an exception, or a list of these used one after the other}."""

    def __init__(self, answers):
        self.answers, self.sent = answers, []

    def __call__(self, cmd, **_kw):
        args = " ".join(cmd[1:])
        self.sent.append(args)
        answer = next((a for k, a in self.answers.items() if args.startswith(k)), b"")
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        if isinstance(answer, Exception):
            raise answer
        code, out, err = answer if isinstance(answer, tuple) else (0, answer, b"")
        return subprocess.CompletedProcess(cmd, code, out, err)


@pytest.fixture
def phone(cfg, monkeypatch):
    def make(answers, **settings):
        cfg.update(settings)
        adb = Adb(answers)
        monkeypatch.setattr(phone_module, "find_adb", lambda _setting: "adb.exe")
        monkeypatch.setattr(phone_module.subprocess, "run", adb)
        monkeypatch.setattr(phone_module.time, "sleep", lambda _s: None)
        return Phone(cfg), adb
    return make


@pytest.mark.parametrize("rows, seen", [(b"A\tdevice\n", "ready"), (b"A\tunauthorized\n", "unauthorized"), (b"A\toffline\n", "offline"), (b"", "none")])
def test_what_is_made_of_the_list_of_phones(phone, rows, seen):
    p, _adb = phone({"devices": b"List of devices attached\n" + rows})
    assert p.connected() == (seen == "ready") and p.seen == seen


def test_only_the_phone_chosen_in_settings_counts(phone):
    p, adb = phone({"-s B devices": b"List of devices attached\nA\tdevice\n"}, serial="B")
    assert not p.connected() and p.seen == "other"
    assert adb.sent == ["-s B devices"]


@pytest.mark.parametrize("answer, words", [
    (subprocess.TimeoutExpired("adb", 1), "timed out"),
    (FileNotFoundError(), "adb not found"),
    ((1, b"", b"error: more than one device/emulator"), "more than one phone"),
    ((1, b"", b""), "adb failed")])
def test_what_went_wrong_is_said(phone, answer, words):
    p, _adb = phone({"shell": answer})
    with pytest.raises(PhoneError, match=words):
        p.adb("shell", "true")


def test_without_adb_it_says_how_to_get_it(cfg, monkeypatch):
    monkeypatch.setattr(phone_module, "find_adb", lambda _setting: None)
    p = Phone(cfg)
    assert not p.connected() and p.no_adb
    with pytest.raises(PhoneError, match="Download"):
        p.adb("devices")


def test_the_new_photo_is_the_one_that_appears_after_the_shutter(phone):
    p, adb = phone({"shell ls": [b"old.jpg\n", b"old.jpg\n.pending.jpg\n", b"old.jpg\nnew.jpg\nnotes.txt\n"],
                    "shell stat": [b"10\n", b"20\n", b"20\n"]})
    known = set()
    assert p.shoot_and_wait(known) == "new.jpg"           # once its size has stopped changing
    assert known == {"old.jpg", "new.jpg"}
    assert any(s.startswith("shell input keyevent") for s in adb.sent)


def test_the_shutter_can_be_a_tap(phone):
    p, adb = phone({"shell ls": [b"", b"new.jpg\n"], "shell stat": b"5\n"}, shutter="tap", shutter_tap=[10, 20])
    p.shoot_and_wait(set())
    assert "shell input tap 10 20" in adb.sent


def test_no_photo_is_taken_if_the_ones_there_cannot_be_listed(phone):
    p, adb = phone({"shell ls": (1, b"", b"gone")})
    with pytest.raises(PhoneError, match="which photos it has"):
        p.shoot_and_wait(set())
    assert not any("input" in s for s in adb.sent)


def test_no_new_photo_is_an_error(phone):
    p, _adb = phone({"shell ls": b"old.jpg\n"}, photo_timeout=0.01)
    with pytest.raises(PhoneError, match="no new photo"):
        p.shoot_and_wait(set())


def test_a_copy_that_is_not_whole_is_refused(phone, tmp_path):
    p, _adb = phone({"shell stat": b"10\n"})
    dest = tmp_path / "a.jpg"
    dest.write_bytes(b"12345")
    with pytest.raises(PhoneError, match="only 5 of 10"):
        p.pull("a.jpg", dest)
    dest.write_bytes(b"0123456789")
    p.pull("a.jpg", dest)


@pytest.mark.parametrize("app, window, there", [("pixel", b"mCurrentFocus=Window{1 com.google.android.GoogleCamera}", True),
                                                ("opencamera", b"mCurrentFocus=Window{1 net.sourceforge.opencamera}", True),
                                                ("opencamera", b"mCurrentFocus=Window{1 launcher}", False)])
def test_whether_the_camera_app_is_in_front(phone, app, window, there):
    p, _adb = phone({"shell dumpsys window": window}, camera_app=app)
    assert p.camera_in_front() == there


def test_battery_temperature_and_room(phone):
    p, _adb = phone({"shell dumpsys battery": b"  level: 84\n  temperature: 315\n",
                     "shell df": b"Filesystem 1K-blocks Used Available Use% Mounted\n/dev/fuse 100 50 44040192 50% /storage\n"})
    assert p.device_stats() == (84, 31.5, 42.0)


def test_the_screen_picture(phone):
    p, _adb = phone({"exec-out": b"not a picture"})
    with pytest.raises(PhoneError, match="screen"):
        p.screen()
