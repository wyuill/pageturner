"""Where a page's files live, and its small JSON sidecar (crop outline, original photo, rotation)."""
import json, os
from pathlib import Path

ROTATIONS = ("none", "cw", "180", "ccw")          # clockwise order, used by "Rotate 90°"


def page_path(base, prefix, n):
    return Path(base) / prefix / f"{prefix}_{n:04d}.jpg"


def meta_path(base, prefix, n):
    return Path(base) / prefix / "_meta" / f"{prefix}_{n:04d}.json"


def load_meta(base, prefix, n):
    p = meta_path(base, prefix, n)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_meta(base, prefix, n, meta):
    p = meta_path(base, prefix, n)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
    os.replace(tmp, p)


def update_meta(base, prefix, n, **kw):
    m = load_meta(base, prefix, n)
    m.update(kw)
    save_meta(base, prefix, n, m)
    return m


def next_rotation(rot):
    return ROTATIONS[(ROTATIONS.index(rot if rot in ROTATIONS else "none") + 1) % 4]
