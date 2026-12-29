"""Two pages in one photo: noticing it, splitting and joining later, and the page numbers for it."""
import json
from pathlib import Path

import numpy as np
import pytest

from pageturner import geometry
from pageturner import page_detect as pd
from pageturner import rename_page
from pageturner.image_checks import imread
from pageturner.notes import page_uid
from pageturner.pages import Half, file_no, half, load_meta, meta_path, numbers, page_no, page_path, ranges, update_meta
from test_engine import engine, make_photos, pages, shoot


def spread(h=1600, w=1200, at=.55, clear=True):
    """Two sheets, one above the other, that meet at `at`."""
    img = np.full((h, w, 3), 225, np.uint8)
    if clear:
        img[int(h * at):] = (190, 205, 215)
    return img


def lines(*spans, axis="tb", letters=40):
    """A line of writing at each of these places down (or across) the page."""
    return [{"text": "a" * letters, "conf": .95, "box": [.1, y, .9, y + .02] if axis == "tb" else [y, .1, y + .02, .9]} for y in spans]


BOTH = [.1, .2, .3, .4, .5, .6, .7, .8, .85, .9]


def test_two_pages_are_noticed_and_where_they_meet():
    two = pd.two_pages(spread(), lines(*BOTH))
    assert two["axis"] == "tb" and abs(two["at"] - .55) < .01
    side = pd.two_pages(spread().transpose(1, 0, 2), lines(*BOTH, axis="lr"))
    assert side["axis"] == "lr" and abs(side["at"] - .55) < .01


@pytest.mark.parametrize("img, read", [
    (spread(clear=False), lines(*BOTH)),                                   # no fold
    (spread(), lines(*[y for y in BOTH if y < .5])),                       # writing on one side only
    (spread(at=.8), lines(*BOTH)),                                         # an edge, but not about the middle
    (spread(), lines(*BOTH, letters=3)),                                   # hardly any writing
    (spread(), lines(*BOTH) + [{"text": "b" * 200, "conf": .95, "box": [.1, .4, .2, .7]}])])      # writing across the fold
def test_one_page_is_not_taken_for_two(img, read):
    assert pd.two_pages(img, read) is None


def test_a_photo_is_split_at_the_edge_between_the_pages():
    a, b, at = pd.split_spread(spread(at=.62), "tb", 0)
    assert abs(at - .62) < .01 and abs(a.shape[0] - 992) < 16


# ---------------------------------------------------------------- page numbers
A, B = half(2, 1), half(2, 2)


def test_the_numbers_of_halves():
    assert f"{A} {A:04d} {[B]}" == "2_1 0002_1 [2_2]" and sorted([3, B, A, 1]) == [1, A, B, 3] and int(B) == 2
    for saved in (A, 2.1, "2_1", "0002_1", json.loads(json.dumps(A))):
        assert page_no(saved) == A and isinstance(page_no(saved), Half)
    assert page_no("0012") == 12 and type(page_no(3)) is int and [page_no(x) for x in ("", None, "x", "2_3", "2_1_1", -1)] == [None] * 6
    assert page_no("120_2") == half(120, 2) and str(half(99999, 2)) == "99999_2" and half(A, 2) == B
    assert file_no("P", "P_0002_1.jpg") == A and file_no("P", "p_0003.JPG") == 3 and file_no("P", "P_0002_1.part.jpg") is None
    assert file_no("P", "Q_0002.jpg") is None and page_path("base", "P", B).name == "P_0002_2.jpg"


def test_ranges_of_pages_with_halves():
    assert ranges([1, A, B, 3]) == "1-3" and ranges([A, B]) == "2_1-2_2" and ranges([1, 2, 5]) == "1-2, 5"
    assert ranges([1, A, 3]) == "1-2_1, 3" and ranges([1, B, 3]) == "1, 2_2-3"          # not as if the other half were in it


def piece(base, ns):
    for n in ns:
        for f in rename_page.files(base, "P", n):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"was": n}), encoding="utf-8")


def there(base):
    return {n: {json.loads(f.read_text(encoding="utf-8"))["was"] for f in rename_page.files(base, "P", n) if f.exists()}
            for n in numbers(base, "P")}


def test_all_the_files_of_a_page_get_the_new_number(tmp_path):
    piece(tmp_path, [1, 2, 3])
    rename_page.files(tmp_path, "P", A)[2].write_text("text of a page discarded earlier")
    rename_page.rename(tmp_path, "P", 2, A)
    assert there(tmp_path) == {1: {1}, A: {2}, 3: {3}}
    assert len(list((tmp_path / "_ocr" / "P").glob("P_0002_1.json.earlier-*"))) == 1                   # nothing is written over
    for old, new in ((A, 3), (2, 7)):                                      # a page in the way, no such page
        with pytest.raises(OSError):
            rename_page.rename(tmp_path, "P", old, new)
    assert there(tmp_path) == {1: {1}, A: {2}, 3: {3}}


