"""What the big button and the keys do while taking photos."""
import time

import pytest


def until(app, ctl, there, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        ctl._pump()
        if there():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def capturing(window):
    app, ctl, win = window
    said = []
    real = ctl.eng.info
    ctl.eng.info = lambda text, level="info", **kw: (said.append((level, text)), real(text, level, **kw))
    ctl.problem = 0
    for n in list(ctl.eng.flagged):
        ctl.eng._flag(n)
    for p in ctl.pages.values():
        p["level"] = "ok"
    ctl.eng.phone_ok = ctl.eng.camera_ok = True
    return app, ctl, said


def test_the_big_button_starts_pauses_and_carries_on(capturing):
    _app, ctl, _said = capturing
    ctl.cfg["manual_mode"] = False
    assert ctl.compute_step()["key"] == "ready"
    ctl.primary()
    assert ctl.eng.running and not ctl.eng.paused
    ctl.primary()
    assert ctl.eng.paused and ctl.compute_step()["key"] == "paused"
    ctl.primary()
    assert not ctl.eng.paused
    ctl.toggle_pause()
    assert ctl.eng.paused
    ctl.toggle_pause()
    assert not ctl.eng.paused
    ctl.stop_capture()
    assert not ctl.eng.running
    ctl.toggle_pause()
    assert not ctl.eng.running and not ctl.eng.paused
    ctl.resume()
    assert ctl.eng.running


def test_nothing_is_started_without_a_piece(capturing):
    _app, ctl, said = capturing
    ctl.eng.prefix = ""
    ctl.start_capture()
    ctl.take_photo()
    assert not ctl.eng.running
    assert [t for _level, t in said if "piece reference" in t]


def test_take_photo_while_stopped_takes_one_and_waits(capturing):
    app, ctl, _said = capturing
    ctl.cfg["manual_mode"] = False
    ctl.take_photo()
    assert ctl.eng.running and ctl.eng.paused
    assert until(app, ctl, lambda: ctl.eng.queued or not ctl.eng.jobs.empty())


def test_space_by_hand_asks_the_watching_thread(capturing):
    _app, ctl, _said = capturing
    ctl.cfg["manual_mode"] = True
    ctl.eng.running, ctl.eng.paused = True, False
    ctl.primary()
    assert ctl.eng.capture_now


def test_a_second_press_while_a_photo_is_taken_does_nothing(capturing):
    _app, ctl, said = capturing
    with ctl.eng.capture_lock:
        ctl.take_photo()
    assert not ctl.eng.running and "Still taking" in said[-1][1]


def test_when_there_is_nothing_to_copy_it_is_said(capturing):
    _app, ctl, said = capturing
    ctl.copy_again()
    assert "no photos waiting" in said[-1][1]


def test_the_shutter_is_not_tested_in_the_middle_of_capturing(capturing):
    app, ctl, said = capturing
    ctl.start_capture()
    ctl.test_shutter()
    assert "Pause capture first" in said[-1][1]
    ctl.pause()
    ctl.test_shutter()
    assert until(app, ctl, lambda: any("shutter works" in t for _level, t in said))


def test_back_up_now(capturing, tmp_path):
    app, ctl, said = capturing
    ctl.sync_backup()
    assert "Choose a backup folder" in said[-1][1]
    ctl.cfg["backup_dir"] = str(tmp_path / "backup")
    ctl.sync_backup()
    assert until(app, ctl, lambda: any("everything is backed up" in t for _level, t in said))
    assert (tmp_path / "backup" / "BOOK" / "BOOK_0001.jpg").exists()


def test_the_camera_app_is_opened(capturing):
    app, ctl, said = capturing
    ctl.launch_camera()
    assert until(app, ctl, lambda: any("Opened the camera app" in t for _level, t in said))


def test_a_photo_can_be_added_from_this_computer(capturing, tmp_path):
    _app, ctl, _said = capturing
    assert ctl.add_photos([]) == []
    before = max(ctl.pages)
    ctl.eng.counter = before + 1              # the fixture makes its pages without counting them
    assert ctl.add_photos([str(tmp_path / "good.jpg")]) == [before + 1]
    assert ctl.eng.do_next()
    assert (tmp_path / "out" / "BOOK" / f"BOOK_{before + 1:04d}.jpg").exists()
