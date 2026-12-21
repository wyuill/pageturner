"""Find the page in a photo, flatten it, split spreads, and describe problems in plain words.

The page is found as the biggest bright, unsaturated (paper-coloured) region that looks like a
rectangle and is not just background touching the edges of the frame (a white floor or wall).
"""
from dataclasses import dataclass, field

import cv2
import numpy as np

SIDES = ("top", "right", "bottom", "left")            # clockwise: rotating the view shifts the index
MOVE = {"left": "right", "right": "left", "top": "down", "bottom": "up"}   # page cut on X -> move page Y


@dataclass
class PageFind:
    quad: np.ndarray | None = None      # 4x2 float32, full-image pixels, ordered tl, tr, br, bl
    cut: list = field(default_factory=list)   # frame sides the page runs off ("left", ...)
    covered: bool = False               # something (a hand?) bites into the page outline
    confident: bool = False             # the outline looks like a clean page
    solidity: float = 0.0
    area_frac: float = 0.0
    size: tuple = (0, 0)                # (w, h) of the image searched

    @property
    def found(self):
        return self.quad is not None


# ---------------------------------------------------------------- geometry helpers
def order_quad(pts):
    pts = np.asarray(pts, np.float32).reshape(-1, 2)
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.array([pts[s.argmin()], pts[d.argmin()], pts[s.argmax()], pts[d.argmax()]], np.float32)


def expand_quad(quad, frac):
    """Push each corner away from the centre by `frac` of the page size, so edges are never clipped."""
    c = quad.mean(0)
    return (c + (quad - c) * (1.0 + 2.0 * frac)).astype(np.float32)


def rotate_side(side, rot):
    """Where a photo side ends up after the view is rotated clockwise by `rot` degrees."""
    return SIDES[(SIDES.index(side) + int(rot) // 90) % 4]


def advice(cut, rot=0):
    """'cut off on the left - move the page right' style text, in the user's view orientation."""
    sides = [rotate_side(s, rot) for s in cut]
    where = " and ".join(sides)
    moves = [MOVE[s] for s in sides]
    if len(sides) >= 2 and set(sides) in ({"left", "right"}, {"top", "bottom"}):
        return f"Cut off on the {where} - move the camera higher or use a smaller page area"
    return f"Cut off on the {where} - move the page {' and '.join(moves)}"


# ---------------------------------------------------------------- detection
def paper_mask(small):
    """Binary mask of paper-like pixels (bright and low colour saturation)."""
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    score = hsv[..., 2].astype(np.float32) - 1.5 * hsv[..., 1].astype(np.float32)
    score = cv2.GaussianBlur(score, (7, 7), 0)
    sc8 = cv2.normalize(score, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    _, m = cv2.threshold(sc8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    k = max(3, int(round(15 * max(small.shape[:2]) / 1000)))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    k2 = max(3, int(round(9 * max(small.shape[:2]) / 1000)))
    return cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k2, k2)))


def _quad_of(hull):
    peri = cv2.arcLength(hull, True)
    for eps in (0.01, 0.02, 0.03, 0.05, 0.08):
        ap = cv2.approxPolyDP(hull, eps * peri, True)
        if len(ap) == 4 and cv2.isContourConvex(ap):
            return ap.reshape(4, 2).astype(np.float32)
    return cv2.boxPoints(cv2.minAreaRect(hull)).astype(np.float32)


def _border_contact(blob, margin, box):
    """For each frame side (top, right, bottom, left): the share of the blob's own extent along that side
    that lies on the frame edge. Background such as a floor runs along whole sides (close to 1 on 2+ sides)."""
    x, y, bw, bh = box
    return (float(np.count_nonzero(blob[:margin, :].max(0))) / max(bw, 1),
            float(np.count_nonzero(blob[:, -margin:].max(1))) / max(bh, 1),
            float(np.count_nonzero(blob[-margin:, :].max(0))) / max(bw, 1),
            float(np.count_nonzero(blob[:, :margin].max(1))) / max(bh, 1))


def find_page(img, max_side=1000, edge_margin=0.01):
    """Locate the page (or open book) in a BGR image. Never raises; returns PageFind(found=False) if unsure."""
    H, W = img.shape[:2]
    res = PageFind(size=(W, H))
    if H < 16 or W < 16:
        return res
    sc = min(1.0, max_side / max(H, W))
    small = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA) if sc < 1 else img
    m = paper_mask(small)
    h, w = m.shape
    frame = float(h * w)
    margin = max(2, int(edge_margin * max(h, w)))
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in sorted(cs, key=cv2.contourArea, reverse=True)[:6]:
        a = cv2.contourArea(c)
        if a < 0.04 * frame:
            break
        hull = cv2.convexHull(c)
        quad = _quad_of(hull)
        hull_a = max(cv2.contourArea(hull), 1.0)
        rect = min(1.0, a / max(cv2.contourArea(quad), 1.0))
        blob = np.zeros_like(m)
        cv2.drawContours(blob, [c], -1, 255, -1)
        box = cv2.boundingRect(c)
        contact = _border_contact(blob, margin, box)
        heavy = sum(1 for t in contact if t > 0.6)        # background (floor, wall) runs along whole sides
        mx, my = box[:2]
        mm = cv2.moments(c)
        cx, cy = (mm["m10"] / mm["m00"], mm["m01"] / mm["m00"]) if mm["m00"] else (mx, my)
        dc = np.hypot((cx - w / 2) / w, (cy - h / 2) / h) / 0.71
        score = a * rect * (1.0 - 0.5 * dc) * (0.15 if heavy >= 2 else 1.0) * (0.6 if a > 0.92 * frame else 1.0)
        if best is None or score > best[0]:
            best = (score, c, quad, a / hull_a, a / frame, contact, rect)
    if best is None:
        return res
    _, c, quad, solidity, area_frac, contact, rect = best
    x, y, bw, bh = cv2.boundingRect(c)
    cut = [s for s, hit in (("top", y <= margin), ("right", x + bw >= w - margin),
                            ("bottom", y + bh >= h - margin), ("left", x <= margin)) if hit]
    res.quad = order_quad(quad / sc)
    res.cut = cut
    res.solidity = float(solidity)
    res.area_frac = float(area_frac)
    res.covered = solidity < 0.94
    res.confident = 0.06 < area_frac < 0.95 and rect > 0.85 and not res.covered
    return res


