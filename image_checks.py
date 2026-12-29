"""Photo checks (blur, duplicate) and small image helpers. Page edges / cut-off live in page_detect.py."""
from pathlib import Path

import cv2
import numpy as np


def imread(path):
    """cv2.imread that also works on Windows paths with non-English characters (cv2.imread silently returns None
    for those). Returns a BGR image, or None if the file is missing or not an image."""
    try:
        data = np.fromfile(str(path), np.uint8)
    except OSError:
        return None
    return cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None


def imwrite(path, img, params=()):
    """cv2.imwrite that also works on Windows paths with non-English characters. Raises OSError on failure
    (cv2.imwrite only returns False, which is easy to miss)."""
    ok, buf = cv2.imencode(Path(path).suffix or ".jpg", img, list(params))
    if not ok:
        raise OSError(f"could not encode {path}")
    buf.tofile(str(path))

DUPLICATE_DEFAULT = 0.75


def sharpness(gray, grid=6):
    """Sharpest-tile measure: 90th percentile of per-tile Laplacian variance."""
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    h, w = lap.shape
    vals = [lap[i * h // grid:(i + 1) * h // grid, j * w // grid:(j + 1) * w // grid].var()
            for i in range(grid) for j in range(grid)]
    return float(np.percentile(vals, 90))


def make_thumb(gray):
    """Create a 96x96 blurred, brightness-normalized thumbnail resilient to tiny camera jitter."""
    small = cv2.resize(gray, (96, 96), interpolation=cv2.INTER_AREA)
    blurred = cv2.GaussianBlur(small, (5, 5), 0).astype(np.float32)
    std = float(blurred.std())
    if std < 2.0:                       # flat or blank page: nothing to compare, so never a 'duplicate'
        return None
    return (blurred - float(blurred.mean())) / std


def thumb_diff(a, b):
    return float(np.mean(np.abs(a - b))) * 10.0


def shifted_diff(a, b, r=3):
    """thumb_diff allowing for the page sitting up to r thumbnail pixels (about 3%) differently: the live
    picture's page outline jitters a little from frame to frame."""
    n, best = a.shape[0], float("inf")
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            A = a[max(0, dy):n + min(0, dy), max(0, dx):n + min(0, dx)]
            B = b[max(0, -dy):n + min(0, -dy), max(0, -dx):n + min(0, -dx)]
            best = min(best, float(np.mean(np.abs(A - B))) * 10.0)
    return best


def similarity(diff):
    """A thumbnail difference as a rough '% alike' for people: 100 = identical, 0 = nothing alike.
    The default duplicate threshold (0.75) is about 92%."""
    return max(0, min(100, int(round(100 - 10 * float(diff)))))


def is_duplicate(thumb, prev_thumb, cfg):
    if not cfg.get("check_duplicate", True) or thumb is None or prev_thumb is None or thumb.shape != prev_thumb.shape:
        return False, 0.0
    d = thumb_diff(thumb, prev_thumb)
    return d < cfg.get("duplicate_threshold", DUPLICATE_DEFAULT), d


def work_gray(img, side=1600):
    """Greyscale copy no bigger than `side` pixels, used for the checks."""
    s = side / max(img.shape[:2])
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img


def short_of_memory(e):
    """Whether something went wrong only because the computer had no memory left: it can work a moment later."""
    return isinstance(e, MemoryError) or isinstance(e, cv2.error) and (getattr(e, "code", 0) == -4 or "nsufficient memory" in str(e))


def in_words(e):
    """What went wrong, for the activity list."""
    return "the computer had no memory left" if short_of_memory(e) else str(e) or type(e).__name__


def load_upright(path):
    """Read a photo with its EXIF orientation applied (phones often store it sideways + a rotate flag)."""
    try:
        from PIL import Image, ImageOps
        with Image.open(path) as im:
            rgb = np.array(ImageOps.exif_transpose(im).convert("RGB"))
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except Exception as e:
        if short_of_memory(e):                             # there is nothing wrong with the photo
            raise
        return imread(path)


def small_gray(img, crop):
    h, w = img.shape[:2]
    l, t, r, b = crop
    img = img[int(h * t):int(h * (1 - b)), int(w * l):int(w * (1 - r))]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (72, 128), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(small, (5, 5), 0)