def test_a_rename_that_fails_is_undone_and_one_cut_short_is_finished(tmp_path, monkeypatch):
    piece(tmp_path, [1, 2, 3])
    real, count = rename_page.replace_file, []

    def fails(a, b):
        count.append(a)
        if len(count) == 4:
            raise PermissionError("held by another program")
        real(a, b)
    before = there(tmp_path)
    monkeypatch.setattr(rename_page, "replace_file", fails)
    with pytest.raises(OSError):
        rename_page.rename(tmp_path, "P", 2, A)
    assert there(tmp_path) == before and not (tmp_path / "P" / rename_page.NOTE).exists()

    class PowerCut(BaseException):
        pass
    for stop in range(2, 7):                                               # wherever it stops
        count.clear()

        def cut(a, b):
            count.append(a)
            if len(count) == stop:
                raise PowerCut
            real(a, b)
        monkeypatch.setattr(rename_page, "replace_file", cut)
        with pytest.raises(PowerCut):
            rename_page.rename(tmp_path, "P", 2, A)
        monkeypatch.setattr(rename_page, "replace_file", real)
        assert rename_page.finish(tmp_path) == ["P"] and rename_page.finish(tmp_path) == []
        assert there(tmp_path) == {1: {1}, A: {2}, 3: {3}}
        rename_page.rename(tmp_path, "P", A, 2)


# ---------------------------------------------------------------- the engine
def work(e):
    while e.do_next():
        pass


def split(e, n=2, axis="lr", at=None, **more):
    with e.quiet() as ok:
        assert ok
        out = e.split_pages({n: {"axis": axis, "at": at, **more}})
    work(e)
    return out


def meta(e, n):
    return load_meta(e.cfg["base_dir"], "BOOK", n)


@pytest.fixture
def three(cfg, tmp_path):
    """Three photos saved as one page each: a page, an open book, a page."""
    cfg["backup_dir"] = str(tmp_path / "backup")
    e, ev = engine(cfg, make_photos(tmp_path))
    for i in (0, 2, 0):
        shoot(e, i)
    pages(ev)
    return e, ev


def test_split_later_leaves_the_other_pages_alone(three):
    e, ev = three
    base = e.cfg["base_dir"]
    last, record = page_path(base, "BOOK", 3).read_bytes(), meta_path(base, "BOOK", 3).read_bytes()
    uid, whole = page_uid(base, "BOOK", 2), imread(page_path(base, "BOOK", 2)).shape
    update_meta(base, "BOOK", 2, rotation="180", rotation_set=True)
    assert split(e) == {2: (A, B)} and e.counter == 4 and e.last_saved == 3 and numbers(base, "BOOK") == {1, A, B, 3}
    assert page_path(base, "BOOK", 3).read_bytes() == last and meta_path(base, "BOOK", 3).read_bytes() == record
    a, b = meta(e, A), meta(e, B)
    assert a["uid"] == uid and b["uid"] not in (uid, meta(e, 1)["uid"], meta(e, 3)["uid"]) and a["pages"] == b["pages"] == [A, B]
    assert (a["side"], b["side"]) == ("first", "second") and b["rotation"] == "180" and b["rotation_set"] and a["original"] == b["original"]
    size = imread(page_path(base, "BOOK", A)).shape
    assert size[0] == whole[0] and .4 < size[1] / whole[1] < .65
    assert [p["n"] for p in pages(ev)] == [A, B]
    backup = Path(e.cfg["backup_dir"])
    assert numbers(backup, "BOOK") == {1, A, B, 3} and not meta_path(backup, "BOOK", 2).exists()       # no copy left under the old number
    assert json.loads(meta_path(backup, "BOOK", A).read_text())["uid"] == uid and e.sync_backup() == (0, 0)


def test_joining_puts_everything_back(three):
    e, ev = three
    base = e.cfg["base_dir"]
    before = {n: imread(page_path(base, "BOOK", n)) for n in (1, 2, 3)}
    old, uid = meta(e, 2), page_uid(base, "BOOK", 2)
    e.notes.update("BOOK", uid, 2, note="mine", tags=["a"])
    split(e)
    other = page_uid(base, "BOOK", B)
    e.notes.update("BOOK", other, B, note="other half", tags=["b"])
    e.notes.start_item("BOOK", other, "An item")
    with e.quiet() as ok:
        assert ok and e.join_pages(B) == (A, 2, B)
    work(e)
    assert e.counter == 4 and numbers(base, "BOOK") == numbers(e.cfg["backup_dir"], "BOOK") - {B} == {1, 2, 3}
    now = {n: imread(page_path(base, "BOOK", n)) for n in before}
    assert np.array_equal(now[1], before[1]) and np.array_equal(now[3], before[3]) and now[2].shape == before[2].shape
    assert np.abs(now[2].astype(int) - before[2]).mean() < .5              # the corners are kept to 1/100 of a pixel
    new = meta(e, 2)
    assert new["uid"] == uid and new["pages"] is None and new["geom"] == old["geom"] and new["one_page"]
    entry = e.notes.entry("BOOK", uid)
    assert entry["note"] == "mine\n\nother half" and entry["tags"] == ["a", "b"] and e.notes.items("BOOK")[0]["start_uid"] == uid


