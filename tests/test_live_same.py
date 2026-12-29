"""Live view: is the page in view still the one just photographed (not turned yet)?"""
from types import SimpleNamespace

import cv2
import numpy as np

from pageturner import page_detect as pd
from pageturner.engine import Engine
from pageturner.image_checks import similarity


def scene(seed, dx=0, dy=0, light=1.0):
    """A page of 'text' (dark strokes in lines) on a brown desk, as the live view sees it."""
    rng = np.random.default_rng(seed)
    img = np.full((480, 640, 3), (40, 70, 110), np.uint8)
    x0, y0 = 170 + dx, 50 + dy
    cv2.rectangle(img, (x0, y0), (x0 + 300, y0 + 390), (235, 238, 240), -1)
    for row in range(20):
        y = y0 + 20 + row * 18
        x = x0 + 15 + int(rng.integers(0, 30))
        end = x0 + 285 - int(rng.integers(0, 120))
        while x < end:
            w = int(rng.integers(8, 40))
            cv2.line(img, (x, y), (min(x + w, end), y), (30, 30, 30), int(rng.integers(2, 4)))
            x += w + int(rng.integers(5, 12))
    return np.clip(img.astype(np.float32) * light, 0, 255).astype(np.uint8)


def compare(ref_img, now_img):
    eng = SimpleNamespace(cfg={}, live_ref=None, live_thumb=None, live_same=None)
    Engine._live_compare(eng, ref_img, pd.find_page(ref_img, max_side=400))
    eng.live_ref = eng.live_thumb
    Engine._live_compare(eng, now_img, pd.find_page(now_img, max_side=400))
    return None if eng.live_same is None else similarity(eng.live_same)


def test_an_unturned_page_scores_high_even_if_it_shifts_a_little_or_the_light_changes():
    assert compare(scene(1), scene(1, dx=3, dy=-2, light=0.92)) >= 60


def test_the_next_page_scores_low():
    assert compare(scene(1), scene(2)) < 60
    assert compare(scene(3), scene(4, dx=2)) < 60


def test_nothing_to_compare_without_a_reference_or_a_page():
    eng = SimpleNamespace(cfg={}, live_ref=None, live_thumb=None, live_same=None)
    Engine._live_compare(eng, scene(1), pd.find_page(scene(1), max_side=400))
    assert eng.live_thumb is not None and eng.live_same is None
    blank = np.full((480, 640, 3), (40, 70, 110), np.uint8)
    eng.live_ref = eng.live_thumb
    Engine._live_compare(eng, blank, pd.find_page(blank, max_side=400))
    assert eng.live_same is None


def test_auto_waits_while_the_page_has_not_been_turned():
    eng = SimpleNamespace(cfg={}, retake=None, live_same=0.3)          # 97% alike
    assert Engine.live_unturned(eng)
    eng.live_same = 6.0                                                 # 40%: turned
    assert not Engine.live_unturned(eng)
    eng.live_same, eng.retake = 0.3, 5                                  # retaking an old page: never hold
    assert not Engine.live_unturned(eng)
    eng.retake, eng.cfg = None, {"wait_for_turn": False}
    assert not Engine.live_unturned(eng)
    eng.cfg, eng.live_same = {}, None                                   # nothing to compare yet
    assert not Engine.live_unturned(eng)
