"""Find the page in a photo, flatten it, split spreads, and describe problems in plain words.

The page (or open file) is separated from the table by colour segmentation (GrabCut): the frame border is mostly
table, the middle is mostly document. This copes with coloured covers, a light wooden table and dark foam rests,
which a brightness threshold does not. The older threshold method is kept as a fallback ("classic").

Warnings are only raised as red problems on strong evidence: a hand (skin colour reaching in from the frame edge)
or a page running along a frame edge. Weaker signs are reported as amber "have a look" notes.
"""
from dataclasses import dataclass, field

import cv2
import numpy as np

SIDES = ("top", "right", "bottom", "left")            # clockwise: rotating the view shifts the index
MOVE = {"left": "right", "right": "left", "top": "down", "bottom": "up"}   # page cut on X -> move page Y

SEGMENT_SIDE, SEGMENT_ITERS = 320, 4                  # photos
LIVE_SIDE, LIVE_ITERS = 240, 2                        # the live picture: must stay responsive
VERSION = 2                 # raise it when pages come out cropped, levelled or split differently (see Bring pages up to date)
MAX_SLOPE = 20                                        # degrees: writing that slopes more is meant to
DARK_V = 90                                           # darker than this (0-255) is never paper: foam rests, shadows
CUT_SHARE = 0.32      # the page runs along this much of a frame side (of its own length there) = really cut off
EDGE_SHARE = 0.15     # ... and this much = it only reaches the edge (a loose sheet, tag or string): amber
UNEVEN = 0.82                # outline solidity below this = very ragged outline: amber
SAME_BOTH_SIDES = 7.0        # Lab distance below which the two sides of an outline edge look alike


@dataclass
class PageFind:
    quad: np.ndarray | None = None      # 4x2 float32, full-image pixels, ordered tl, tr, br, bl
    cut: list = field(default_factory=list)    # frame sides the page clearly runs off ("left", ...)
    edge: list = field(default_factory=list)   # frame sides it only just reaches
    covered: bool = False               # a hand reaches over the page
    uneven: bool = False                # the outline is very ragged
    confident: bool = False             # the outline looks like a clean page: safe to straighten
    solidity: float = 0.0
    area_frac: float = 0.0
    size: tuple = (0, 0)                # (w, h) of the image searched
    weak: list = field(default_factory=list)   # outline sides that may not be the edge of the paper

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


def box_quad(x0, y0, x1, y1):
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], np.float32)


def bounds(quad):
    q = np.asarray(quad, np.float32)
    return (float(q[:, 0].min()), float(q[:, 1].min()), float(q[:, 0].max()), float(q[:, 1].max()))


def box_overlap(a, b):
    """Intersection over union of two (x0, y0, x1, y1) boxes."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def plausible(quad, max_angle_off=20.0, min_side_ratio=0.7):
    """True if the corners could be a flat rectangular page seen from nearly overhead: every corner close to a
    right angle and opposite sides of similar length (no extreme keystone)."""
    q = order_quad(quad)
    sides = [q[(i + 1) % 4] - q[i] for i in range(4)]
    lengths = [float(np.linalg.norm(s)) for s in sides]
    if min(lengths) < 1:
        return False
    for i in range(4):
        a, b = -sides[i - 1], sides[i]
        cos = float(np.dot(a, b)) / (lengths[i - 1] * lengths[i])
        if abs(np.degrees(np.arccos(np.clip(cos, -1, 1))) - 90) > max_angle_off:
            return False
    return all(min(lengths[i], lengths[i + 2]) / max(lengths[i], lengths[i + 2]) >= min_side_ratio for i in (0, 1))


def rotate_side(side, rot):
    """Where a photo side ends up after the view is rotated clockwise by `rot` degrees."""
    return SIDES[(SIDES.index(side) + int(rot) // 90) % 4]


def _where(cut, rot):
    sides = [rotate_side(s, rot) for s in cut]
    return sides, " and ".join(sides)


def advice(cut, rot=0):
    """'cut off on the left - move the page right' style text, in the user's view orientation."""
    sides, where = _where(cut, rot)
    moves = [MOVE[s] for s in sides]
    if len(sides) >= 2 and set(sides) in ({"left", "right"}, {"top", "bottom"}):
        return f"Cut off on the {where} - move the camera higher or use a smaller page area"
    return f"Cut off on the {where} - move the page {' and '.join(moves)}"


