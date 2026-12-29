"""Old copies of processed pages. PageTurner keeps each page's picture, its original photo and what you discarded, and nothing else: a
processed page can be made again from its original. Earlier versions kept every picture a new crop replaced (in _replaced) and, for
good, the copies for "Undo the last cropping" (in _redetect_undo). They took more room than the pages themselves."""
import re
import shutil
from pathlib import Path

from pageturner.pages import load_meta


def has_source(base, piece, picture):
    """Whether the original photo that an old picture of a page was made from is still there. (An original is never newer than what
    was made from it. The original of a page taken again is kept in _replaced too.)"""
    m = re.match(re.escape(piece) + r"_(\d{4,})", picture.name)
    original = load_meta(base, piece, int(m[1])).get("original") if m else None
    if not original:
        return False
    folder = Path(base) / piece
    now = Path(original) if Path(original).is_absolute() else folder / original
    made = picture.stat().st_mtime + 5
    return any(p.exists() and p.stat().st_mtime <= made for p in (now, *(folder / "_replaced").glob(f"{now.stem}_original*")))


def clear(base, in_use=lambda: ()):
    """Remove them from every piece. in_use(): folders of copies that can still be undone with. Returns (pictures removed, bytes)."""
    count = size = 0
    for folder in [d for d in Path(base).iterdir() if d.is_dir() and not d.name.startswith((".", "_"))]:
        for f in (folder / "_replaced").glob("*.jpg"):
            try:
                if "_original" in f.name or not has_source(base, folder.name, f):
                    continue
                room = f.stat().st_size
                f.unlink()
                count, size = count + 1, size + room
            except OSError:                              # in use, or gone meanwhile: next time
                continue
        for d in (folder / "_redetect_undo").glob("*"):
            if d.is_dir() and d not in in_use():
                files = [f for f in d.rglob("*") if f.is_file()]
                size += sum(f.stat().st_size for f in files)
                count += sum(f.suffix == ".jpg" for f in files)
                shutil.rmtree(d, ignore_errors=True)
        for d in (folder / "_replaced", folder / "_redetect_undo"):
            try:
                d.rmdir()                                # only if there is nothing left in it
            except OSError:
                pass
    return count, size
