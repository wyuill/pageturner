"""Files of your own work (your notes, and your findings): read, changed and saved so that nothing you typed is lost.

A file is written beside the old one and then takes its place. One that cannot be understood is set aside, not written over. One that
another program is holding (OneDrive, say) is left alone, and the change is refused, so the caller can keep it and try again. As
typing is saved every second or so, the file as it was before each day's first change is kept too, in _earlier."""
import copy, json, os, shutil, threading, time, uuid
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from pageturner.pages import replace_file

EARLIER = 10                    # days on which a file was changed for which it is kept as it was before
_lock = threading.RLock()
_cache = {}                     # path -> ((mtime_ns, size), document)
_blocked = set()                # files that could not be read: never written over
_held = set()                   # files that could not be written: tried just once each time until they can be, as each try holds up the window


def new_id():
    return uuid.uuid4().hex[:12]


class OwnFiles:
    """Documents that are dictionaries, one JSON file each."""

    def __init__(self, cfg, on_error=lambda text: None):
        self.cfg, self.on_error = cfg, on_error
        self._said = {}                                   # path -> what was last said to be wrong with it: once is enough

    def _say(self, p, text):
        if self._said.get(p) != text:
            self._said[p] = text
            self.on_error(text)

    def tidy(self, d):
        """Put right a document just read, if need be."""

    def load(self, p, blank, what):
        """The document in file p, or blank. Treat it as read-only: change it through change(). what: "your notes for BOOK"."""
        with _lock:
            try:
                st = p.stat()
                stamp = (st.st_mtime_ns, st.st_size)
            except OSError:
                return blank
            hit = _cache.get(p)
            if hit and hit[0] == stamp:
                _blocked.discard(p)
                return hit[1]
            try:
                d = json.loads(self._read(p, 1 if p in _blocked else 4))
                if not isinstance(d, dict):
                    raise ValueError("not one of these files")
            except OSError as e:            # e.g. held by a cloud-sync program for a moment: the file is fine
                _blocked.add(p)
                self._say(p, f"{what[0].upper()}{what[1:]} cannot be read just now ({e}). Nothing was changed.")
                return hit[1] if hit else blank
            except ValueError:
                # never write over what cannot be read: set the file aside first
                bad = p.with_name(f"{p.name}.unreadable-{new_id()[:6]}")
                try:
                    os.replace(p, bad)
                    self.on_error(f"The file with {what} could not be read and was kept as {bad.name}.")
                except OSError:
                    _blocked.add(p)
                    self._say(p, f"The file with {what} could not be read. Nothing was changed.")
                return blank
            _blocked.discard(p)
            d = {**blank, **d}
            self.tidy(d)
            _cache[p] = (stamp, d)
            return d

    def known(self, p):
        """False if the file is there but has not been read, so that what is in it cannot be shown or added to."""
        with _lock:
            return p not in _blocked or p in _cache

    @staticmethod
    def _read(p, tries=4):
        for attempt in range(tries):
            try:
                return p.read_text(encoding="utf-8")
            except OSError:
                if attempt == tries - 1:
                    raise
                time.sleep(0.1)

    @contextmanager
    def change(self, p, blank, what):
        """with files.change(path, ...) as doc: ...  - saved when the block ends without an error. OSError if it cannot be written; if it
        cannot be read, that is said and nothing is written."""
        with _lock:
            d = copy.deepcopy(self.load(p, blank, what))
            yield d
            if d == self.load(p, blank, what):
                return
            if p in _blocked:
                self._say(p, f"That change to {what} was NOT saved. Please try again in a moment.")
                return
            p.parent.mkdir(parents=True, exist_ok=True)
            self._keep_earlier(p)
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
            try:
                replace_file(tmp, p, 1 if p in _held else 6)
            except OSError:
                _held.add(p)
                raise
            _held.discard(p)
            _cache.pop(p, None)
            self._said.pop(p, None)
            self._backup(p, what)

    @staticmethod
    def _keep_earlier(p):
        folder = p.parent / "_earlier"
        kept = folder / f"{p.stem} {date.today().isoformat()}{p.suffix}"
        try:
            if p.exists() and not kept.exists():
                folder.mkdir(exist_ok=True)
                shutil.copy2(p, kept)
                for old in sorted(folder.glob(f"{glob_safe(p.stem)} ????-??-??{p.suffix}"))[:-EARLIER]:
                    old.unlink()
        except OSError:
            pass                                          # an extra: it must not stop your work being saved

    def _backup(self, p, what):
        if not self.cfg.get("backup_dir"):
            return
        try:
            dst = Path(self.cfg["backup_dir"]) / p.parent.name
            dst.mkdir(parents=True, exist_ok=True)
            if (dst / p.name).exists():                   # one earlier copy is kept
                os.replace(dst / p.name, dst / (p.name + ".previous"))
            shutil.copy2(p, dst / p.name)
        except OSError as e:
            self.on_error(f"Backup of {what} failed ({e}).")


def glob_safe(name):
    """A file name with nothing in it that a search pattern would take to mean something else."""
    return "".join(f"[{c}]" if c in "*?[" else c for c in name)