def edge_advice(edge, rot=0):
    return f"Reaches the edge on the {_where(edge, rot)[1]} - check nothing is missing"


# ---------------------------------------------------------------- masks
def paper_mask(small):
    """Classic method: binary mask of paper-like pixels (bright and low colour saturation)."""
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    score = hsv[..., 2].astype(np.float32) - 1.5 * hsv[..., 1].astype(np.float32)
    score = cv2.GaussianBlur(score, (7, 7), 0)
    sc8 = cv2.normalize(score, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    _, m = cv2.threshold(sc8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    k = max(3, int(round(15 * max(small.shape[:2]) / 1000)))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (k, k)))
    k2 = max(3, int(round(9 * max(small.shape[:2]) / 1000)))
    return cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (k2, k2)))


def _ellipse(k):
    k = max(3, int(k)) | 1
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))


def segment_mask(small, iters=SEGMENT_ITERS):
    """Binary mask of the document, told apart from the table by colour (GrabCut)."""
    sm = cv2.medianBlur(small, 5)
    h, w = sm.shape[:2]
    lab = cv2.cvtColor(sm, cv2.COLOR_BGR2LAB)
    m = np.full((h, w), cv2.GC_PR_BGD, np.uint8)
    m[int(h * .08):int(h * .92), int(w * .12):int(w * .88)] = cv2.GC_PR_FGD
    b = max(2, int(0.02 * max(h, w)))
    edge = np.zeros((h, w), bool)
    edge[:b] = edge[-b:] = edge[:, :b] = edge[:, -b:] = True
    table = np.median(lab[edge], axis=0)          # most of the border is table: only those pixels are surely not page
    like_table = np.linalg.norm((lab.astype(np.float32) - table) * np.float32([0.5, 1.5, 1.5]), axis=2) < 22
    m[edge & like_table] = cv2.GC_BGD
    m[cv2.cvtColor(sm, cv2.COLOR_BGR2HSV)[..., 2] < DARK_V] = cv2.GC_BGD
    if not np.any((m == cv2.GC_PR_FGD)) or not np.any((m == cv2.GC_BGD) | (m == cv2.GC_PR_BGD)):
        return np.zeros((h, w), np.uint8)
    try:
        cv2.setRNGSeed(0)                          # the same photo always gives the same outline
        cv2.grabCut(lab, m, None, np.zeros((1, 65)), np.zeros((1, 65)), iters, cv2.GC_INIT_WITH_MASK)
    except cv2.error:
        return np.zeros((h, w), np.uint8)
    out = np.where((m == cv2.GC_FGD) | (m == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
    out = cv2.morphologyEx(out, cv2.MORPH_CLOSE, _ellipse(0.012 * max(h, w)))
    return cv2.morphologyEx(out, cv2.MORPH_OPEN, _ellipse(0.03 * max(h, w)))


def hand_present(small, quad_small):
    """True if something skin-coloured comes in from the edge of the picture and lies over the page. Paper and
    wood can be skin-coloured too, so it must be redder and less yellow than the table and must reach the frame (an arm does)."""
    h, w = small.shape[:2]
    ycc = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    a, yellow = lab[..., 1], lab[..., 2]
    b = max(2, int(0.03 * max(h, w)))
    border = np.concatenate([lab[:b].reshape(-1, 3), lab[-b:].reshape(-1, 3), lab[:, :b].reshape(-1, 3),
                             lab[:, -b:].reshape(-1, 3)])
    _, table_a, table_b = np.median(border, axis=0)
    skin = ((ycc[..., 0] > 60) & (ycc[..., 1] >= 137) & (ycc[..., 1] <= 178) & (ycc[..., 2] >= 80)
            & (ycc[..., 2] <= 128) & (a > table_a + 1) & (yellow < table_b - 5)).astype(np.uint8) * 255
    skin = cv2.morphologyEx(skin, cv2.MORPH_OPEN, _ellipse(0.02 * max(h, w)))
    page = np.zeros((h, w), np.uint8)
    cv2.fillConvexPoly(page, np.int32(quad_small), 255)
    n, lbl, stats, _ = cv2.connectedComponentsWithStats(skin)
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < 0.006 * h * w or not (x <= b or y <= b or x + bw >= w - b or y + bh >= h - b):
            continue
        over = np.count_nonzero((lbl == i) & (page > 0))
        if 0.003 * h * w < over < 0.5 * np.count_nonzero(page):      # over the page, but not the page itself
            return True
    return False


# ---------------------------------------------------------------- detection
def _quad_of(hull):
    peri = cv2.arcLength(hull, True)
    for eps in (0.01, 0.02, 0.03, 0.05, 0.08):
        ap = cv2.approxPolyDP(hull, eps * peri, True)
        if len(ap) == 4 and cv2.isContourConvex(ap):
            return ap.reshape(4, 2).astype(np.float32)
    return cv2.boxPoints(cv2.minAreaRect(hull)).astype(np.float32)


def _edge_shares(blob, margin, box):
    """For each frame side (top, right, bottom, left): the share of the blob's own extent along that side
    that lies at the frame edge. Background such as a floor runs along whole sides (close to 1 on 2+ sides)."""
    x, y, bw, bh = box
    return (float(np.count_nonzero(blob[:margin, :].max(0))) / max(bw, 1),
            float(np.count_nonzero(blob[:, -margin:].max(1))) / max(bh, 1),
            float(np.count_nonzero(blob[-margin:, :].max(0))) / max(bw, 1),
            float(np.count_nonzero(blob[:, :margin].max(1))) / max(bh, 1))


def _best_region(m, margin):
    """The biggest, most central, most rectangular region of a mask: (contour, quad, shares, rectangularity)."""
    h, w = m.shape
    frame = float(h * w)
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in sorted(cs, key=cv2.contourArea, reverse=True)[:6]:
        a = cv2.contourArea(c)
        if a < 0.04 * frame:
            break
        quad = _quad_of(cv2.convexHull(c))
        rect = min(1.0, a / max(cv2.contourArea(quad), 1.0))
        blob = np.zeros_like(m)
        cv2.drawContours(blob, [c], -1, 255, -1)
        box = cv2.boundingRect(c)
        shares = _edge_shares(blob, margin, box)
        heavy = sum(1 for t in shares if t > 0.6)        # background (floor, wall) runs along whole sides
        mm = cv2.moments(c)
        cx, cy = (mm["m10"] / mm["m00"], mm["m01"] / mm["m00"]) if mm["m00"] else box[:2]
        dc = np.hypot((cx - w / 2) / w, (cy - h / 2) / h) / 0.71
        score = a * rect * (1.0 - 0.5 * dc) * (0.15 if heavy >= 2 else 1.0) * (0.6 if a > 0.92 * frame else 1.0)
        if best is None or score > best[0]:
            best = (score, c, quad, shares, rect)
    return best[1:] if best else None


def weak_sides(img, quad):
    """Sides of the outline where the picture just outside looks like the picture just inside, so it is probably a
    fold, a printed line or a shadow rather than the edge of the paper. quad: in img pixels."""
    h, w = img.shape[:2]
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    q = order_quad(quad)
    centre = q.mean(0)
    reach = max(h, w) / 600.0
    weak = []
    for i, side in enumerate(("top", "right", "bottom", "left")):
        a, b = q[i], q[(i + 1) % 4]
        d = b - a
        out = np.array([-d[1], d[0]]) / max(float(np.linalg.norm(d)), 1.0)
        if np.dot(out, (a + b) / 2 - centre) < 0:
            out = -out
        along = a + np.linspace(0.08, 0.92, 80)[:, None] * d
        inside = np.round(along - 7 * reach * out).astype(int)
        outside = np.round(along + 9 * reach * out).astype(int)
        ok = np.all((inside >= 0) & (inside < (w, h)) & (outside >= 0) & (outside < (w, h)), axis=1)
        if ok.mean() < 0.5:                      # at the frame edge: nothing outside to compare with
            continue
        diff = (lab[inside[ok, 1], inside[ok, 0]] - lab[outside[ok, 1], outside[ok, 0]]) * (0.5, 1.5, 1.5)
        if np.median(np.linalg.norm(diff, axis=1)) < SAME_BOTH_SIDES:
            weak.append(side)
    return weak


def find_page(img, max_side=1000, edge_margin=0.012, method="segment"):
    """Locate the page (or open file) in a BGR image. Never raises; returns PageFind(found=False) if unsure.
    max_side of 400 or less is treated as the live view and uses the quicker settings."""
    H, W = img.shape[:2]
    res = PageFind(size=(W, H))
    if H < 16 or W < 16:
        return res
    live = max_side <= 400
    side = max_side if method == "classic" else min(max_side, LIVE_SIDE if live else SEGMENT_SIDE)
    sc = min(1.0, side / max(H, W))
    small = cv2.resize(img, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA) if sc < 1 else img
    margin = max(2, int(edge_margin * max(small.shape[:2])))
    found = None
    if method != "classic":
        found = _best_region(segment_mask(small, LIVE_ITERS if live else SEGMENT_ITERS), margin)
    if found is None:
        found = _best_region(paper_mask(small), margin)
    if found is None:
        return res
    c, quad, shares, rect = found
    h, w = small.shape[:2]
    area = cv2.contourArea(c)
    res.quad = order_quad(quad / sc)
    res.solidity = float(area / max(cv2.contourArea(cv2.convexHull(c)), 1.0))
    res.area_frac = float(area / (h * w))
    blob = np.zeros((h, w), np.uint8)
    cv2.drawContours(blob, [c], -1, 255, -1)
    touching = _edge_shares(blob, 2, cv2.boundingRect(c))              # "cut off" means really touching the frame
    res.cut = [s for s, v in zip(SIDES, touching) if v >= CUT_SHARE]
    res.edge = [s for s, v in zip(SIDES, shares) if v >= EDGE_SHARE and s not in res.cut]
    res.covered = hand_present(small, quad)
    res.weak = [] if live else weak_sides(small, quad)
    res.uneven = res.solidity < UNEVEN
    res.confident = bool(0.06 < res.area_frac < 0.95 and rect > 0.85 and not res.covered and not res.uneven
                         and plausible(res.quad))
    return res


# ---------------------------------------------------------------- flatten and split
def warp_size(quad):
    """(w, h) of the upright rectangle a quad is flattened to (from its edge lengths)."""
    tl, tr, br, bl = order_quad(quad)
    w = int(round(max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))))
    h = int(round(max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))))
    return max(w, 8), max(h, 8)


