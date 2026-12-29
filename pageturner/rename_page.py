"""Giving a page another number: 3 becomes 3_1 when its photo turns out to hold two pages (the second is 3_2), and 3 again when they
are put back together. No other page is touched, so page numbers that have been cited or written down stay right.

A page is several files (the picture, its record, its text, its deep read, its translation), all named after its number. They are
moved together or not at all: what is to be done is written down first, in _rename.json in the piece's folder, so that a move cut
short, by a power cut say, is finished at the next start (see finish). Nothing is deleted or written over: a leftover file in the
way, such as the text of a page discarded earlier, is kept under another name."""
import json, time
from pathlib import Path

from pageturner.pages import meta_path, page_path, replace_file

NOTE = "_rename.json"


def files(base, prefix, n):
    base, name = Path(base), f"{prefix}_{n:04d}.json"
    return [page_path(base, prefix, n), meta_path(base, prefix, n), *(base / d / prefix / name for d in ("_ocr", "_deep", "_translations"))]


def rename(base, prefix, old, new, over=False):
    """Raises OSError, with everything back in its old place, if a file cannot be moved or there is a page in the way.
    over: a page in the way is kept under another name too (in the backup folder: an old copy)."""
    pairs = [(a, b) for a, b in zip(files(base, prefix, old), files(base, prefix, new)) if a.exists()]
    if not page_path(base, prefix, old).exists():
        raise OSError(f"the picture of page {old} is not there")
    if page_path(base, prefix, new).exists() and not over:
        raise OSError(f"there is a page {new} already")
    stamp = time.strftime("%Y%m%d_%H%M%S")
    moves = [(b, b.with_name(f"{b.name}.earlier-{stamp}")) for b in files(base, prefix, new) if b.exists()] + pairs
    note = Path(base) / prefix / NOTE
    tmp = note.with_suffix(".tmp")
    tmp.write_text(json.dumps([[str(p.relative_to(base)) for p in m] for m in moves]), encoding="utf-8")
    replace_file(tmp, note)
    done = []
    try:
        for a, b in moves:
            replace_file(a, b)
            done.append((a, b))
    except OSError:
        for a, b in reversed(done):
            replace_file(b, a)                            # if this fails too, the note stays and the move is finished next time
        note.unlink()
        raise
    note.unlink()


def finish(base):
    """Finish moves that were cut short. Returns the pieces this was done for."""
    base, done = Path(base), []
    for note in sorted(base.glob(f"*/{NOTE}")) if base.exists() else []:
        try:
            # in the same order as before: a file that has gone and one whose new place is taken have been moved already
            for a, b in json.loads(note.read_text(encoding="utf-8")):
                if (base / a).exists() and not (base / b).exists():
                    replace_file(base / a, base / b)
            note.unlink()
            done.append(note.parent.name)
        except (OSError, ValueError):                     # held by another program: at the next start
            continue
    return done