# ---------------------------------------------------------------- flatten and split
def warp(img, quad):
    """Perspective-correct the quad into an upright rectangle (size taken from its edge lengths)."""
    tl, tr, br, bl = order_quad(quad)
    w = int(round(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))))
    h = int(round(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))))
    w, h = max(w, 8), max(h, 8)
    M = cv2.getPerspectiveTransform(np.float32([tl, tr, br, bl]), np.float32([[0, 0], [w, 0], [w, h], [0, h]]))
    return cv2.warpPerspective(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def find_gutter(img, axis="lr", band=0.10):
    """Position (0-1) of the fold between two pages: a full-length shadow near the middle. Falls back to 0.5."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    if axis == "tb":
        g = g.T
    s = 600 / max(g.shape)
    if s < 1:
        g = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    n = g.shape[1]
    prof = np.percentile(g, 80, axis=0).astype(np.float32)       # paper level per column, ignores text ink
    k = max(3, (n // 80) | 1)
    prof = cv2.GaussianBlur(prof.reshape(1, -1), (k, 1), 0).ravel()
    lo, hi = int(n * (0.5 - band)), int(n * (0.5 + band))
    seg = prof[lo:hi]
    if seg.size < 3:
        return 0.5
    i = int(np.argmin(seg))
    if seg[i] < np.median(seg) - 10:                             # a clear valley, not just noise
        return (lo + i) / n
    return 0.5


def split_spread(img, axis="lr", overlap=0.03, at=None):
    """Split an open book into (first, second) page images with a little overlap at the fold."""
    h, w = img.shape[:2]
    at = find_gutter(img, axis) if at is None else at
    ov = max(0.0, min(0.25, float(overlap)))
    if axis == "tb":
        mid, pad = int(h * at), int(h * ov)
        return img[:min(h, mid + pad), :], img[max(0, mid - pad):, :], at
    mid, pad = int(w * at), int(w * ov)
    return img[:, :min(w, mid + pad)], img[:, max(0, mid - pad):], at


def flatten(img, find=None, margin=0.015):
    """Return (flattened image, PageFind). If no page is found the image comes back unchanged."""
    find = find or find_page(img)
    if not find.found:
        return img, find
    H, W = img.shape[:2]
    q = expand_quad(find.quad, margin)
    q[:, 0] = np.clip(q[:, 0], 0, W - 1)
    q[:, 1] = np.clip(q[:, 1], 0, H - 1)
    return warp(img, q), find


# ---------------------------------------------------------------- phone viewfinder
def find_viewfinder(screen):
    """Rectangle (l, t, r, b as fractions to trim) of the live camera picture inside a phone screenshot,
    found as the longest run of rows that are not flat app chrome. None if it does not look like 4:3."""
    g = cv2.cvtColor(screen, cv2.COLOR_BGR2GRAY) if screen.ndim == 3 else screen
    H, W = g.shape
    busy = (g.std(axis=1) > 10) | (g.mean(axis=1) > 40)
    gap = max(2, H // 50)                                   # bridge a few flat rows inside the picture
    k = np.ones(gap, np.uint8)
    busy = cv2.erode(cv2.dilate(busy.astype(np.uint8).reshape(-1, 1), k.reshape(-1, 1)), k.reshape(-1, 1)).ravel() > 0
    best, start = (0, 0, 0), None
    for i, b in enumerate(np.append(busy, False)):
        if b and start is None:
            start = i
        elif not b and start is not None:
            if i - start > best[0]:
                best = (i - start, start, i)
            start = None
    run, y0, y1 = best
    if run < 0.3 * H:
        return None
    ratio = run / W
    if not (1.2 <= ratio <= 1.45 or 0.68 <= ratio <= 0.82):  # portrait 3:4 or landscape 4:3 preview
        return None
    return [0.0, round(y0 / H, 4), 0.0, round(1 - y1 / H, 4)]
