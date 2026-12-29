"""Finds the one sheet of paper that the writing is on, in a photo of an open file.

page_detect outlines everything that lies open: the papers turned over at the top as well as the sheet below them, and a small
sheet together with the bigger one it lies on. Here a small outlining model (SlimSAM, an optional download, run on this computer)
gives the outline of every sheet, and the text already read says which of them is the page:

  - the smallest sheet with real paper edges that holds nearly all the words that were read;
  - but the whole file when no one sheet does, or when another sheet may be the page meant: one lying below it, or one with strong
    writing of its own. The fast reader cannot read handwriting, so "nothing was read there" does not mean that nothing is there.

On doubt it says nothing (None) and the crop stays as it was. The rules and limits below were set on 98 photos of 11 pieces, looked at one
by one, and then tried on 30 others: no wrong sheet was chosen, and about 6 of the 30 kept the whole file without need."""
import threading
from pathlib import Path

import cv2
import numpy as np

from pageturner import geometry
from pageturner import language_models
from pageturner.image_checks import load_upright
from pageturner.page_detect import order_quad

SIDE = 1024                               # the model's picture size (pixels)
MEAN, STD = np.float32([.485, .456, .406]), np.float32([.229, .224, .225])
HOLDS = .9                                # share of the words read that the sheet must hold
BESIDE = .06                              # how far beyond the sheet found something read still belongs to it (share of its size)
GAIN = .75                                # the sheet must be at most this share of the present crop
FEW = 150                                 # fewer letters read than this say little: go by the dark ink instead
_busy = threading.Lock()                  # one photo at a time: it takes some 500 MB while it works


def installed(cfg):
    return language_models.path(cfg, "sheets") is not None


class Outliner:
    """The model, loaded. Give up the object to free its memory."""

    def __init__(self, cfg, threads=4):
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.enable_cpu_mem_arena = threads, False       # with the arena it takes far more memory
        here = Path(language_models.path(cfg, "sheets"))
        self.see, self.draw = (ort.InferenceSession(str(here / f), o, providers=["CPUExecutionProvider"])
                               for f in ("vision_encoder.onnx", "prompt_encoder_mask_decoder.onnx"))

    def outlines(self, small):
        """The outlines in a picture whose longer side is SIDE: [{"q": four corners, "area": share of the picture, "sure", "firm",
        "straight" (0-1)}], best first."""
        h, w = small.shape[:2]
        x = np.zeros((SIDE, SIDE, 3), np.float32)
        x[:h, :w] = (small[..., ::-1] / np.float32(255) - MEAN) / STD
        a, b = self.see.run(None, {"pixel_values": x.transpose(2, 0, 1)[None]})
        points = np.float32([[w * px, h * py] for py in (.2, .32, .44, .54, .64, .74) for px in (.2, .4, .6, .75)])
        sure, masks = self.draw.run(None, {"input_points": points[None, :, None], "input_labels": np.ones((1, len(points), 1), np.int64),
                                           "image_embeddings": a, "image_positional_embeddings": b})[:2]
        out = []
        for s, m in zip(sure[0].reshape(-1), masks[0].reshape(-1, *masks.shape[-2:])):
            m = m[:round(h / 4), :round(w / 4)]
            area = float((m > 0).mean())
            if s >= .7 and .06 < area < .85:
                q, straight = _corners(m)
                out.append({"q": q, "area": area, "sure": float(s), "straight": straight,
                            "firm": float((m > 1).sum() / max((m > -1).sum(), 1))})
        out.sort(key=lambda d: -d["sure"] * d["firm"] * d["straight"])
        best = []
        for d in out:
            if all(_same(d["q"], e["q"]) <= .85 for e in best):
                best.append(d)
        return best


