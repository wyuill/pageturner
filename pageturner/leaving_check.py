"""The check to run before leaving the reading room, while the documents can still be photographed again.

It confirms that every page, original photo, note, correction and translation of every piece in the save folder has an identical copy in the
backup folder, and lists what is still unresolved in every piece: pages to take again or to look at, pages whose text has not been read,
photos that are still only on the phone. Gaps in the page numbers are only looked for in the open piece.
"""
import json
from pathlib import Path

from pageturner import waiting as not_saved
from pageturner.backup import all_pieces, copy, same, wanted, wanted_all
from pageturner.pages import numbers as in_use, ranges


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


def inside(backup, base):
    """Whether the backup folder is the save folder, or in it: then it is not a second copy."""
    b, a = Path(backup).resolve(), Path(base).resolve()
    return b == a or a in b.parents


def pages(ns):
    """"page 3", or "pages 3-5, 7"."""
    ns = list(ns)
    return f"page{'s' if len(ns) != 1 else ''} {ranges(ns)}"


def to_do(found, first=""):
    """[(level, what, [(piece, its pages)])] from what is known of every piece (see Elsewhere.totals), the piece `first` before the others."""
    order = sorted(found, key=lambda p: (p != first, p.lower()))
    out = [(level, what, left) for key, level, what in (("problem", "problem", "Take again"), ("check", "check", "Worth a look"))
           if (left := [(p, found[p][key]) for p in order if found[p][key]])]
    unread = sum(by["pages"] - by["read"] for by in found.values())
    if unread:
        out.append(("check", f"The text of {unread} page{'s' if unread != 1 else ''} has not been read yet, so words from your word list may be missed there.", []))
    return out


def check(base, backup, prefix, waiting=False):
    """[(level, sentence)] with level "problem", "check" or "ok", about where the photos are. prefix: the open piece. waiting: a photo has been
    taken but not yet saved."""
    out = []
    if waiting:
        out.append(("problem", "A photo is still being saved. Wait a moment."))
    else:
        left = {}
        for s in not_saved.everywhere(base):
            left.setdefault(s.prefix, set()).update(s.pages)
        if left:
            out.append(("problem", "Taken, but not saved on this computer yet: " + "; ".join(f"{p} {pages(ns)}" for p, ns in sorted(left.items()))
                        + ". Connect the phone and choose Copy photos not saved yet, in Take photos under \u2026 (More). Don't delete them from the phone."))
    if not backup:
        out.append(("check", "Your photos are in one place only. Choose a backup folder, for example on a USB stick, and every page is copied there too."))
    elif not Path(backup).exists():
        out.append(("problem", f"The backup folder {backup} cannot be found. Is the drive plugged in?"))
    elif inside(backup, base):
        out.append(("problem", "The backup folder is the save folder, or inside it, so it is not a second copy. "
                               "Choose another in Settings."))
    else:
        bad = not_backed_up(base, backup)
        absent = sum(not dst.exists() for _src, dst in bad)
        if absent:
            out.append(("problem", f"{absent} file{'s are' if absent != 1 else ' is'} missing from the backup."))
        if len(bad) > absent:
            names = ", ".join(src.name for src, dst in bad if dst.exists())
            out.append(("problem", f"{len(bad) - absent} file(s) differ from their backup copy ({names[:200]}). Check which "
                                   "is right. Copying keeps the earlier backup copy too."))
        if not bad:
            count = len(wanted_all(base, backup))
            out.append(("ok", f"All {count} files of every piece are in the backup and identical."))
    gone = [name for p in all_pieces(base) for name in lost_files(base, p)]
    if gone:
        out.append(("problem", f"Missing from this computer: {', '.join(gone)[:200]}. Look in the backup, or photograph "
                               "the page again."))
    gaps = missing_numbers(in_use(base, prefix)) if prefix else []
    if gaps:
        out.append(("check", f"{prefix} has no {pages(gaps)}. Did you discard {'them' if len(gaps) != 1 else 'it'} on purpose?"))
    return out
