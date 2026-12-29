"""Writing on the back of the paper, seen through it, is left out of a page's text."""
import cv2
import numpy as np
import pytest

from pageturner import ocr
from pageturner.ui.widgets.page_panel import page_checks

OPTS = {"max_side": 1800, "retry_below": 0, "force_rot": "none"}


def page(tmp_path, dark):
    """A page with a bar for each line of writing: how dark each is."""
    img = np.full((900, 600, 3), 240, np.uint8)
    for i, d in enumerate(dark):
        img[20 + 40 * i:40 + 40 * i, 60:260] = 240 - d
        img[20 + 40 * i:40 + 40 * i, 60:140] = 235                   # paper at the start of the line
    p = tmp_path / "p.png"
    cv2.imwrite(str(p), img)
    return str(p)


def reader(lines, tries):
    """lines: [(text, confidence, {flip: (text, confidence)})]. A line is known by how far down the page it is."""
    def run(img):
        return [(np.array([[60, 20 + 40 * i], [260, 20 + 40 * i], [260, 40 + 40 * i], [60, 40 + 40 * i]], float), t, c)
                for i, (t, c, _back) in enumerate(lines)]

    def read(crops):
        k = len(tries)
        tries.append(len(crops))
        doubtful = [b for _t, c, b in lines if c < ocr.THROUGH_BELOW]              # all as long: tried in order, 8 first
        flip, some = (0, doubtful[:8]) if k == 0 else (1, doubtful[:8]) if k == 1 else (read.rest, doubtful[8:])
        return [b.get(flip, ("", 0.0)) for b in some]
    run.read, read.rest = read, 0
    return run


BACK = {0: ("Routine screening", .95)}
GOOD = [("Capt Smith to Bari", .97, {})] * 5


def test_writing_showing_through_is_left_out(tmp_path):
    lines = GOOD + [("eniтuoЯ", .4, BACK)] * 10 + [("faint pencil", .5, {0: ("k", .9)}), ("ab", .55, {})]
    tries = []
    r = ocr.run_ocr(page(tmp_path, [150] * 5 + [30] * 10 + [90, 25]), reader(lines, tries), OPTS)
    assert [l["text"] for l in r["lines"]] == ["Capt Smith to Bari"] * 5 + ["faint pencil"]          # the pencil is darker than what shows through
    assert len(r["through"]) == 11 and len(r["unread"]) == 1 and r["readable"] > .8
    assert tries == [8, 8, 4]                                          # both ways on a few, then the rest one way
    p = {"codes": [], "approved": False, "how": "x", "cropped": True}
    tip = next(t for _lv, s, t in page_checks({}, p, {"ocr": {**r, "rv": 2}}) if "text read" in s)
    assert "11 areas" in tip and "back of the paper" in tip


@pytest.mark.parametrize("back", [{}, {0: ("ab", .99)}, {0: ("Routine", .54)}])
def test_faint_writing_is_kept(tmp_path, back):
    """It reads no better backwards, or only as a letter or two."""
    r = ocr.run_ocr(page(tmp_path, [150] * 5 + [30] * 10), reader(GOOD + [("fnt pncl", .45, back)] * 10, []), OPTS)
    assert r["through"] == [] and len(r["unread"]) == 10


def test_most_pages_are_not_checked(tmp_path):
    tries = []
    r = ocr.run_ocr(page(tmp_path, [150] * 7), reader(GOOD + [("fnt", .45, BACK)] * 2, tries), OPTS)
    assert not tries and r["through"] == [] and len(r["unread"]) == 2


def test_second_try_doesnt_bring_it_back(tmp_path):
    lines = GOOD[:1] + [("smudge", .3, {})] * 4 + [("eniтuoЯ", .55, BACK)] * 6
    r = ocr.run_ocr(page(tmp_path, [150] + [100] * 4 + [30] * 6), reader(lines, []), {**OPTS, "retry_below": .7})
    assert len(r["through"]) == 6 and len(r["unread"]) == 4 and [l["text"] for l in r["lines"]] == ["Capt Smith to Bari"]


def test_a_sideways_page_gives_its_places_on_the_unturned_photo(tmp_path):
    lines = GOOD + [("eniтuoЯ", .4, BACK)] * 6
    img = cv2.imread(page(tmp_path, [150] * 5 + [30] * 6))
    cv2.imwrite(str(tmp_path / "s.png"), cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE))
    r = ocr.run_ocr(str(tmp_path / "s.png"), reader(lines, []), {**OPTS, "force_rot": "cw"})
    x0, y0, x1, y1 = r["through"][0]
    assert len(r["through"]) == 6 and x1 - x0 < y1 - y0 and 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1


def test_only_pages_it_could_matter_to_are_offered_again(window):
    _app, ctl, _win = window
    o = {"lines": [], "unread": [[0, 0, .1, .1]] * 3, "rv": 2, "engine": "rapidocr"}
    assert ctl.text_outdated({"ocr": o})
    assert not ctl.text_outdated({"ocr": {**o, "through": []}}) and not ctl.text_outdated({"ocr": {**o, "unread": o["unread"][:2]}})
