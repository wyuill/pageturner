"""Page numbers, where a page's files live, and its small JSON sidecar (crop outline, original photo, rotation)."""
import json, os, re, time
from pathlib import Path

ROTATIONS = ("none", "cw", "180", "ccw")          # clockwise order, used by "Rotate 90°"


# ---------------------------------------------------------------- page numbers
class Half(float):
    """The number of a page whose photo was split into two after it had been numbered: 3_1 or 3_2. No other page changes its number
    for it. It is kept as 3.1 or 3.2, so that it sorts between 3 and 4, and is written "3_1" everywhere, also in file names."""

    def __str__(self):
        return f"{int(self)}_{round(self * 10) % 10}"

    __repr__ = __str__

    def __format__(self, spec):
        return f"{int(self):{spec}}_{round(self * 10) % 10}" if spec else str(self)


def half(n, i):
    """The number of the first (i=1) or second (i=2) page in the photo of page n."""
    return Half(f"{int(n)}.{i}")


def page_no(value):
    """A page number as it was saved or shown (3, "3", "0003", 3.1, "3_1"), or None if it is not one."""
    m = re.fullmatch(r"(\d+)(?:[_.]([12]))?", str(value))
    return None if not m else half(m[1], m[2]) if m[2] else int(m[1])


def file_no(prefix, name):
    """The number of the page whose picture this file is, or None."""
    m = re.fullmatch(rf"{re.escape(prefix)}_(\d+(?:_[12])?)\.jpe?g", name, re.I)
    return page_no(m[1]) if m else None


def numbers(base, prefix):
    """The page numbers in use."""
    folder = Path(base) / prefix
    return {n for f in (os.listdir(folder) if folder.exists() else []) if (n := file_no(prefix, f)) is not None}


def _follows(a, b):
    """Whether page b comes straight after page a."""
    if int(a) == int(b):
        return a == half(a, 1) and b == half(b, 2)
    return int(b) == int(a) + 1 and a != half(a, 1) and b != half(b, 2)


def ranges(ns, dash="-"):
    """[1, 2, 3_1, 3_2, 7] -> "1-3_2, 7"."""
    out = []
    for n in sorted(set(ns)):
        if out and _follows(out[-1][1], n):
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}{dash}{b}" for a, b in out)


# ---------------------------------------------------------------- files and records
def page_path(base, prefix, n):
    return Path(base) / prefix / f"{prefix}_{n:04d}.jpg"


def meta_path(base, prefix, n):
    return Path(base) / prefix / "_meta" / f"{prefix}_{n:04d}.json"


def read_meta(base, prefix, n):
    """A page's record: {} if it has none. Raises OSError if there is one but it cannot be read just now (a sync program can
    hold a file for a moment), so that nobody mistakes it for an empty one and writes over it."""
    p = meta_path(base, prefix, n)
    for wait in (0.05, 0.1, 0.2, 0):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                if d.get("pages"):
                    d["pages"] = [page_no(k) for k in d["pages"]]
                return d
            raise ValueError("not a page record")
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            error = e
            if wait:
                time.sleep(wait)
    if isinstance(error, ValueError):                    # damaged: kept under another name, and a new one is started
        kept = p.with_name(f"{p.name}.unreadable-{time.strftime('%Y%m%d_%H%M%S')}")
        os.replace(p, kept)
        return {}
    raise OSError(f"the record of page {n} cannot be read just now ({error})")


def load_meta(base, prefix, n):
    """A page's record to look at, or {} if it has none or it cannot be read. To change it, use update_meta."""
    try:
        return read_meta(base, prefix, n)
    except OSError:
        return {}


def replace_file(tmp, path, tries=6):
    """os.replace, trying again for about a second: a sync program or virus checker can hold a file for a moment."""
    for i in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.05 * 2 ** i)


def save_meta(base, prefix, n, meta):
    p = meta_path(base, prefix, n)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    replace_file(tmp, p)


def update_meta(base, prefix, n, **kw):
    """Change some of a page's record and keep the rest. Raises OSError, changing nothing, if it cannot be read."""
    m = read_meta(base, prefix, n)
    m.update(kw)
    save_meta(base, prefix, n, m)
    return m


def next_rotation(rot, back=False):
    return ROTATIONS[(ROTATIONS.index(rot if rot in ROTATIONS else "none") + (-1 if back else 1)) % 4]
