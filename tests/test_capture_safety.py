"""No photo may be lost, or take the place of another: whatever is pressed, unplugged, opened or closed while one is being taken."""
import json
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from pageturner import engine as engine_module
from pageturner import leaving_check
from pageturner import settings
from pageturner import waiting
from pageturner.pages import load_meta, numbers
from pageturner.phone import Phone, PhoneError
from test_engine import engine, make_photos, pages, shoot
from pageturner.waiting import Shot


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(engine_module.time, "sleep", lambda _s: None)


@pytest.fixture
def eng(cfg, tmp_path):
    return engine(cfg, make_photos(tmp_path))[0]


def during(e, what):
    """Do something while the next photo is being taken."""
    real = e.phone.shoot_and_wait

    def shoot_and_wait(known):
        e.phone.shoot_and_wait = real
        what()
        return real(known)
    e.phone.shoot_and_wait = shoot_and_wait


def unplug(e):
    e.pull, e.phone.pull = e.phone.pull, lambda *_a: (_ for _ in ()).throw(PhoneError("device offline"))


def plug_in(e):
    e.phone.pull = e.pull


def work(e):
    while e.do_next():
        pass


def piece(e, prefix="BOOK"):
    return sorted(numbers(e.cfg["base_dir"], prefix))


def uid(e, n):
    return load_meta(e.cfg["base_dir"], "BOOK", n)["uid"]


def said(e):
    return " ".join(x["text"] for x in e.ev.queue if x["type"] == "info")


# ---------------------------------------------------------------- things done while the shutter fires
def test_opening_another_piece_while_a_photo_is_taken_keeps_it_in_its_own(eng):
    shoot(eng, 0), shoot(eng, 0)
    eng.set_prefix("OTHER")
    shoot(eng, 0), shoot(eng, 0), shoot(eng, 0)
    eng.set_prefix("BOOK")
    during(eng, lambda: eng.set_prefix("OTHER"))
    assert eng.capture()
    work(eng)
    assert piece(eng) == [1, 2, 3] and piece(eng, "OTHER") == [1, 2, 3] and eng.counter == 4
    assert not list(Path(eng.cfg["base_dir"]).glob("*/_replaced/*"))


def test_going_away_and_back_does_not_use_a_number_twice(eng):
    for _ in range(3):
        eng.capture()
    during(eng, lambda: (eng.set_prefix("OTHER"), eng.set_prefix("BOOK")))
    eng.capture()
    assert eng.counter == 5
    eng.set_prefix("OTHER"), eng.set_prefix("BOOK")
    assert eng.counter == 5
    eng.capture()
    work(eng)
    assert piece(eng) == [1, 2, 3, 4, 5]


def test_a_retake_cancelled_while_its_photo_is_taken_leaves_the_page_alone(eng):
    shoot(eng, 0), shoot(eng, 0)
    before = uid(eng, 1)
    eng.request_retake(1)
    during(eng, eng.cancel_retake)
    eng.capture()
    assert eng.jobs.empty() and uid(eng, 1) == before and eng.counter == 3 and "left as it was" in said(eng)
    shoot(eng, 0)
    assert piece(eng) == [1, 2, 3]


def test_keeping_or_discarding_a_page_while_it_is_retaken_cancels_the_retake(eng):
    shoot(eng, 0), shoot(eng, 0)
    for act in (eng.approve_page, eng.discard_page):
        eng.request_retake(1)
        during(eng, lambda act=act: act(1))
        eng.capture()
        assert eng.jobs.empty() and eng.retake is None
    assert piece(eng) == [2]


def test_a_retake_asked_for_while_a_new_page_is_taken_comes_next(eng):
    shoot(eng, 0), shoot(eng, 0)
    first, second = uid(eng, 1), uid(eng, 2)
    during(eng, lambda: eng.request_retake(1))
    eng.capture()
    assert eng.retake == 1 and eng.counter == 4                      # the new page has its number, the retake is still to come
    eng.capture()
    work(eng)
    assert piece(eng) == [1, 2, 3] and eng.retake is None and (uid(eng, 1), uid(eng, 2)) == (first, second)


def test_the_layout_is_the_one_when_the_photo_was_taken(eng):
    during(eng, lambda: eng.cfg.update(split_spread=True))
    eng.capture()
    work(eng)
    assert piece(eng) == [1] and eng.counter == 2


