"""Brightness / contrast / clean-background adjustments for a saved page.

They never change the photo file: they are kept in the page's _meta sidecar ("adjust") and applied when the page is
shown, read (OCR) and exported, the same way as rotation. So they can always be changed back.
"""
import cv2
import numpy as np

DEFAULT = {"brightness": 0, "contrast": 0, "clean": False}


def normalise(a):
    """A complete, clamped adjust dict (missing or bad values become the defaults)."""
    a = a if isinstance(a, dict) else {}
    out = dict(DEFAULT)
    for k in ("brightness", "contrast"):
        try:
            out[k] = max(-100, min(100, int(a.get(k, 0))))
        except (TypeError, ValueError):
            pass
    out["clean"] = bool(a.get("clean", False))
    return out


def is_default(a):
    return normalise(a) == DEFAULT


def clean_background(gray):
    """Even out the paper: divide by a blurred copy of the page with the writing removed, so yellowing, stains and
    shadows go white and the ink stays dark."""
    k = max(3, (max(gray.shape) // 150) | 1)
    bg = cv2.dilate(gray, np.ones((k, k), np.uint8))            # remove the (thin, dark) writing
    bg = cv2.GaussianBlur(bg, (0, 0), max(gray.shape) / 60)
    return np.clip(gray.astype(np.float32) / np.maximum(bg, 1) * 240, 0, 255).astype(np.uint8)


def apply(img, a):
    """Apply adjustments to a BGR (or grey) uint8 image. Returns a new image (or the same one when nothing to do)."""
    a = normalise(a)
    if a == DEFAULT or img is None:
        return img
    out = img
    if a["clean"]:
        g = out if out.ndim == 2 else cv2.cvtColor(out, cv2.COLOR_BGR2GRAY)
        g = clean_background(g)
        out = g if img.ndim == 2 else cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
    lut = np.arange(256, dtype=np.float32) / 255.0
    if a["brightness"]:
        lut = lut ** (2.0 ** (-a["brightness"] / 60.0))          # gamma: lifts or darkens the midtones, keeps white white
    if a["contrast"]:
        f = 1.0 + a["contrast"] / 100.0 * (1.5 if a["contrast"] > 0 else 0.9)
        lut = (lut - 0.5) * f + 0.5
    if a["brightness"] or a["contrast"]:
        out = cv2.LUT(out, np.clip(lut * 255.0 + 0.5, 0, 255).astype(np.uint8))
    return out


def apply_rgb(arr, a):
    """The same for an RGB numpy array (PIL)."""
    if is_default(a):
        return arr
    return cv2.cvtColor(apply(cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), a), cv2.COLOR_BGR2RGB)