def test_pages_taken_as_two_can_be_joined_too(cfg, tmp_path):
    """They have numbers of their own, 1 and 2: the second is then not used, and page 3 stays page 3."""
    cfg["split_spread"] = True
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 2)
    cfg["split_spread"] = False
    shoot(e, 0)
    with e.quiet() as ok:
        assert ok and e.join_pages(2) == (1, 1, 2)
    work(e)
    assert numbers(cfg["base_dir"], "BOOK") == {1, 3} and meta(e, 1)["pages"] is None and e.counter == 4


def test_the_last_page_can_be_split_and_its_halves_discarded(three):
    e, ev = three
    a, b = half(3, 1), half(3, 2)
    split(e, 3)
    assert e.counter == 4 and e.last_saved == b
    shoot(e, 0)
    assert numbers(e.cfg["base_dir"], "BOOK") == {1, 2, a, b, 4}           # the next photo
    e.discard_page(4)
    moved = e.discard_page(b)
    assert e.counter == 4 and e.last_saved == a                            # 3_1 is still there
    e.set_prefix("BOOK")                                                   # and the same after opening the piece again
    assert e.counter == 4 and e.last_saved == a
    with e.quiet() as ok:
        assert ok and e.join_pages(a) == (a, 3, None)
    work(e)
    assert e.in_use(b) and not e.undo_discard(b, moved)                    # it is part of page 3 again
    e.discard_page(3)
    assert e.counter == 3 and e.last_saved == 2


def test_a_file_that_is_open_for_a_moment_does_not_stop_it(three):
    """Windows does not let a file be moved while something, such as the pictures in the strip, is reading it."""
    import threading
    e, ev = three
    for n, do in ((2, lambda: e.split_pages({2: {"axis": "lr"}})), (A, lambda: e.join_pages(A))):
        held = open(page_path(e.cfg["base_dir"], "BOOK", n), "rb")
        threading.Timer(.4, held.close).start()
        with e.quiet() as ok:
            assert ok and do()
        work(e)
    assert not meta(e, 2)["pages"] and numbers(e.cfg["base_dir"], "BOOK") == {1, 2, 3}


def test_a_page_that_cannot_be_split_keeps_its_number(three, monkeypatch):
    e, ev = three
    real = rename_page.replace_file

    def held(a, b):
        if Path(a).name == "BOOK_0002.jpg":
            raise PermissionError("in use")
        real(a, b)
    monkeypatch.setattr(rename_page, "replace_file", held)
    how = {"axis": "lr"}
    with e.quiet(), pytest.raises(OSError):
        e.split_pages({2: how})
    with e.quiet():
        assert list(e.split_pages({2: how, 3: how})) == [3]                # the others are split all the same
    work(e)
    assert numbers(e.cfg["base_dir"], "BOOK") == {1, 2, half(3, 1), half(3, 2)} and e.can_split(2)


def test_a_photo_seen_the_other_way_round(three):
    """An open book photographed upside down: the half on the right of the photo is the first page."""
    e, ev = three
    split(e, second_first=True)
    assert meta(e, A)["side"] == "second" and meta(e, B)["side"] == "first" and meta(e, A)["pages"] == [B, A]
    e.recrop(B)                                                            # and it stays so when the edges are found again
    work(e)
    assert meta(e, A)["side"] == "second" and meta(e, B)["side"] == "first"


def test_retaking_a_split_page_redoes_both_halves(three):
    e, ev = three
    split(e, second_first=True)
    before, uid = page_path(e.cfg["base_dir"], "BOOK", A).read_bytes(), meta(e, A)["uid"]
    assert e.request_retake(B) == A and e.retake_pair == (B, A)
    e.phone.i = 2
    assert e.capture()
    work(e)
    assert numbers(e.cfg["base_dir"], "BOOK") == {1, A, B, 3} and e.counter == 4 and e.last_saved == 3
    assert meta(e, A)["side"] == "second" and meta(e, A)["uid"] == uid and page_path(e.cfg["base_dir"], "BOOK", A).read_bytes() != before
    assert meta(e, A)["original"].endswith("BOOK_0002_spread.jpg")
    assert e.spread_pair(B) == (B, A) and isinstance(e.spread_pair(B)[0], Half)


