"""run_ocr turns sideways and upside-down pages the right way, using a stand-in reader that behaves like rapidocr:
it reads sideways lines confidently (it turns tall lines itself) and upside-down lines badly."""
import cv2
import numpy as np
import pytest

from pageturner import ocr

TURN = {"none": None, "cw": cv2.ROTATE_90_CLOCKWISE, "180": cv2.ROTATE_180, "ccw": cv2.ROTATE_90_COUNTERCLOCKWISE}


def page():
    """A wide page with a mark in its top-left corner, so the reader can tell which way up it is."""
    img = np.full((300, 400, 3), 255, np.uint8)
    img[0:30, 0:30] = 0
    return img


def fake_run(img):
    h, w = img.shape[:2]
    corner = {"tl": img[:15, :15].mean(), "tr": img[:15, -15:].mean(),
              "bl": img[-15:, :15].mean(), "br": img[-15:, -15:].mean()}
    dark = min(corner, key=corner.get)
    if w > h:                                             # lines run across: upright (mark top-left) or upside down
        conf = 0.95 if dark == "tl" else 0.55
        return [(np.array([[10, y], [w - 10, y], [w - 10, y + 12], [10, y + 12]]), "Some words here", conf)
                for y in range(40, h - 20, 30)]
    # sideways: tall lines, read as confidently as the upright page would be
    return [(np.array([[x, 10], [x + 12, 10], [x + 12, h - 10], [x, h - 10]]), "Some words here", 0.95)
            for x in range(40, w - 20, 30)]


@pytest.mark.parametrize("turned,want", [("none", "none"), ("180", "180"), ("cw", "ccw"), ("ccw", "cw")])
def test_page_is_turned_back(tmp_path, turned, want):
    img = page() if TURN[turned] is None else cv2.rotate(page(), TURN[turned])
    p = tmp_path / "p.png"
    cv2.imwrite(str(p), img)
    r = ocr.run_ocr(p, fake_run, {"max_side": 1800, "rot_180_conf": 0.75})
    assert r["rotation"] == want
    # boxes come back in the photo's own coordinates (0-1), whichever way it was read
    assert all(0 <= v <= 1 for line in r["lines"] for v in line["box"])
