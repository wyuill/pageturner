"""The check to run before leaving the reading room, while the documents can still be photographed again.

It confirms that every page, original photo, note, correction and translation of every piece in the save folder has an identical copy in the
backup folder, and lists what is still unresolved in the open piece: red and amber pages, gaps in the page numbers,
pages whose text has not been read, photos that are still only on the phone.
"""
import json
from pathlib import Path

from pageturner import waiting as not_saved
from pageturner.backup import copy, same, wanted, wanted_all
from pageturner.pages import ranges


def unsaved_backups(base, backup, prefix):
    """[(file, its place in the backup)] for files of a piece that are missing from the backup or differ from it."""
    return [(src, dst) for src, dst in wanted(base, backup, prefix) if not same(src, dst)]


def not_backed_up(base, backup):
    """The same for every piece, and what is shared between them."""
    return [(src, dst) for src, dst in wanted_all(base, backup) if not same(src, dst)]


def repair(pairs):
    """Copy each (file, place in the backup). A copy already there that differs is never overwritten: it is renamed
    first, so both versions are kept. An empty file is not copied. Returns how many could not be copied."""
    failed = 0
    for src, dst in pairs:
        try:
            copy(src, dst)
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
    have = {int(n) for n in numbers}
    return sorted(set(range(1, max(have) + 1)) - have) if have else []


def _inside(backup, base):
    b, a = Path(backup).resolve(), Path(base).resolve()
    return b == a or a in b.parents


def check(base, backup, prefix, red=(), unread=(), numbers=(), amber=(), waiting=False):
    """[(level, sentence)] with level "problem", "check" or "ok". red / amber / unread / numbers: page numbers of the
    open piece. waiting: a photo has been taken but not yet saved."""
    out = []
    if waiting:
        out.append(("problem", "A photo is still being processed. Wait a moment, then check again."))
    else:
        left = {}
        for s in not_saved.everywhere(base):
            left.setdefault(s.prefix, set()).update(s.pages)
        if left:
            out.append(("problem", "Taken, but not saved on this computer yet: " + "; ".join(f"{p} page(s) {ranges(ns)}" for p, ns in sorted(left.items()))
                        + ". Connect the phone and choose Copy photos not saved yet, in Take photos under \u2026 (More). Don't delete them from the phone."))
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
            count = len(wanted_all(base, backup))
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