def test_a_retake_asked_for_before_the_split_redoes_both(three):
    e, ev = three
    e.request_retake(2)
    split(e)
    assert e.retake == A and e.retake_pair == (A, B)
    with e.quiet():
        e.join_pages(A)
    work(e)
    assert e.retake == 2 and e.retake_pair is None


def test_a_fold_set_by_hand_stays_where_it_is(three):
    e, ev = three
    split(e, at=.4, by_hand=True)
    assert meta(e, A)["split_at"] == .4
    e.recrop(A, crop=False)
    work(e)
    m = meta(e, A)
    x = geometry.to_original(m["split_at"], .5, geometry.make_geom((1600, 1200), pd.box_quad(0, 0, 1600, 1200), (1600, 1200)))[0]
    assert abs(x - m["fold"][0]) < 3 and m["split_at"] != .4


def test_pins_go_with_their_half(three):
    e, ev = three
    base, uid = e.cfg["base_dir"], page_uid(e.cfg["base_dir"], "BOOK", 2)
    geom = meta(e, 2)["geom"]
    left, right = (e.notes.add_pin("BOOK", uid, 2, *geometry.to_original(x, .5, geom)) for x in (.2, .8))
    split(e)
    assert [p["id"] for p in e.notes.entry("BOOK", uid)["pins"]] == [left]
    assert [p["id"] for p in e.notes.entry("BOOK", page_uid(base, "BOOK", B))["pins"]] == [right]
    e.notes.write_csv(Path(base) / "notes.csv", ["BOOK"])
    assert "BOOK,2_2,pin 1" in (Path(base) / "notes.csv").read_text(encoding="utf-8-sig")


def test_finding_the_edges_again_keeps_the_halves(three):
    e, ev = three
    split(e)
    before = page_path(e.cfg["base_dir"], "BOOK", B).read_bytes()
    assert e.redetect_candidates([1, A, B, 3]) == [1, A, 3] and e.redetect([A]) == [A]
    assert meta(e, B)["pages"] == [A, B] and numbers(e.cfg["base_dir"], "BOOK") == {1, A, B, 3}
    assert e.undo_redetect() == [("BOOK", A), ("BOOK", B)] and page_path(e.cfg["base_dir"], "BOOK", B).read_bytes() == before


def test_cropping_another_piece_again(three):
    """The open piece's warnings and pages are left alone, and all of it can be undone at once."""
    e, ev = three
    base = e.cfg["base_dir"]
    e.set_prefix("OTHER")
    shoot(e, 0)
    pages(ev)
    e._flag(2, {"level": "check", "codes": [], "advice": "", "notes": ""})
    old = {k: page_path(base, *k).read_bytes() for k in (("BOOK", 2), ("OTHER", 1))}
    assert e.redetect([2, 3], prefix="BOOK") == [2, 3] and e.redetect([1]) == [1]
    assert 2 in e.flagged and [(p["prefix"], p["n"]) for p in pages(ev)] == [("BOOK", 2), ("BOOK", 3), ("OTHER", 1)]
    assert set(e.redetect_undo) == {"BOOK", "OTHER"} and len(list((Path(base) / "BOOK" / "_redetect_undo").glob("*/*.jpg"))) == 2
    assert e.undo_redetect() == [("BOOK", 2), ("BOOK", 3), ("OTHER", 1)] and not e.redetect_undo
    assert all(page_path(base, *k).read_bytes() == v for k, v in old.items())
    asked = iter([False, True])
    assert e.redetect([1, 2, 3], prefix="BOOK", stop=lambda: next(asked)) == [1]                      # stopped after the first
    assert e.undo_redetect() == [("BOOK", 1)]


def test_numbers_stay_put_while_a_photo_is_worked_on(three):
    e, ev = three
    e.jobs.put(("BOOK", 4, "x.jpg", False))
    with e.quiet() as ok:
        assert not ok
    e.jobs.get_nowait()
    with e.capture_lock, e.quiet() as ok:
        assert not ok


def test_the_buttons_say_what_a_photo_is(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    assert not meta(e, 1)["one_page"] and not meta(e, 1)["auto_split"]
    cfg["two_pages"] = "auto"
    shoot(e, 0)
    cfg["layout_auto"] = False                                             # "1 page" pressed
    shoot(e, 0)
    assert meta(e, 2)["auto_split"] and not meta(e, 2)["one_page"] and meta(e, 3)["one_page"] and not meta(e, 3)["auto_split"]
    e.recrop(3)
    work(e)
    assert meta(e, 3)["one_page"]                                          # still so after another crop
