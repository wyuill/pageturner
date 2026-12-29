"""Cropping to the one sheet with the writing on it, and levelling its lines (the outlining model itself is not needed here)."""
import cv2
import numpy as np
import pytest

from pageturner import geometry
from pageturner import page_detect as pd
from pageturner import sheets
from pageturner.pages import load_meta, update_meta
from test_engine import engine, make_photos, pages, shoot

W, H = 768, 1024
UPPER, LOWER = np.float32([[100, 100], [660, 100], [660, 480], [100, 480]]), np.float32([[100, 500], [660, 500], [660, 900], [100, 900]])
SMALL = np.float32([[300, 560], [600, 560], [600, 840], [300, 840]])


def outline(q, **more):
    return {"q": q, "area": cv2.contourArea(q) / (W * H), "sure": .95, "firm": .95, "straight": .96, **more}


def scene(*quads):
    """Sheets of different colours on a dark desk."""
    img = np.full((H, W, 3), 60, np.uint8)
    for q, colour in zip(quads, ((225, 230, 232), (190, 205, 215), (240, 240, 240))):
        cv2.fillConvexPoly(img, np.int32(q), colour)
    return img


def words(q, letters=40, rows=10):
    x, y = q.mean(0)
    return [(x, y + d, letters) for d in range(-5 * rows, 5 * rows, 10)]


