"""A page cropped to something without text, when there is text elsewhere on its photo: the whole photo is used."""
import cv2
import numpy as np
import pytest

from pageturner import ocr
from pageturner.pages import load_meta, page_path, update_meta
from test_editing_ui import lines
from test_engine import engine, make_photos, shoot


@pytest.fixture
def cropped(cfg, tmp_path):
    e, _ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    assert load_meta(cfg["base_dir"], "BOOK", 1)["cropped"]
    return e, cfg["base_dir"]


def test_the_whole_photo_is_used_and_only_once(cropped):
    e, base = cropped
    saved = []
    e.on_saved = lambda prefix, n, *_a: saved.append(n)
    before = cv2.imread(str(page_path(base, "BOOK", 1))).shape
    assert e.uncrop("BOOK", 1) and e.do_next()
    m = load_meta(base, "BOOK", 1)
    after = cv2.imread(str(page_path(base, "BOOK", 1))).shape
    assert saved == [1] and not m["cropped"] and m["uncropped"] and after[0] > before[0] and after[1] > before[1]
    assert e.recrop(1) and e.do_next()                                     # you want it cropped after all
    assert load_meta(base, "BOOK", 1)["cropped"] and not e.uncrop("BOOK", 1)


@pytest.mark.parametrize("chosen", ({"manual_quad": True}, {"whole_file": True}, {"pages": [1, 2]}))
def test_your_own_crop_is_left_alone(cropped, chosen):
    e, base = cropped
    update_meta(base, "BOOK", 1, **chosen)
    assert e.may_uncrop("BOOK", 1) is None and not e.uncrop("BOOK", 1)


def test_if_it_cannot_be_done_the_page_is_still_read(cropped, monkeypatch):
    e, base = cropped
    saved = []
    e.on_saved = lambda prefix, n, *_a: saved.append(n)

    def fails(*_a, **_k):
        raise OSError("disk")
    monkeypatch.setattr(e, "process", fails)
    assert e.uncrop("BOOK", 1) and e.do_next()
    assert saved == [1] and load_meta(base, "BOOK", 1)["cropped"] and e.may_uncrop("BOOK", 1) is None


def test_only_a_page_without_text_is_looked_at_again(monkeypatch):
    looked = []

    def whole(texts):
        monkeypatch.setattr(ocr, "run_ocr", lambda path, _run, opts: looked.append((path, opts["adjust"])) or {"lines": lines(texts)})
    whole(["Captain Rowe arrived from Naples"])
    opts = {"max_side": 1800, "adjust": {"contrast": 9}}
    assert ocr.text_outside({"lines": []}, "o.jpg", None, opts) and looked == [("o.jpg", None)]
    assert not ocr.text_outside({"lines": lines(["Capt Smith"])}, "o.jpg", None, opts) and len(looked) == 1      # short, but text
    whole(["a"])
    assert not ocr.text_outside({"lines": []}, "o.jpg", None, opts)                                              # blank: keeps its crop


def test_a_dark_page_beside_a_bright_blank_one(cfg, tmp_path):
    """With the real detector and reader."""
    photo = np.full((1600, 2200, 3), (38, 44, 50), np.uint8)
    photo[150:1450, 1000:2000] = (238, 242, 244)                           # blank and bright
    photo[250:1350, 120:900] = (62, 72, 80)                                # dark, with writing
    for i in range(6):
        cv2.putText(photo, "CAPTAIN ROWE TO BARI", (160, 400 + 140 * i), cv2.FONT_HERSHEY_SIMPLEX, 1.7, (225, 225, 225), 4, cv2.LINE_AA)
    path = tmp_path / "dark.jpg"
    cv2.imwrite(str(path), photo)
    cfg["check_blur"] = False
    e, _ev = engine(cfg, [path])
    shoot(e, 0)
    page, run = page_path(cfg["base_dir"], "BOOK", 1), ocr._load_rapid()
    opts = {"max_side": 1800, "rot_180_conf": .78}
    res = ocr.run_ocr(page, run, opts)
    assert not res["lines"]                                                # the wrong one was taken for the page
    assert ocr.text_outside(res, str(e.may_uncrop("BOOK", 1)), run, opts)
    assert e.uncrop("BOOK", 1) and e.do_next()
    assert any("ROWE" in l["text"].upper() for l in ocr.run_ocr(page, run, opts)["lines"])
