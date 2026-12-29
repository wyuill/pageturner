import cv2
import numpy as np
import pytest

from pageturner import page_detect as pd
from conftest import EXAMPLES


def desk(w=1200, h=900):
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = (40, 80, 140)                                     # brown, saturated (BGR)
    noise = np.random.default_rng(1).integers(0, 20, (h, w, 1), dtype=np.uint8)
    return cv2.add(img, np.repeat(noise, 3, axis=2))


def page_on(img, corners):
    cv2.fillConvexPoly(img, np.int32(corners), (235, 238, 240))
    c = np.mean(corners, axis=0)
    for i in range(-5, 6):                                      # some "text"
        y = int(c[1] + i * 25)
        cv2.line(img, (int(c[0] - 150), y), (int(c[0] + 150), y), (60, 60, 60), 3)
    return img


def test_finds_rotated_page_corners():
    corners = np.float32([[400, 150], [820, 210], [760, 760], [330, 700]])
    f = pd.find_page(page_on(desk(), corners))
    assert f.found and f.confident and not f.cut and not f.covered
    assert np.abs(f.quad - pd.order_quad(corners)).max() < 0.02 * 1200


def test_cut_side_and_advice():
    corners = np.float32([[0, 150], [500, 150], [500, 750], [0, 750]])
    f = pd.find_page(page_on(desk(), corners))
    assert f.cut == ["left"]
    assert "move the page right" in pd.advice(f.cut)
    assert "move the page down" in pd.advice(["left"], 90) or "top" in pd.advice(["left"], 90)


SKIN = (140, 148, 185)                                          # BGR
WOOD = (115, 150, 180)                                          # a light table: skin is redder, less yellow


def wood(w=1200, h=900):
    noise = np.random.default_rng(1).integers(0, 20, (h, w, 1), dtype=np.uint8)
    return cv2.add(np.full((h, w, 3), WOOD, np.uint8), np.repeat(noise, 3, axis=2))


def test_hand_reaching_in_from_the_edge_is_covering():
    img = page_on(wood(), np.float32([[300, 150], [900, 150], [900, 750], [300, 750]]))
    cv2.rectangle(img, (0, 350), (480, 450), SKIN, -1)           # an arm from the left edge, over the page
    f = pd.find_page(img)
    assert f.found and f.covered and not f.confident


def test_skin_colour_away_from_the_frame_is_not_a_hand():
    img = page_on(wood(), np.float32([[300, 150], [900, 150], [900, 750], [300, 750]]))
    cv2.rectangle(img, (500, 300), (700, 450), SKIN, -1)         # e.g. a pink slip on the page
    assert not pd.find_page(img).covered


def test_white_floor_is_not_the_page():
    img = page_on(desk(), np.float32([[450, 200], [750, 200], [750, 560], [450, 560]]))
    img[700:, :] = (225, 228, 230)                               # bright floor across the bottom edge
    f = pd.find_page(img)
    assert f.quad[:, 1].max() < 650 and not f.cut


def test_flatten_and_split():
    img = page_on(desk(), np.float32([[200, 150], [1000, 150], [1000, 750], [200, 750]]))
    flat, f = pd.flatten(img)
    assert abs(flat.shape[1] - 800 * 1.03) < 40
    cv2.line(flat, (flat.shape[1] // 2 + 20, 0), (flat.shape[1] // 2 + 20, flat.shape[0]), (90, 90, 90), 9)
    a, b, at = pd.split_spread(flat, "lr", 0.03)
    assert abs(at - (0.5 + 20 / flat.shape[1])) < 0.02
    assert a.shape[1] + b.shape[1] > flat.shape[1]


def test_viewfinder_found_in_phone_screen():
    scr = np.zeros((1200, 540, 3), np.uint8)
    scr[150:870] = desk(540, 720)
    r = pd.find_viewfinder(scr)
    assert r and abs(r[1] - 0.125) < 0.01 and abs(r[3] - 0.275) < 0.01


@pytest.mark.skipif(not (EXAMPLES / "WO_170-7140_0006.jpg").exists(), reason="example photos not present")
def test_examples():
    f = pd.find_page(cv2.imread(str(EXAMPLES / "WO_202-248_0155.jpg")))
    assert f.cut                                           # the page runs off the photo
    f = pd.find_page(cv2.imread(str(EXAMPLES / "WO_202-248_0113.jpg")))
    assert f.covered                                       # hand over the page
    f = pd.find_page(cv2.imread(str(EXAMPLES / "WO_170-7140_0006.jpg")))
    assert f.found and not f.cut and not f.covered
