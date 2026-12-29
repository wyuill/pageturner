"""Faults found by an independent review of 0.2."""
import cv2
import numpy as np
import pytest

from pageturner import page_detect as pd
from pageturner.notes import NotesStore, page_uid
from pageturner.pages import load_meta, update_meta
from test_engine import engine, make_photos, shoot


def uid_of(cfg, n):
    return page_uid(cfg["base_dir"], "BOOK", n, create=False)


def image(e, n):
    return (e.folder() / f"BOOK_{n:04d}.jpg").read_bytes()


def test_a_failed_retake_is_not_left_as_kept(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    update_meta(cfg["base_dir"], "BOOK", 1, approved=True)
    e._report("BOOK", 1, ["copy_failed"], "copy failed", None, None)
    assert load_meta(cfg["base_dir"], "BOOK", 1)["approved"] is False


def test_loose_sheets_still_pauses_for_a_failed_photo(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    e.notes.set_setting("BOOK", "loose_sheets", True)
    e.running = True
    e._report("BOOK", 1, ["copy_failed"], "copy failed", None, None)
    assert e.paused


@pytest.mark.parametrize("change", ["retake", "new page", "rotation"])
def test_undoing_a_redetect_leaves_later_changes_alone(cfg, tmp_path, change):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    assert e.redetect([1]) == [1]
    if change == "retake":
        assert e.request_retake(1)
        shoot(e, 2)
    elif change == "new page":
        e.discard_page(1)
        shoot(e, 2)
    else:
        update_meta(cfg["base_dir"], "BOOK", 1, rotation="cw")
    now = image(e, 1), load_meta(cfg["base_dir"], "BOOK", 1)
    assert e.undo_redetect() == []
    assert (image(e, 1), load_meta(cfg["base_dir"], "BOOK", 1)) == now


def test_redetect_and_recrop_of_a_spread_leave_reused_numbers_alone(cfg, tmp_path):
    cfg["split_spread"] = True
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 2)                                     # pages 1 and 2
    e.discard_page(2)
    cfg["split_spread"] = False
    shoot(e, 0)                                     # a different, single photo takes number 2
    newer = image(e, 2), load_meta(cfg["base_dir"], "BOOK", 2)
    assert e.redetect_candidates([1, 2]) == [1, 2]
    e.redetect([1])
    assert e.recrop(1)
    e._do_recrop(*e.jobs.get_nowait()[1:])
    assert (image(e, 2), load_meta(cfg["base_dir"], "BOOK", 2)) == newer


def test_pages_whose_edges_were_not_found_are_redetected(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    update_meta(cfg["base_dir"], "BOOK", 1, cropped=False, codes=["not_found"], whole=False, how="none")
    e.redetect([1])
    assert load_meta(cfg["base_dir"], "BOOK", 1)["cropped"]
    assert e.recrop(1, crop=False)                  # but "use the whole photo" is remembered
    e._do_recrop(*e.jobs.get_nowait()[1:])
    e.redetect([1])
    assert not load_meta(cfg["base_dir"], "BOOK", 1)["cropped"]


def test_discarding_the_first_page_of_an_item_moves_it_on(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    shoot(e, 1)
    first, second = uid_of(cfg, 1), uid_of(cfg, 2)
    e.notes.start_item("BOOK", first, "March")
    moved = e.discard_page(1)
    assert [i["start_uid"] for i in e.notes.items("BOOK")] == [second]
    e.undo_discard(1, moved)
    assert [i["start_uid"] for i in e.notes.items("BOOK")] == [first]


def test_notes_that_cannot_be_read_are_never_written_over(cfg, monkeypatch):
    said = []
    s = NotesStore(cfg, on_error=said.append)
    s.update("P", "a", 1, note="precious")
    before = s.path("P").read_bytes()
    from pageturner import own_files
    own_files._cache.clear()
    with monkeypatch.context() as m:
        m.setattr(NotesStore, "_read", staticmethod(lambda p, tries=4: (_ for _ in ()).throw(PermissionError("in use"))))
        s.update("P", "b", 2, note="new")
    assert s.path("P").read_bytes() == before and any("NOT saved" in t for t in said)
    assert s.entry("P", "a")["note"] == "precious"


def test_an_outline_edge_that_is_only_a_fold_keeps_what_lies_beyond():
    img = np.full((800, 600, 3), (60, 90, 120), np.uint8)
    cv2.rectangle(img, (100, 100), (500, 700), (200, 215, 225), -1)          # the sheet
    half = np.float32([[100, 100], [500, 100], [500, 400], [100, 400]])      # outline stopping at a fold
    assert pd.weak_sides(img, half) == ["bottom"]
    find = pd.PageFind(quad=half, confident=True, size=(600, 800), weak=["bottom"])
    src, how = pd.source_quad(find)
    assert how == "box" and src[:, 1].max() == 799 and src[:, 0].max() < 599