# ---------------------------------------------------------------- photos that do not arrive
def test_a_photo_that_was_not_copied_is_remembered_and_copied_when_the_phone_is_back(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    unplug(e)
    shoot(e, 0)
    p = pages(ev)[-1]
    assert p["n"] == 2 and p["codes"] == ["copy_failed"] and p["level"] == "problem"
    out = leaving_check.check(cfg["base_dir"], "", "OTHER")
    assert any(lv == "problem" and "BOOK page(s) 2" in t for lv, t in out)

    again, ev = engine(cfg, [])                                      # PageTurner is started again
    again.phone.shots = e.phone.shots
    assert again.counter == 3 and [s.n for s in again.stuck()] == [2]
    again.preflight()
    work(again)
    assert piece(again) == [1, 2] and not again.stuck() and pages(ev)[-1]["level"] == "ok"
    assert not (Path(cfg["base_dir"]) / "BOOK" / waiting.FOLDER).exists()


def test_photos_still_queued_when_it_is_closed_are_copied_next_time(cfg, tmp_path):
    e, _ev = engine(cfg, make_photos(tmp_path))
    for i in range(3):
        e.phone.i = i % 2
        e.capture()
    e.do_next()                                                      # closed after the first
    again, _ev = engine(cfg, [])
    again.phone.shots = e.phone.shots
    assert again.counter == 4
    again.preflight()
    work(again)
    assert piece(again) == [1, 2, 3]


def test_a_photo_saved_just_before_the_end_is_not_added_twice(cfg, tmp_path):
    e, _ev = engine(cfg, make_photos(tmp_path))
    e.capture()
    shot = e.jobs.queue[0]
    e.do_next()
    waiting.add(cfg["base_dir"], shot)                               # stopped before the note was taken away
    e.copy_again()
    work(e)
    assert piece(e) == [1] and not e.stuck()


def test_retaking_a_page_that_never_arrived_makes_the_earlier_photo_unnecessary(eng):
    eng.cfg["split_spread"] = True
    unplug(eng)
    shoot(eng, 2)
    plug_in(eng)
    eng.cfg["split_spread"] = False
    assert eng.request_retake(1) == 1 and eng.retake_pair == (1, 2)  # two pages, as it was taken
    shoot(eng, 2)
    assert piece(eng) == [1, 2] and not eng.stuck() and eng.counter == 3


def test_a_page_without_a_picture_cannot_be_kept_but_can_be_discarded(eng):
    unplug(eng)
    shoot(eng, 0)
    assert not eng.approve_page(1) and 1 in eng.flagged
    dropped = eng.discard_waiting(1)
    assert not eng.stuck() and eng.counter == 1 and "on the phone" in said(eng)
    eng.keep_waiting(dropped)
    assert [s.n for s in eng.stuck()] == [1] and eng.counter == 2


def test_keeping_the_old_page_when_its_retake_did_not_arrive(eng):
    shoot(eng, 0)
    before = uid(eng, 1)
    unplug(eng)
    eng.request_retake(1)
    shoot(eng, 0)
    assert 1 in eng.flagged and eng.approve_page(1)
    assert not eng.stuck() and 1 not in eng.flagged and uid(eng, 1) == before


def test_a_late_photo_never_replaces_a_page(eng):
    unplug(eng)
    shoot(eng, 0)
    plug_in(eng)
    (Path(eng.folder()) / "BOOK_0001.jpg").write_bytes(b"put there by hand")
    eng.copy_again()
    work(eng)
    assert piece(eng) == [1, 2] and (eng.folder() / "BOOK_0001.jpg").read_bytes() == b"put there by hand"
    assert not eng.stuck() and eng.counter == 3 and "becomes page 2" in said(eng)


def test_a_photo_that_cannot_be_opened_does_not_replace_the_original_of_a_retake(eng):
    shoot(eng, 0)
    orig = eng.folder() / load_meta(eng.cfg["base_dir"], "BOOK", 1)["original"]
    before = orig.read_bytes()
    eng.phone.pull = lambda _n, dest: Path(dest).write_bytes(b"half a photo")
    eng.request_retake(1)
    eng.capture()
    work(eng)
    assert orig.read_bytes() == before and eng.flagged[1]["codes"] == ["unreadable"] and eng.stuck()


def test_a_full_disk_leaves_the_photo_waiting(eng, monkeypatch):
    monkeypatch.setattr(engine_module, "imwrite", lambda *_a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    eng.capture()
    work(eng)
    assert piece(eng) == [] and [s.n for s in eng.stuck()] == [1] and "No space left" in said(eng)


# ---------------------------------------------------------------- the log, and the worker
def test_a_log_open_in_excel_does_not_stop_the_saving(eng, monkeypatch):
    shoot(eng, 0)
    log, real = Path(eng.cfg["base_dir"]) / "capture_log.csv", open

    def held(path, *a, **kw):
        if Path(path) == log and a and "a" in a[0]:
            raise PermissionError(13, "Permission denied")
        return real(path, *a, **kw)
    monkeypatch.setattr(engine_module, "open", held, raising=False)
    shoot(eng, 0), shoot(eng, 0)
    assert piece(eng) == [1, 2, 3] and len(log.read_text().splitlines()) == 2 and said(eng).count("Excel") == 1
    monkeypatch.undo()
    shoot(eng, 0)
    assert [r.split(",")[2] for r in log.read_text().splitlines()[1:]] == ["1", "2", "3", "4"]
    assert not log.with_name("capture_log_waiting.csv").exists()


def test_the_worker_goes_on_after_anything(eng, monkeypatch):
    tries = []

    def do_next():
        tries.append(1)
        eng.stop = len(tries) == 3
        raise RuntimeError("odd")
    monkeypatch.setattr(eng, "do_next", do_next)
    eng.worker()
    assert len(tries) == 3


# ---------------------------------------------------------------- auto
def test_a_page_turned_while_its_photo_is_taken_is_noticed(eng):
    a, b = (np.full((128, 72), v, np.uint8) for v in (60, 160))
    eng.live_same = None
    assert eng._turned_meanwhile(a, b) and not eng._turned_meanwhile(a, a)
    eng.live_same = 0.2                                              # the light changed, but it is still the same page
    assert not eng._turned_meanwhile(a, b)


def test_auto_pauses_when_the_camera_takes_nothing(eng):
    eng.running = True
    eng.phone.shoot_and_wait = lambda _k: (_ for _ in ()).throw(PhoneError("no new photo appeared"))
    for i in range(engine_module.FAILED_SHOTS):
        assert not eng.paused and not eng.capture()
    assert eng.paused and "not taking photos" in eng.pause_reason and eng.counter == 1
    eng.resume()
    assert not eng.paused and not eng.pause_reason


def test_keeping_another_page_does_not_end_the_pause(eng):
    shoot(eng, 0)
    eng.running = True
    shoot(eng, 1)                                                    # cut off: it pauses
    assert eng.paused and eng.pause_page == 2
    eng.approve_page(1)
    assert eng.paused
    eng.approve_page(2)
    assert not eng.paused


def test_a_check_that_hangs_is_not_started_again(eng):
    go, started = threading.Event(), []
    for _ in range(3):
        eng._in_background("preflight", lambda: (started.append(1), go.wait(5)))
    t = time.monotonic()
    while not started and time.monotonic() - t < 5:
        pass
    assert started == [1]
    go.set()


# ---------------------------------------------------------------- the phone
@pytest.fixture
def adb(cfg, monkeypatch):
    ph = Phone(cfg)
    ph.answers = {}

    def ask(*args, timeout=20):
        a = next(v for k, v in ph.answers.items() if k in " ".join(args))
        a = a(*args) if callable(a) else a
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(ph, "adb", ask)
    monkeypatch.setattr("pageturner.phone.time.sleep", lambda _s: None)
    return ph


def test_only_the_chosen_phone_counts_as_connected(adb):
    adb.answers["devices"] = b"List of devices attached\nTABLET\tdevice\nPHONE\tunauthorized\n"
    assert adb.connected()
    adb.cfg["serial"] = "PHONE"
    assert not adb.connected()
    adb.cfg["serial"] = "TABLET"
    assert adb.connected()


def test_no_photo_is_taken_if_the_phone_does_not_say_what_it_has(adb):
    fired = []
    adb.answers.update({" ls ": PhoneError("offline"), "input": lambda *_a: fired.append(1) or b""})
    with pytest.raises(PhoneError, match="which photos"):
        adb.shoot_and_wait(set())
    assert not fired


def test_half_a_photo_is_not_taken_for_a_whole_one(adb, tmp_path):
    dest = tmp_path / "x.jpg"
    adb.answers.update({"pull": lambda *_a: dest.write_bytes(b"12345") and b"", "stat": b"9\n"})
    with pytest.raises(PhoneError, match="5 of 9"):
        adb.pull("x.jpg", dest)
    adb.answers["stat"] = b"5\n"
    adb.pull("x.jpg", dest)


# ---------------------------------------------------------------- photos from this computer, and small things
def test_photos_on_this_computer_can_be_added(eng, tmp_path):
    shoot(eng, 0)
    png = tmp_path / "scan.png"
    cv2.imwrite(str(png), cv2.imread(str(tmp_path / "good.jpg")))
    before = png.read_bytes()
    assert eng.add_photos([tmp_path / "good.jpg", png]) == [2, 3]
    work(eng)
    assert piece(eng) == [1, 2, 3] and png.read_bytes() == before and (tmp_path / "good.jpg").exists()
    gone = tmp_path / "gone.jpg"
    eng.add_photos([gone])
    work(eng)
    assert eng.flagged[4]["codes"] == ["file_failed"] and eng.stuck()[0].source == str(gone)


def test_photos_added_while_one_is_being_taken_get_the_numbers_after_it(eng, tmp_path):
    during(eng, lambda: eng.add_photos([tmp_path / "good.jpg"]))
    eng.capture()
    work(eng)
    assert piece(eng) == [1, 2] and eng.counter == 3


def test_a_piece_keeps_the_spelling_of_its_folder(eng):
    shoot(eng, 0)
    assert eng.set_prefix("book") == "BOOK" and eng.counter == 2


def test_a_note_of_a_photo_is_read_back_as_it_was(cfg):
    from pageturner.pages import half
    a = Shot("P", half(3, 1), "IMG.jpg", True, (half(3, 2), half(3, 1)), "tb", None, taken=5.0, error="offline")
    waiting.add(cfg["base_dir"], a)
    b, = waiting.of(cfg["base_dir"], "P")
    assert b == a._replace(late=True) and b.pages == a.pages
    waiting.renamed(cfg["base_dir"], "P", half(3, 1), 3)
    assert waiting.of(cfg["base_dir"], "P")[0].pages == (half(3, 2), 3)
    (Path(cfg["base_dir"]) / "P" / waiting.FOLDER / "bad.json").write_text("{")
    assert len(waiting.of(cfg["base_dir"], "P")) == 1


def test_settings_that_cannot_be_saved_do_not_stop_anything(cfg, monkeypatch):
    monkeypatch.setattr(settings, "replace_file", lambda *_a: (_ for _ in ()).throw(PermissionError("held")))
    assert settings.save_cfg(cfg) is False
    monkeypatch.undo()
    assert settings.save_cfg(cfg) is True and json.loads(settings.CFG_PATH.read_text())["counter" if "counter" in cfg else "base_dir"]


def test_text_that_cannot_be_opened_is_said_and_its_deep_read_kept(cfg):
    from pageturner.results import Results
    ocr = {"lines": [{"text": "hello", "box": [0, 0, .1, .1], "conf": .9}], "rv": 1}
    deep = {"chunks": [{"box": [0, 0, 1, 1]}], "lines": [{"text": "a long line of writing", "box": [0, .5, .5, .6], "chunk": 0}], "seconds": 1}
    folder = Path(cfg["base_dir"]) / "P"
    folder.mkdir(parents=True)
    r = Results(cfg)
    for n in (1, 2):
        (folder / f"P_{n:04d}.jpg").write_bytes(b"x")
        r.add("P", n, folder / f"P_{n:04d}.jpg", ocr)
        r.add_deep("P", n, dict(deep))
    (Path(cfg["base_dir"]) / "_ocr" / "P" / "P_0002.json").write_text('{"prefix": "P"')
    again = Results(cfg)
    again.load_saved()
    assert again.get("P", 1) and not again.get("P", 2) and again.unreadable == {"P": {2}}
    page = again.add("P", 2, folder / "P_0002.jpg", ocr)
    assert page["deep"]["lines"] and not again.unreadable["P"]
    assert "deep" not in again.add("P", 2, folder / "P_0002.jpg", ocr)          # read again on purpose: out of date