def _corners(m):
    """(the four corners of a shape drawn at a quarter of the picture's size, how well they fit it)."""
    m = cv2.resize(m, None, fx=2, fy=2, interpolation=cv2.INTER_LINEAR)
    c = max(cv2.findContours((m > 0).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=cv2.contourArea)
    hull = cv2.convexHull(c)
    for e in (.01, .02, .03, .05, .08):
        q = cv2.approxPolyDP(hull, e * cv2.arcLength(hull, True), True)
        if len(q) == 4:
            break
    else:
        q = cv2.boxPoints(cv2.minAreaRect(hull))
    q = np.float32(q).reshape(4, 2)
    fill, box = np.zeros(m.shape, np.uint8), np.zeros(m.shape, np.uint8)
    cv2.drawContours(fill, [c], -1, 1, -1)
    cv2.fillConvexPoly(box, np.int32(q), 1)
    return order_quad(q * 2 + 1), float((fill & box).sum() / max((fill | box).sum(), 1))


def _common(a, b):
    return cv2.intersectConvexConvex(np.float32(a), np.float32(b))[0]


def _same(a, b):
    c = _common(a, b)
    return c / max(cv2.contourArea(np.float32(a)) + cv2.contourArea(np.float32(b)) - c, 1)


def edges(lab, q):
    """How clear each side is as the edge of a sheet: the change in colour that stays along the whole side (0 = none, as round a block
    of text; about 10 = a sheet on another like it). Sides on the photo's own border are left out."""
    h, w = lab.shape[:2]
    out = []
    for a, b in zip(q, np.roll(q, -1, 0)):
        if any(abs(a[i] - at) < 8 and abs(b[i] - at) < 8 for i, at in ((0, 0), (0, w - 1), (1, 0), (1, h - 1))):
            continue
        long = float(np.hypot(*(b - a)))
        d = (b - a) / max(long, 1)
        n = np.float32([-d[1], d[0]])
        s = np.linspace(.08, .92, max(20, int(long / 4))) * long
        at = np.float32(a + s[:, None, None] * d + np.arange(-14, 15)[None, :, None] * n)
        v = cv2.remap(lab, at[..., 0], at[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        change = np.abs(v[:, 2:] - v[:, :-2]).sum(2)
        k = max(5, len(s) // 8)
        out.append(float(np.median([np.median(change[i:i + k], 0).max() for i in range(0, len(s) - k + 1, k)])))
    return np.sort(np.float32(out))


def dark_ink(img):
    """Where strong writing is, on a small map (writing showing through from the other side, ruled lines and shadows left out)."""
    s = 2000 / max(img.shape[:2])
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    g = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    k = max(3, round(max(g.shape) / 80)) | 1
    paper = cv2.blur(cv2.morphologyEx(g, cv2.MORPH_CLOSE, np.ones((k, k), np.uint8)), (k, k))
    _, label, box, _ = cv2.connectedComponentsWithStats(((g < .7 * paper) & (paper > 95)).astype(np.uint8), connectivity=8)
    long, short = np.maximum(box[:, 2], box[:, 3]), np.minimum(box[:, 2], box[:, 3])
    ok = (box[:, 4] >= 6) & (long >= 5) & (long <= 70) & (short <= 45)
    ok[0] = False
    m = cv2.resize(ok[label].astype(np.float32), None, fx=.25, fy=.25, interpolation=cv2.INTER_AREA)
    m[cv2.boxFilter(m, -1, (25, 25)) < .02] = 0                               # specks: wood grain, crumbs of foam
    return m


def _holds(q, x, y):
    return cv2.pointPolygonTest(q.reshape(-1, 1, 2), (float(x), float(y)), False) >= 0


def choose(small, found, words, ink):
    """Which of the outlines is the page: its number, or None to leave the crop as it is.
    words: [(x, y, letters)] in the small picture's pixels; ink: dark_ink of the photo."""
    h, w = small.shape[:2]
    lab = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2LAB), (3, 3), 0).astype(np.float32)
    sheets = [d["q"] for d in found if d["area"] < .62]

    def patch(q, size):
        m = np.zeros(ink.shape, np.uint8)
        cv2.fillConvexPoly(m, np.int32((q.mean(0) + (q - q.mean(0)) * size) * ink.shape[1] / w), 1)
        return m
    dark = ink * np.max([patch(q, .95) for q in sheets] or [np.zeros(ink.shape, np.uint8)], 0)
    words = [p for p in words if any(_holds(q, *p[:2]) for q in sheets)]       # slips and labels beside the file don't count
    letters, total = sum(p[2] for p in words), float(dark.sum())
    if letters < FEW and total < 100:
        return None
    fits, others = [], []
    for i, d in enumerate(found):
        q, e = d["q"], edges(lab, d["q"])
        if len(e) < 3:
            continue
        if d["straight"] >= .85 and d["sure"] >= .8 and d["firm"] >= .6 and d["area"] <= .4 and e.mean() >= 18:
            others.append((i, q, float((ink * patch(q, .93)).sum()), d["area"]))
        # a whole sheet comes out firm; a block of text or half a printed form does not, so there the edges must be clearer
        firm = d["firm"] >= .84 and d["straight"] >= .8 and e.mean() >= 20
        if d["area"] > .5 or d["sure"] < .84 or e[0] < 2 or e[1] < 9 or not (
                firm or d["firm"] >= .6 and d["straight"] >= .87 and e.mean() >= 28):
            continue
        held = sum(p[2] for p in words if _holds(q, *p[:2])) / max(letters, 1)
        if held >= HOLDS if letters >= FEW else (dark * patch(q, .99)).sum() >= .85 * total and (held >= HOLDS or letters < 30):
            fits.append((d["area"], i))
    if not fits:
        return None
    best = min(fits)[1]
    q, mine = found[best]["q"], next((o[2] for o in others if o[0] == best), 0)
    for i, p, theirs, area in others:
        if i == best or _common(q, p) > .15 * min(cv2.contourArea(q), cv2.contourArea(p)):
            continue
        if p[:, 1].mean() - q[:, 1].mean() > .12 * h and area > .4 * found[best]["area"] or theirs > max(60, .5 * mine):
            return None                                                       # that one may be the page
    return best


def _reach(q, words):
    """The corners moved out to take in what was read on the sheet's very edge, or just beyond it (up to BESIDE of its size)."""
    unit = np.float32([[0, 0], [1, 0], [1, 1], [0, 1]])
    m, low, high = cv2.getPerspectiveTransform(q, unit), np.zeros(2), np.ones(2)
    for x, y, _, *ends in words:
        middle, *ends = cv2.perspectiveTransform(np.float32([[(x, y), *(ends[0] if ends else ())]]), m)[0]
        if (middle > -BESIDE).all() and (middle < 1 + BESIDE).all():
            for p in (middle, *ends):
                low, high = np.minimum(low, np.maximum(p, -BESIDE)), np.maximum(high, np.minimum(p, 1 + BESIDE))
    return cv2.perspectiveTransform((low + unit * (high - low)).astype(np.float32)[None], np.linalg.inv(m))[0]


def find(cfg, img, words, now=None, outliner=None):
    """The corners of the sheet the writing is on (pixels of the photo), or None: not sure, no real gain, or not installed.
    words: [(x, y, letters, corners)] in the photo's pixels, from words_on. now: the corners cropped to at present. Takes about 8 seconds,
    most of it the model."""
    if not installed(cfg):
        return None
    s = SIDE / max(img.shape[:2])
    small = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    with _busy:
        found = (outliner or Outliner(cfg)).outlines(small)
    i = choose(small, found, [(x * s, y * s, k) for x, y, k, *_ in words], dark_ink(img))
    if i is None:
        return None
    q = _reach(found[i]["q"] / s, words)
    # hardly smaller: an outline of the whole file, which would only cut into its edges
    return None if now is not None and cv2.contourArea(q) > GAIN * cv2.contourArea(np.float32(now)) else q


def look(cfg, original, geom, lines):
    """find() for a page just read: its original photo, where it was cropped (see geometry.py) and the lines read."""
    img = load_upright(original)
    return None if img is None else find(cfg, img, words_on(lines, geom), geom["src"])


def words_on(lines, geom):
    """The surely read words of a page (as saved by the reader) at their place on the original photo, for find()."""
    out = []
    for l in lines:
        n = sum(c.isalpha() for c in l["text"])
        if l["conf"] >= .75 and n >= 3:
            x0, y0, x1, y1 = l["box"]
            out.append((*geometry.to_original((x0 + x1) / 2, (y0 + y1) / 2, geom), n * l["conf"],
                        [geometry.to_original(x, y, geom) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]))
    return out
