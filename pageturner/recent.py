"""The pieces you have photographed, the one opened last first, for the Home screen."""
import os
from pathlib import Path

from pageturner.backup import all_pieces
from pageturner.pages import load_meta, numbers, page_path

KEEP = 50


def opened(cfg, prefix):
    """Note that a piece was opened. A new list each time: the one in the default settings is shared."""
    cfg["recent"] = [prefix, *(p for p in cfg.get("recent") or [] if p.lower() != prefix.lower())][:KEEP]


def lost(cfg):
    """Whether the save folder is not there though it should be: a USB drive that is not plugged in, or a folder that was moved. A new
    install has none yet either, but then no pages were ever seen in it."""
    base = Path(cfg["base_dir"])
    return not base.exists() and (bool(cfg.get("had_pages")) or not Path(base.anchor or ".").exists())


def pieces(base, recent=()):
    """[{"prefix", "pages": how many, "thumb": its first page, as ThumbCache wants it}] of every piece with pages. First those in recent, in that
    order, then the others by when their last page was made."""
    order, out = {p.lower(): i for i, p in enumerate(recent)}, []
    for prefix in all_pieces(base):
        try:
            ns = numbers(base, prefix)
            if not ns:
                continue
            first, last = page_path(base, prefix, min(ns)), page_path(base, prefix, max(ns))
            thumb = {"path": str(first), "mtime": os.stat(first).st_mtime, "rotation": load_meta(base, prefix, min(ns)).get("rotation", "none")}
            out.append((order.get(prefix.lower(), len(order)), -os.stat(last).st_mtime, prefix, len(ns), thumb))
        except OSError:                              # it went meanwhile, or a sync program has it
            continue
    return [{"prefix": p, "pages": n, "thumb": t} for _i, _when, p, n, t in sorted(out, key=lambda r: r[:3])]
