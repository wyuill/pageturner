import numpy as np

from pageturner import adjust as adj


def page():
    """Yellowish paper getting darker to the right (a shadow), with a dark stroke of 'ink'."""
    g = np.tile(np.linspace(220, 140, 200, dtype=np.float32), (100, 1))
    g[49:52, 20:180] = 40                                      # a pen stroke, 3 px
    img = np.dstack([g * 0.8, g, g]).astype(np.uint8)          # BGR: less blue = yellow
    return img


def test_default_changes_nothing():
    img = page()
    assert adj.apply(img, None) is img
    assert adj.apply(img, {"brightness": 0, "contrast": 0, "clean": False}) is img
    assert adj.is_default({}) and not adj.is_default({"contrast": 10})


def test_normalise_clamps_and_fills_in():
    assert adj.normalise({"brightness": 500, "contrast": "x"}) == {"brightness": 100, "contrast": 0, "clean": False}


def test_brightness_and_contrast_move_the_right_way():
    img = page()
    assert adj.apply(img, {"brightness": 50}).mean() > img.mean()
    assert adj.apply(img, {"brightness": -50}).mean() < img.mean()
    assert adj.apply(img, {"contrast": 60}).std() > img.std()


def test_clean_background_evens_out_the_paper_and_keeps_the_ink():
    out = adj.apply(page(), {"clean": True})
    paper_left, paper_right = out[10:30, 10:30].mean(), out[10:30, 170:190].mean()
    assert abs(paper_left - paper_right) < 15 and paper_right > 200      # the shadow is gone
    assert out[49:52, 90:110].mean() < 100                               # the ink is still dark
