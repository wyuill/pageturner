"""Where a page's files live, and its small JSON sidecar (crop outline, original photo, rotation)."""
import json, os, time
from pathlib import Path

ROTATIONS = ("none", "cw", "180", "ccw")          # clockwise order, used by "Rotate 90°"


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


def next_rotation(rot):
    return ROTATIONS[(ROTATIONS.index(rot if rot in ROTATIONS else "none") + 1) % 4]
