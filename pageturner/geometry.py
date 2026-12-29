"""Where a point of the original photo ends up on the saved page, and back.

A page is made from its original photo by flattening four corner points, optionally taking one half of a spread,
and (only on screen and in the PDF) turning it. The page's _meta file keeps this as "geom":

    {"size": [W, H] of the photo, "src": the four corners, "flat": [w, h] flattened, "box": [x0, y0, x1, y1]}

where box is the part of the flattened picture that this page is, as fractions.
"""
import cv2
import numpy as np

from pageturner import page_detect as pd


def make_geom(size, src, flat, box=None):
    """size/flat: (w, h). box: pixel box of this page within the flattened picture (None = all of it)."""
    fw, fh = flat
    x0, y0, x1, y1 = box or (0, 0, fw, fh)
    return {"size": [int(size[0]), int(size[1])], "src": [[round(float(x), 2), round(float(y), 2)] for x, y in src],
            "flat": [int(fw), int(fh)], "box": [x0 / fw, y0 / fh, x1 / fw, y1 / fh]}


def from_meta(meta, size, margin=0.015, overlap=0.03):
    """The geom of a page; worked out from the older fields for pages saved by version 0.1."""
    if meta.get("geom"):
        return meta["geom"]
    W, H = size
    if meta.get("cropped") and meta.get("quad"):
        q = np.array(meta["quad"], np.float32)
        src = pd.clip_quad(pd.expand_quad(q, 0.0 if meta.get("manual_quad") else margin), size)
        flat = pd.warp_size(src)
    else:
        src, flat = pd.box_quad(0, 0, W, H), (W, H)
    box = None
    if meta.get("side"):
        boxes = pd.split_boxes(flat, meta.get("axis") or "lr", overlap, meta.get("split_at") or 0.5)
        box = boxes[0 if meta["side"] == "first" else 1]
    return make_geom(size, src, flat, box)


def _matrix(geom):
    return cv2.getPerspectiveTransform(pd.order_quad(geom["src"]), pd.box_quad(0, 0, 1, 1))


def _apply(m, x, y):
    u, v, w = m @ (x, y, 1.0)
    return float(u / w), float(v / w)


def turn(x, y, rotation):
    """A point (fractions) of the unturned page in the turned view."""
    return {"cw": (1 - y, x), "ccw": (y, 1 - x), "180": (1 - x, 1 - y)}.get(rotation, (x, y))


def unturn(x, y, rotation):
    return turn(x, y, {"cw": "ccw", "ccw": "cw"}.get(rotation, rotation))


def to_page(x, y, geom, rotation="none"):
    """Original-photo pixels -> fractions of the page as shown (may fall outside 0-1 if it was cropped away)."""
    u, v = _apply(_matrix(geom), x, y)
    x0, y0, x1, y1 = geom["box"]
    return turn((u - x0) / (x1 - x0), (v - y0) / (y1 - y0), rotation)


def to_original(fx, fy, geom, rotation="none"):
    """Fractions of the page as shown -> original-photo pixels."""
    u, v = unturn(fx, fy, rotation)
    x0, y0, x1, y1 = geom["box"]
    return _apply(np.linalg.inv(_matrix(geom)), x0 + u * (x1 - x0), y0 + v * (y1 - y0))