def warp(img, quad):
    """Perspective-correct the quad into an upright rectangle."""
    q = order_quad(quad)
    w, h = warp_size(q)
    M = cv2.getPerspectiveTransform(q, box_quad(0, 0, w, h))
    return cv2.warpPerspective(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def slope(lines, src):
    """How many degrees the lines of writing will slope (clockwise) when these four photo points are flattened, or 0 if that is
    little (under half a degree) or the lines don't agree, as when two sheets lie at different angles.
    lines: (x0, y0, x1, y1) of the lines read, on the photo; it does not matter which way up the writing is."""
    if len(lines) < 3:
        return 0.0
    m = cv2.getPerspectiveTransform(order_quad(src), box_quad(0, 0, *warp_size(src)))
    ends = cv2.perspectiveTransform(np.float32(lines).reshape(1, -1, 2), m)[0].reshape(-1, 2, 2)
    dx, dy = (ends[:, 1] - ends[:, 0]).T
    angles = (np.degrees(np.arctan2(dy, dx)) + 45) % 90 - 45
    low, a, high = np.percentile(angles, (25, 50, 75))
    return round(float(a), 1) if .5 <= abs(a) <= MAX_SLOPE and high - low <= 3 else 0.0


def straighten(src, angle):
    """The four photo points to flatten instead of src, so that lines that slope by this angle come out level. Nothing is
    cut off: a little of what lies round the page comes into the corners."""
    w, h = warp_size(src)
    a = np.radians(angle)
    along, down = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
    page = box_quad(0, 0, w, h)
    x, y = page @ along, page @ down
    turned = [u * along + v * down for u, v in ((x.min(), y.min()), (x.max(), y.min()), (x.max(), y.max()), (x.min(), y.max()))]
    back = cv2.getPerspectiveTransform(page, order_quad(src))
    return cv2.perspectiveTransform(np.float32(turned)[None], back)[0]


def clip_quad(quad, size):
    q = np.array(quad, np.float32)
    q[:, 0] = np.clip(q[:, 0], 0, size[0] - 1)
    q[:, 1] = np.clip(q[:, 1], 0, size[1] - 1)
    return q


def source_quad(find, mode="auto", margin=0.015, usual=None, exact=False):
    """(the four photo points to flatten, how): "warp" (perspective corrected), "rotate" (straightened only),
    "box" (a loose upright rectangle, when the outline is not trustworthy) or "none" (whole photo).
    mode: the piece's crop setting, "auto" / "rotate" / "box" / "off". usual: the box pages of this piece have
    had so far; an outline far from it is not trusted. exact: the outline was set by hand."""
    W, H = find.size
    whole = box_quad(0, 0, W - 1, H - 1)
    if exact and find.found:
        return clip_quad(order_quad(find.quad), find.size), "warp"
    if mode == "off" or not find.found:
        return whole, "none"
    jumped = usual is not None and box_overlap(bounds(find.quad), usual) < 0.5
    if mode == "auto" and find.weak:     # not sure that is the paper's edge: keep everything beyond it
        x0, y0, x1, y1 = bounds(expand_quad(find.quad, margin + 0.02))
        x0, y0 = (0 if "left" in find.weak else x0), (0 if "top" in find.weak else y0)
        x1, y1 = (W - 1 if "right" in find.weak else x1), (H - 1 if "bottom" in find.weak else y1)
        return clip_quad(box_quad(x0, y0, x1, y1), find.size), "box"
    if mode == "rotate":
        q = order_quad(cv2.boxPoints(cv2.minAreaRect(find.quad)))
        return clip_quad(expand_quad(q, margin), find.size), "rotate"
    if mode == "box" or not find.confident or jumped:
        x0, y0, x1, y1 = bounds(expand_quad(find.quad, margin + 0.02))
        if usual is not None:               # keep the usual area too, so a bad outline cannot lose the page
            x0, y0 = min(x0, usual[0]), min(y0, usual[1])
            x1, y1 = max(x1, usual[2]), max(y1, usual[3])
        return clip_quad(box_quad(x0, y0, x1, y1), find.size), "box"
    return clip_quad(expand_quad(find.quad, margin), find.size), "warp"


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


FOLD_CLEAR, FOLD_BAND = 5.0, (.35, .65)   # a change of colour this many times the usual one, about the middle, is a fold
EACH_SIDE = 150                           # letters surely read on each side of it for there to be two pages


def find_fold(img, axis="lr"):
    """The fold or edge between two pages that lie open: (position 0-1, how clear it is). It is where the colour changes at the same
    height along nearly the whole length, sloping a little perhaps. Found by its edge, so it need not be a shadow (see find_gutter)."""
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    if axis != "tb":
        lab = lab.transpose(1, 0, 2)
    lab = cv2.resize(lab, (300, 600), interpolation=cv2.INTER_AREA).astype(np.float32)
    change = np.abs(lab[4:] - lab[:-4]).sum(2)
    clear, at = 0.0, 0.5
    for tilt in np.linspace(-30, 30, 13):
        level = cv2.warpAffine(change, np.float32([[1, 0, 0], [-tilt / 300, 1, tilt / 2]]), (300, len(change)))
        row = np.sort(level.reshape(-1, 10, 30).mean(2), 1)[:, 2]         # the third weakest tenth: writing does not go all the way
        i = 170 + int(row[170:430].argmax())
        clear, at = max((clear, at), (float(row[i] / max(np.median(row[120:480]), .5)), (i + 2) / 600))
    return at, clear


def two_pages(img, lines):
    """Whether a page just read is really two pages in one photo: {"axis": "tb" (one above the other) or "lr", "at": where the fold
    is}, or None. lines: as read (see ocr.py). There must be a clear fold about the middle and writing on both sides of it.

    Set on 98 photos of 11 pieces (and tried on no others): it found 15 of the 20 that had writing on both pages (the others are mostly
    handwriting, which the fast reader cannot read) and gave no false alarm on the 78 others."""
    axis = "tb" if img.shape[0] > img.shape[1] else "lr"
    low, high = (1, 3) if axis == "tb" else (0, 2)
    words = [(l["box"][low], l["box"][high], n * l["conf"]) for l in lines
             if l["conf"] >= .75 and (n := sum(c.isalpha() for c in l["text"])) >= 3]
    if sum(w[2] for w in words) < 2 * EACH_SIDE:
        return None
    at, clear = find_fold(img, axis)
    if clear < FOLD_CLEAR or not FOLD_BAND[0] <= at <= FOLD_BAND[1]:
        return None
    before = sum(n for a, b, n in words if (a + b) / 2 < at)
    after = sum(n for a, b, n in words if (a + b) / 2 >= at)
    across = sum(n for a, b, n in words if a < at - .06 and b > at + .06)      # writing that goes on over it: a page that was folded
    if min(before, after) < EACH_SIDE or across > .1 * (before + after):
        return None
    return {"axis": axis, "at": round(at, 3)}


def split_boxes(size, axis="lr", overlap=0.03, at=0.5):
    """The (x0, y0, x1, y1) pixel boxes of the first and second page of a spread of `size` (w, h)."""
    w, h = size
    ov = max(0.0, min(0.25, float(overlap)))
    if axis == "tb":
        mid, pad = int(h * at), int(h * ov)
        return (0, 0, w, min(h, mid + pad)), (0, max(0, mid - pad), w, h)
    mid, pad = int(w * at), int(w * ov)
    return (0, 0, min(w, mid + pad), h), (max(0, mid - pad), 0, w, h)


def split_spread(img, axis="lr", overlap=0.03, at=None):
    """Split an open book into (first, second) page images with a little overlap at the fold."""
    if at is None:
        at, clear = find_fold(img, axis)
        if clear < FOLD_CLEAR or not FOLD_BAND[0] <= at <= FOLD_BAND[1]:       # no sharp edge: look for the shadow in the fold
            at = find_gutter(img, axis)
    a, b = split_boxes((img.shape[1], img.shape[0]), axis, overlap, at)
    return img[a[1]:a[3], a[0]:a[2]], img[b[1]:b[3], b[0]:b[2]], at


def flatten(img, find=None, margin=0.015):
    """Return (flattened image, PageFind). If no page is found the image comes back unchanged."""
    find = find or find_page(img)
    if not find.found:
        return img, find
    H, W = img.shape[:2]
    return warp(img, clip_quad(expand_quad(find.quad, margin), (W, H))), find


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
