import queue
import shutil
import time
from pathlib import Path

import cv2
import numpy as np

from pageturner.engine import Engine
from pageturner.pages import load_meta
from pageturner.phone import FakePhone, Phone
from test_page_detect import desk, page_on


_photos = {}


def make_photos(tmp_path):
    """The three test photos, drawn once and copied for each test."""
    if not _photos:
        _draw_photos(tmp_path)
        _photos.update({p.name: p.read_bytes() for p in (tmp_path / f"{n}.jpg" for n in ("good", "cut", "spread"))})
    out = [tmp_path / name for name in _photos]
    for p in out:
        p.write_bytes(_photos[p.name])
    return out


def _draw_photos(tmp_path):
    good = page_on(desk(1200, 1600), np.float32([[200, 250], [1000, 250], [1000, 1350], [200, 1350]]))
    cut = page_on(desk(1200, 1600), np.float32([[0, 250], [700, 250], [700, 1350], [0, 1350]]))
    spread = page_on(desk(1600, 1200), np.float32([[150, 200], [1450, 200], [1450, 1000], [150, 1000]]))
    for name, img in (("good", good), ("cut", cut), ("spread", spread)):
        cv2.imwrite(str(tmp_path / f"{name}.jpg"), img)


class Phone2(FakePhone):
    def pull(self, name, dest):                 # keep the photo's own orientation
        shutil.copy2(self.shots[name], dest)


def engine(cfg, photos):
    ev = queue.Queue()
    e = Engine(cfg, Phone2(cfg, photos), ev)
    e.set_prefix("BOOK")
    return e, ev


def pages(ev):
    out = []
    while True:
        try:
            x = ev.get_nowait()
        except queue.Empty:
            return out
        if x["type"] == "page":
            out.append(x)


def shoot(e, idx):
    e.phone.i = idx
    assert e.capture()
    e.finish(*e.jobs.get_nowait())


def test_single_page_saved_flat_with_original(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    p = pages(ev)[-1]
    assert p["n"] == 1 and p["level"] == "ok", p
    saved = cv2.imread(p["path"])
    assert saved.shape[0] < 1300 and saved.shape[1] < 950       # cropped to the page
    assert Path(p["original"]).exists() and "_originals" in p["original"]
    assert load_meta(cfg["base_dir"], "BOOK", 1)["cropped"]


def test_cut_page_is_problem_and_pauses(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    e.running = True
    shoot(e, 1)
    p = pages(ev)[-1]
    assert p["level"] == "problem" and "cut_left" in p["codes"]
    assert "move the page right" in p["advice"]
    assert e.paused and 1 in e.flagged
    e.approve_page(1)
    assert not e.paused and 1 not in e.flagged
    assert load_meta(cfg["base_dir"], "BOOK", 1)["approved"]


def test_spread_split_and_pair_retake(cfg, tmp_path):
    cfg["split_spread"] = True
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 2)
    ps = pages(ev)
    assert [p["n"] for p in ps] == [1, 2] and e.counter == 3
    assert e.spread_pair(2) == (1, 2)
    assert e.request_retake(2) == 1 and e.retake_pair
    e.approve_page(1)
    assert e.retake is None and not e.retake_pair            # bug fix: pair flag cleared too
    e.request_retake(2)
    shoot(e, 2)
    assert [p["n"] for p in pages(ev)] == [1, 2] and e.counter == 3   # replaced both, no new pages


def test_discard_and_undo(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    moved = e.discard_page(1)
    assert moved and not (Path(cfg["base_dir"]) / "BOOK" / "BOOK_0001.jpg").exists() and e.counter == 1
    assert e.undo_discard(1, moved) and e.counter == 2


def test_recrop_whole_photo(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    pages(ev)
    e.recrop(1, crop=False)
    job = e.jobs.get_nowait()
    e._do_recrop(*job[1:])
    p = pages(ev)[-1]
    assert cv2.imread(p["path"]).shape[:2] == (1600, 1200)


def test_shoot_and_wait_ignores_existing_photos(cfg, monkeypatch):
    ph = Phone(cfg)
    state = {"files": {"OLD_1.jpg", "OLD_2.jpg"}, "fired": False}

    def adb(*args, timeout=20):
        if args[:2] == ("shell", "ls"):
            return "\n".join(sorted(state["files"])).encode()
        if args[:2] == ("shell", "input"):
            state["fired"] = True
            state["files"].add("NEW_3.jpg")
            return b""
        if args[:2] == ("shell", "stat"):
            return b"1234"
        return b""
    monkeypatch.setattr(ph, "adb", adb)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    known = set()                                   # e.g. the phone was plugged in after start-up
    assert ph.shoot_and_wait(known) == "NEW_3.jpg"


def test_spread_cut_only_on_its_own_half(cfg, tmp_path):
    cfg["split_spread"] = True
    img = page_on(desk(1600, 1200), np.float32([[300, 200], [1600, 200], [1600, 1000], [300, 1000]]))  # runs off the right
    p = tmp_path / "s.jpg"
    cv2.imwrite(str(p), img)
    e, ev = engine(cfg, [p])
    shoot(e, 0)
    left, right = pages(ev)
    assert "cut_right" in right["codes"] and "cut_right" not in left["codes"]
    assert "spread_cut" in left["codes"] and left["level"] == "problem"


def test_pair_retake_splits_even_after_layout_changed(cfg, tmp_path):
    cfg["split_spread"] = True
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 2)
    pages(ev)
    cfg["split_spread"] = False                    # user switched to "1 page" before retaking the spread
    e.request_retake(2)
    shoot(e, 2)
    assert [p["n"] for p in pages(ev)] == [1, 2] and e.counter == 3


def test_recrop_keeps_rotation_and_book(cfg, tmp_path):
    from pageturner.pages import update_meta
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    pages(ev)
    update_meta(cfg["base_dir"], "BOOK", 1, rotation="cw", rotation_set=True)
    e.recrop(1)                                    # find the edges again
    e.set_prefix("OTHER")                          # book switched before the job ran
    job = e.jobs.get_nowait()
    e._do_recrop(*job[1:])
    p = pages(ev)[-1]
    assert p["prefix"] == "BOOK" and "BOOK" in p["path"]
    assert not (Path(cfg["base_dir"]) / "OTHER" / "OTHER_0001.jpg").exists()
    m = load_meta(cfg["base_dir"], "BOOK", 1)
    assert m["rotation"] == "cw" and m["rotation_set"]


def test_second_photo_while_one_is_being_taken_is_ignored(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    with e.capture_lock:                          # a photo is already being taken
        assert e.capture() is False
    assert e.counter == 1 and e.jobs.empty()
    assert e.capture() and e.counter == 2
