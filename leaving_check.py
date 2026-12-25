"""The check to run before leaving the reading room, while the documents can still be photographed again.

It confirms that every page, original photo and note of every piece in the save folder has an identical copy in the
backup folder, and lists what is still unresolved in the open piece: red and amber pages, gaps in the page numbers,
pages whose text has not been read, photos still being processed.
"""
import hashlib
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

SUBFOLDERS = ("_spreads", "_originals", "_meta")


def _digest(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.digest()


def piece_files(base, prefix):
    """[(file, subfolder within the backup)] that the backup of this piece should hold."""
    folder = Path(base) / prefix
    pattern = re.compile(rf"^{re.escape(prefix)}_\d+\.jpe?g$", re.I)
    out = [(f, "") for f in folder.glob("*.jpg") if pattern.match(f.name)]
    for sub in SUBFOLDERS:
        out += [(f, sub) for f in (folder / sub).glob("*.*") if f.suffix.lower() in (".jpg", ".json")]
    return sorted(out)


def unsaved_backups(base, backup, prefix):
    """[(file, its place in the backup)] for files that are missing from the backup or differ from it."""
    wanted = [(f, Path(backup) / prefix / sub / f.name) for f, sub in piece_files(base, prefix)]
    notes = Path(base) / "_notes" / f"{prefix}.json"
    if notes.exists():
        wanted.append((notes, Path(backup) / "_notes" / notes.name))
    out = []
    for src, dst in wanted:
        try:
            same = dst.stat().st_size == src.stat().st_size and _digest(dst) == _digest(src)
        except OSError:
            same = False
        if not same:
            out.append((src, dst))
    return out


def all_pieces(base):
    """Every piece in the save folder."""
    root = Path(base)
    return sorted(d.name for d in root.iterdir() if d.is_dir() and not d.name.startswith("_")) if root.exists() else []


def not_backed_up(base, backup):
    """unsaved_backups over every piece."""
    out = []
    for prefix in all_pieces(base):
        out += unsaved_backups(base, backup, prefix)
    return out


def repair(pairs):
    """Copy each (file, place in the backup). A copy already there that differs is never overwritten: it is renamed
    first, so both versions are kept. An empty file is not copied. Returns how many could not be copied."""
    failed, stamp = 0, f"{datetime.now():%Y%m%d_%H%M%S}"
    for src, dst in pairs:
        try:
            if src.stat().st_size == 0:
                raise OSError("the file on this computer is empty")
            dst.parent.mkdir(parents=True, exist_ok=True)
            part = dst.with_name(dst.name + ".part")
            shutil.copy2(src, part)
            if _digest(part) != _digest(src):
                raise OSError("the copy does not match")
            if dst.exists():
                os.replace(dst, dst.with_name(f"{dst.name}.earlier-{stamp}"))
            os.replace(part, dst)
        except OSError:
            failed += 1
    return failed


def lost_files(base, prefix):
    """Names of page pictures and original photos that a page's record says should be there but are not."""
    folder, out = Path(base) / prefix, set()
    for sidecar in (folder / "_meta").glob("*.json"):
        if not (folder / f"{sidecar.stem}.jpg").exists():
            out.add(f"{sidecar.stem}.jpg")
        try:
            original = json.loads(sidecar.read_text(encoding="utf-8")).get("original")
        except (OSError, ValueError):
            out.add(sidecar.name)
            continue
        if original and not (folder / original).exists():
            out.add(Path(original).name)
    return sorted(out)


def missing_numbers(numbers):
    """Gaps in the page numbers, counting from 1, e.g. [2, 5] -> [1, 3, 4]."""
    have = set(numbers)
    return sorted(set(range(1, max(have) + 1)) - have) if have else []


def ranges(numbers):
    """[1, 2, 3, 7] -> "1-3, 7"."""
    out = []
    for n in sorted(set(numbers)):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def _inside(backup, base):
    b, a = Path(backup).resolve(), Path(base).resolve()
    return b == a or a in b.parents


def check(base, backup, prefix, red=(), unread=(), numbers=(), amber=(), waiting=False):
    """[(level, sentence)] with level "problem", "check" or "ok". red / amber / unread / numbers: page numbers of the
    open piece. waiting: a photo has been taken but not yet saved."""
    out = []
    if waiting:
        out.append(("problem", "A photo is still being processed. Wait a moment, then check again."))
    if not backup:
        out.append(("problem", "No backup folder is set, so these photos exist in one place only. Choose one in Settings."))
    elif not Path(backup).exists():
        out.append(("problem", f"The backup folder {backup} cannot be found. Is the drive plugged in?"))
    elif _inside(backup, base):
        out.append(("problem", "The backup folder is the save folder, or inside it, so it is not a second copy. "
                               "Choose another in Settings."))
    else:
        bad = not_backed_up(base, backup)
        absent = sum(not dst.exists() for _src, dst in bad)
        if absent:
            out.append(("problem", f"{absent} file(s) are missing from the backup."))
        if len(bad) > absent:
            names = ", ".join(src.name for src, dst in bad if dst.exists())
            out.append(("problem", f"{len(bad) - absent} file(s) differ from their backup copy ({names[:200]}). Check which "
                                   "is right. Copying keeps the earlier backup copy too."))
        if not bad:
            count = sum(len(piece_files(base, p)) for p in all_pieces(base))
            out.append(("ok", f"All {count} files of every piece are in the backup and identical."))
    gone = lost_files(base, prefix)
    if gone:
        out.append(("problem", f"Missing from this computer: {', '.join(gone)[:200]}. Look in the backup, or photograph "
                               "the page again."))
    if not numbers:
        out.append(("check", "No pages have been saved for this piece."))
    if red:
        out.append(("problem", f"Still to retake: page(s) {ranges(red)}."))
    if amber:
        out.append(("check", f"Worth a look: page(s) {ranges(amber)} have a warning."))
    gaps = missing_numbers(numbers)
    if gaps:
        out.append(("check", f"No page numbered {ranges(gaps)}: discarded on purpose?"))
    if unread:
        out.append(("check", f"Text not read yet: page(s) {ranges(unread)}. Word-list matches there are not known."))
    return out