NO_INK = np.zeros((H // 2, W // 2), np.float32)


def test_the_sheet_with_the_words_is_chosen():
    found = [outline(UPPER), outline(LOWER)]
    assert sheets.choose(scene(UPPER, LOWER), found, words(LOWER), NO_INK) == 1


def test_a_small_sheet_on_a_bigger_one_of_another_colour():
    found = [outline(UPPER), outline(LOWER), outline(SMALL)]
    img = scene(UPPER, LOWER, SMALL)
    assert sheets.choose(img, found, words(SMALL), NO_INK) == 2
    # words on the bigger sheet as well: that is the page
    assert sheets.choose(img, found, words(SMALL) + [(150, y, 40) for y in range(600, 700, 10)], NO_INK) == 1


def test_the_whole_file_is_kept_when_another_sheet_may_be_the_page():
    img, found = scene(UPPER, LOWER), [outline(UPPER), outline(LOWER)]
    assert sheets.choose(img, found, words(UPPER) + words(LOWER), NO_INK) is None            # words on both
    # printed words on the turned-over sheet, and a page below on which nothing could be read (handwriting)
    assert sheets.choose(img, found, words(UPPER), NO_INK) is None
    ink = NO_INK.copy()
    ink[80:220, 80:300] = .1                                                                 # strong writing nobody could read above
    assert sheets.choose(img, found, words(LOWER), ink) is None


def test_a_block_of_text_is_not_a_sheet():
    block = np.float32([[200, 600], [560, 600], [560, 800], [200, 800]])                     # nothing changes at its edges
    assert sheets.choose(scene(UPPER, LOWER), [outline(LOWER), outline(block)], words(block), NO_INK) == 0
    assert sheets.choose(scene(UPPER, LOWER), [outline(block)], words(block), NO_INK) is None


def test_little_read_goes_by_the_dark_ink():
    img, found, ink = scene(UPPER, LOWER), [outline(UPPER), outline(LOWER)], NO_INK.copy()
    assert sheets.choose(img, found, [], ink) is None
    ink[270:420, 80:300] = .1
    assert sheets.choose(img, found, [], ink) == 1


def test_words_beside_the_file_do_not_count():
    beside = [(740, y, 60) for y in range(300, 400, 10)]
    assert sheets.choose(scene(UPPER, LOWER), [outline(UPPER), outline(LOWER)], words(LOWER) + beside, NO_INK) == 1


def test_find_needs_the_download_and_a_real_gain(cfg, monkeypatch):
    img = scene(UPPER, LOWER)
    assert sheets.find(cfg, img, words(LOWER)) is None                                       # not installed
    monkeypatch.setattr(sheets, "installed", lambda c: True)

    class Model:
        outlines = staticmethod(lambda small: [outline(UPPER), outline(LOWER)])
    assert np.allclose(sheets.find(cfg, img, words(LOWER), outliner=Model), LOWER)
    assert sheets.find(cfg, img, words(LOWER), now=LOWER * 1.02, outliner=Model) is None     # it is cropped to that already
    assert sheets.find(cfg, cv2.resize(img, None, fx=2, fy=2), [(x * 2, y * 2, n) for x, y, n in words(LOWER)],
                       outliner=Model) == pytest.approx(LOWER * 2)


def test_words_on_the_very_edge_are_taken_in():
    line = [(640, 700, 20, [(560, 690), (690, 690), (690, 710), (560, 710)])]                # a line that runs on beyond the sheet
    q = sheets._reach(LOWER, line)
    assert np.allclose(q[:, 0], [100, 690, 690, 100], atol=1) and np.allclose(q[:, 1], LOWER[:, 1], atol=1)
    far = [(740, 700, 20, [(720, 690), (760, 690), (760, 710), (720, 710)])]                 # a slip lying beside it
    assert np.allclose(sheets._reach(LOWER, far), LOWER, atol=.5)


# ---------------------------------------------------------------- level lines
def sloping(angle, n=8, turn=0):
    """Lines on a photo that slope down to the right by this angle (turn: and then lie sideways)."""
    a = np.radians(angle + turn)
    along, down = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    return [(*(np.array([400, 500]) + down * d - along * 150), *(np.array([400, 500]) + down * d + along * 150)) for d in range(-20 * n, 20 * n, 40)]


SRC = pd.box_quad(20, 30, 780, 960)


@pytest.mark.parametrize("turn", [0, 90, 180, 270])
@pytest.mark.parametrize("angle", [-11, -1.5, 0, 3.0])
def test_slope_whichever_way_up_the_writing_is(angle, turn):
    assert pd.slope(sloping(angle, turn=turn), SRC) == pytest.approx(angle, abs=.1)


def test_no_slope_when_the_lines_do_not_agree():
    assert pd.slope(sloping(3)[:2], SRC) == 0                                                # too few
    assert pd.slope(sloping(-4) + sloping(5), SRC) == 0                                      # two sheets
    assert pd.slope(sloping(32), SRC) == 0 and pd.slope([], SRC) == 0


def test_straightened_lines_are_level_and_places_still_match():
    lines = sloping(6)
    level = pd.straighten(SRC, pd.slope(lines, SRC))
    assert pd.slope(lines, level) == 0
    geom = geometry.make_geom((800, 1000), level, pd.warp_size(level))
    for x, y in SRC:                                                                         # nothing of the page is cut off
        assert all(-.002 <= v <= 1.002 for v in geometry.to_page(x, y, geom))
    fx, fy = geometry.to_page(400, 500, geom)
    assert geometry.to_original(fx, fy, geom) == pytest.approx((400, 500), abs=.5)


@pytest.mark.parametrize("rot", ["none", "cw", "ccw", "180"])
def test_the_reader_notes_the_slope_on_the_page_as_saved(rot):
    from pageturner import ocr
    w, h = 800, 1000
    lines = sloping(4)
    raw = []
    for x0, y0, x1, y1 in lines:                                                             # as found on the page turned upright
        (a, b), (c, d) = (geometry.turn(x / w, y / h, rot) for x, y in ((x0, y0), (x1, y1)))
        rw, rh = (w, h) if rot in ("none", "180") else (h, w)
        p, q = np.array([a * rw, b * rh]), np.array([c * rw, d * rh])
        n = np.array([-(q - p)[1], (q - p)[0]]) / 300 * 12
        raw.append((np.array([p, q, q + n, p + n]), "Intelligence", .9))
    raw.append((np.array([[0, 0], [300, 90], [300, 102], [0, 12]]), "not sure of this", .3))
    out = ocr._slopes(raw, rw, rh, rot)
    assert len(out) == len(lines) and np.allclose(np.array(out) * [w, h, w, h], lines, atol=.2)


# ---------------------------------------------------------------- in the engine
SHEET = [[300, 400], [900, 400], [900, 1200], [300, 1200]]


@pytest.fixture
def taken(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    pages(ev)
    return e, ev


def meta(e, n=1):
    return load_meta(e.cfg["base_dir"], "BOOK", n)


def run_jobs(e):
    while not e.jobs.empty():
        job = e.jobs.get_nowait()
        assert job[0] == "__tidy__"
        e._do_tidy(*job[1:])


def test_a_new_page_is_cropped_to_its_sheet_once_it_is_read(taken):
    e, ev = taken
    assert meta(e)["tidy"] == "wait" and e.to_tidy("BOOK", 1) is None                         # not installed: only levelled
    uid = meta(e)["uid"]
    update_meta(e.cfg["base_dir"], "BOOK", 1, approved=True, rotation="cw", rotation_set=True)
    assert e.tidy("BOOK", 1, {}, SHEET)
    run_jobs(e)
    m, page = meta(e), pages(ev)[-1]
    assert m["how"] == "sheet" and m["tidy"] is None and np.allclose(m["quad"], SHEET) and m["codes"] == []
    assert m["uid"] == uid and m["approved"] and m["rotation"] == "cw" and page["tidied"]
    assert not e.tidy("BOOK", 1, {}, SHEET)                                                   # read again, but not cropped again


def test_nothing_better_leaves_the_page_alone(taken):
    e, ev = taken
    before = (e.folder() / "BOOK_0001.jpg").read_bytes()
    assert not e.tidy("BOOK", 1, {}) and e.jobs.empty()
    assert (e.folder() / "BOOK_0001.jpg").read_bytes() == before and meta(e)["tidy"] is None


def test_a_crop_made_by_hand_meanwhile_wins(taken):
    e, ev = taken
    assert e.tidy("BOOK", 1, {}, SHEET)
    job = e.jobs.get_nowait()
    e.recrop(1, quad=[[210, 260], [990, 260], [990, 1340], [210, 1340]])
    e._do_recrop(*e.jobs.get_nowait()[1:])
    e._do_tidy(*job[1:])
    assert meta(e)["manual_quad"] and meta(e)["how"] == "warp" and meta(e)["tidy"] is None


def test_a_page_cropped_by_hand_with_cropping_off_stays_cropped(taken):
    e, ev = taken
    e.cfg["auto_crop"] = False
    e.recrop(1)
    e._do_recrop(*e.jobs.get_nowait()[1:])
    assert e.tidy("BOOK", 1, {}, SHEET)
    run_jobs(e)
    assert meta(e)["cropped"] and meta(e)["how"] == "sheet"


def test_whole_file_is_remembered(taken, monkeypatch):
    e, ev = taken
    e.cfg["crop_sheet"] = True
    monkeypatch.setattr(sheets, "installed", lambda c: True)
    assert e.to_tidy("BOOK", 1)
    e.recrop(1, whole_file=True)
    e._do_recrop(*e.jobs.get_nowait()[1:])
    assert meta(e)["whole_file"] and e.to_tidy("BOOK", 1) is None and meta(e)["tidy"] == "wait"     # its lines may still be levelled
    e.recrop(1)
    e._do_recrop(*e.jobs.get_nowait()[1:])
    assert not meta(e)["whole_file"] and e.to_tidy("BOOK", 1)
    e.notes.set_setting("BOOK", "crop", "file")                                               # the same for the whole piece
    assert e.to_tidy("BOOK", 1) is None


def test_a_failed_crop_is_not_tried_for_ever(taken, monkeypatch):
    e, ev = taken
    assert e.tidy("BOOK", 1, {}, SHEET)
    monkeypatch.setattr(e, "process", lambda *a, **k: 1 / 0)
    assert e.do_next() and not e.do_next()
    assert meta(e)["tidy"] is None and meta(e)["how"] == "warp"


def test_no_stop_for_a_page_that_is_only_cropped_better(taken):
    e, ev = taken
    e.running, e.paused = True, False
    e._report("BOOK", 1, ["covered"], "", None, None, tidied=True)
    assert not e.paused and 1 not in e.flagged


def test_redetect_uses_what_was_read_and_can_be_undone(taken, monkeypatch):
    e, ev = taken
    e.tidy("BOOK", 1, {})
    before = (e.folder() / "BOOK_0001.jpg").read_bytes()
    monkeypatch.setattr(sheets, "installed", lambda c: True)
    monkeypatch.setattr(sheets, "Outliner", lambda c, threads: "model")
    monkeypatch.setattr(sheets, "find", lambda cfg, img, words, now, outliner: np.float32(SHEET) if words and outliner == "model" else None)
    e.cfg["crop_sheet"] = True
    text = {"rotation": "none", "lines": [{"text": "Headquarters", "conf": .9, "box": [.3, .4, .5, .42]}]}
    assert e.redetect([1], text_of=lambda n: text) == [1]
    assert meta(e)["how"] == "sheet" and meta(e)["tidy"] == "wait"
    # that reading did not note how much the lines slope. Once it is read again they are made level, on the same sheet
    assert e.to_tidy("BOOK", 1) is None and e.tidy("BOOK", 1, {"slopes": [[.2, y, .8, y + .05] for y in (.3, .5, .7)]})
    run_jobs(e)
    assert meta(e)["how"] == "sheet" and meta(e)["turned"] == pytest.approx(6.3, abs=.2) and np.allclose(meta(e)["quad"], SHEET)
    # found afresh the next time: its text now says nothing about the rest of the photo
    assert e.read_says(1, meta(e), cv2.imread(str(e.original_of(1))), text) is None
    assert e.undo_redetect() == [("BOOK", 1)] and (e.folder() / "BOOK_0001.jpg").read_bytes() == before


def test_a_page_read_after_redetecting_can_still_be_undone(taken):
    e, ev = taken
    before = (e.folder() / "BOOK_0001.jpg").read_bytes()
    e.redetect([1])                                                                           # never read: looked at once it is
    assert meta(e)["tidy"] == "wait" and e.tidy("BOOK", 1, {}, SHEET)
    run_jobs(e)
    assert meta(e)["how"] == "sheet" and e.undo_redetect() == [("BOOK", 1)]
    assert (e.folder() / "BOOK_0001.jpg").read_bytes() == before


def test_only_edges_the_sheet_reaches_are_warned_about(taken):
    e, ev = taken
    img = cv2.imread(str(e.original_of(1)))
    e.settings = lambda prefix=None: {"loose_sheets": False, "crop": "auto", "ignore": []}
    assert e.analyse("BOOK", img, sheet=SHEET)["codes"] == []
    assert not e._leaves(np.float32(SHEET), (1200, 1600), "left") and e._leaves(np.float32(SHEET) - [300, 0], (1200, 1600), "left")
