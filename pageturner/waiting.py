"""Photos that have been taken but are not a saved page yet.

A photo is on the phone only, for the second or two until it has been copied. If the copy fails, or PageTurner is closed first, it must
not be forgotten: so a small note of it is written in the piece's _waiting folder as soon as it has been taken, and removed once its page
is saved. Whatever is still there is shown as a red page, keeps its page number, and is copied when the phone is next connected.
"""
import hashlib
import json
import os
from pathlib import Path
from typing import NamedTuple

from pageturner.pages import page_no, replace_file

FOLDER = "_waiting"


class Shot(NamedTuple):
    """One photo, and all that was decided about it when it was taken. Nothing is looked up again later: by then another piece may be
    open, or another page be waiting for its retake."""
    prefix: str
    n: int                      # its page (the first of the two, for a photo of two pages)
    name: str = ""              # its file name on the phone
    replacing: bool = False     # a retake: it takes the place of page n
    splitting: object = False   # True: two pages, n and n + 1; or the numbers of the two pages it replaces, first half first
    axis: str | None = None     # how they lie: "lr" / "tb"
    layout: str | None = None   # see Engine._layout
    source: str = ""            # a photo that was on this computer already: where
    latest: bool = True         # the newest page: the next one is compared with it, to see whether the page was turned
    late: bool = False          # copied later than it was taken
    taken: float = 0.0
    error: str = ""             # what went wrong last time

    @property
    def pages(self):
        if isinstance(self.splitting, (tuple, list)):
            return tuple(self.splitting)
        return (self.n, self.n + 1) if self.splitting else (self.n,)

    @property
    def key(self):
        """Different for every photo of a piece."""
        where = "" if not self.source else "-" + hashlib.md5(self.source.encode()).hexdigest()[:8]
        return Path(self.name).name + where


def _path(base, shot):
    return Path(base) / shot.prefix / FOLDER / f"{shot.key}.json"


def add(base, shot):
    """Raises OSError if it cannot be written."""
    p = _path(base, shot)
    p.parent.mkdir(parents=True, exist_ok=True)
    d = {k: v for k, v in shot._asdict().items() if k not in ("prefix", "late")}
    d["n"] = str(shot.n)
    if isinstance(shot.splitting, (tuple, list)):
        d["splitting"] = [str(k) for k in shot.splitting]
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
        f.flush()
        os.fsync(f.fileno())                    # it is there for when things go wrong
    replace_file(tmp, p)


def remove(base, shot):
    p = _path(base, shot)
    try:
        p.unlink(missing_ok=True)
        p.parent.rmdir()                        # only if it is empty
    except OSError:
        pass


def there(base, shot):
    return _path(base, shot).exists()


def of(base, prefix):
    """The photos of a piece that are not saved yet, in the order they were taken."""
    out = []
    folder = Path(base) / prefix / FOLDER
    for f in folder.glob("*.json") if prefix and folder.exists() else ():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            n = page_no(d["n"])
            if n is None:
                continue
            if isinstance(d.get("splitting"), list):
                d["splitting"] = tuple(page_no(k) for k in d["splitting"])
            known = {k: v for k, v in d.items() if k in Shot._fields}
            out.append(Shot(**{**known, "prefix": prefix, "n": n, "late": True}))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(out, key=lambda s: (s.taken, s.n))


def everywhere(base):
    """The same for every piece."""
    try:
        pieces = sorted(d.parent.name for d in Path(base).glob(f"*/{FOLDER}"))
    except OSError:
        return []
    return [s for prefix in pieces for s in of(base, prefix)]


def renamed(base, prefix, old, new):
    """Page old has been given the number new."""
    for s in of(base, prefix):
        if old in s.pages:
            pair = tuple(new if k == old else k for k in s.splitting) if isinstance(s.splitting, tuple) else s.splitting
            add(base, s._replace(n=new if s.n == old else s.n, splitting=pair))
