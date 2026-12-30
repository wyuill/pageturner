"""The second copy: which files belong in the backup folder, and copying the ones that are missing or differ.

"Back up now" (Engine.sync_backup) and "Before you leave" (leaving_check.py) use the same list, so one cannot say that all is well
while the other finds something missing."""
import hashlib
import os
import shutil
from datetime import datetime
from pathlib import Path

from pageturner.pages import file_no
from pageturner.wordlist import typed_path

SUBFOLDERS = ("_spreads", "_originals", "_meta")
SMALL = 1 << 18                 # files up to this size are always compared byte by byte: a changed record can keep its size


def digest(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.digest()


def all_pieces(base):
    """Every piece in the save folder."""
    root = Path(base)
    return sorted(d.name for d in root.iterdir() if d.is_dir() and not d.name.startswith("_")) if root.exists() else []


def piece_files(base, prefix):
    """[(file, subfolder within the backup)] of a piece: its pages, the photos as taken and the pages' records."""
    folder = Path(base) / prefix
    out = [(f, "") for f in folder.glob("*.jpg") if file_no(prefix, f.name)]
    for sub in SUBFOLDERS:
        out += [(f, sub) for f in (folder / sub).glob("*.*") if f.suffix.lower() in (".jpg", ".json")]
    return sorted(out)


def own_work(base, prefix):
    """What you have added to a piece: its notes (with your corrections to the text) and its translations."""
    notes = Path(base) / "_notes" / f"{prefix}.json"
    return ([notes] if notes.exists() else []) + sorted((Path(base) / "_translations" / prefix).glob("*.json"))


def shared_work(base):
    """What you have added that is about every piece: names you corrected or combined, words you typed in to look for, and your findings (not the copies of
    them to read, which are made again whenever they are needed)."""
    f, found = Path(base) / "_names" / "_corrections.json", Path(base) / "_findings"
    return [x for x in (f, typed_path(base)) if x.exists()] + sorted(found.glob("*.json"))


def wanted(base, backup, prefix):
    """[(file, its place in the backup)] for one piece."""
    base, backup = Path(base), Path(backup)
    return [(f, backup / prefix / sub / f.name) for f, sub in piece_files(base, prefix)] \
        + [(f, backup / f.relative_to(base)) for f in own_work(base, prefix)]


def wanted_all(base, backup):
    """The same for every piece, and what is shared between them."""
    out = [pair for prefix in all_pieces(base) for pair in wanted(base, backup, prefix)]
    return out + [(f, Path(backup) / f.relative_to(base)) for f in shared_work(base)]


def same(src, dst, thorough=True):
    """Whether a copy is identical. thorough=False: a big file with the same size and time is taken to be."""
    try:
        a, b = Path(src).stat(), Path(dst).stat()
        if a.st_size != b.st_size:
            return False
        if not thorough and a.st_size > SMALL and abs(a.st_mtime - b.st_mtime) <= 2:         # a USB stick counts in 2 seconds
            return True
        return digest(src) == digest(dst)
    except OSError:
        return False


def copy(src, dst, keep_earlier=True):
    """Copy a file and check the copy. Raises OSError if it cannot be done. An empty file is not copied. A different copy
    already there is renamed first (keep_earlier), so both versions are kept."""
    src, dst = Path(src), Path(dst)
    if src.stat().st_size == 0:
        raise OSError("the file on this computer is empty")
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(dst.name + ".part")
    shutil.copy2(src, part)
    if digest(part) != digest(src):
        raise OSError("the copy does not match")
    if keep_earlier and dst.exists():
        os.replace(dst, dst.with_name(f"{dst.name}.earlier-{datetime.now():%Y%m%d_%H%M%S}"))
    os.replace(part, dst)


def newer(dst, src):
    """Whether the copy is newer than the file here, as after going back to an older save folder."""
    try:
        return Path(dst).stat().st_mtime > Path(src).stat().st_mtime + 2
    except OSError:
        return False


def copy_soon(cfg, path):
    """Copy one file of your own work, just saved, if there is a backup folder. Returns what went wrong, or ""."""
    if not cfg.get("backup_dir"):
        return ""
    try:
        copy(path, Path(cfg["backup_dir"]) / Path(path).relative_to(cfg["base_dir"]), keep_earlier=False)
        return ""
    except (OSError, ValueError) as e:
        return str(e)
