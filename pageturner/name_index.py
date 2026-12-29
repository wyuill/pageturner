"""Finds names on every page in the background, and keeps the grouped list the Entities and Network tabs show."""
import ctypes
import os
import threading
import time

from pageturner import entities
from pageturner import language_models as lm

GROUPS = {"surname": "person", "person": "person", "name": "person", "place": "place", "unit": "org", "formation": "org",
          "organisation": "org", "organization": "org"}      # word-list groups that are names
SAVE_EVERY = 20                                              # seconds between showing what has been found so far


def list_hits(pg):
    """The definite word-list matches on a page that are names: [(kind, term, where, line, a, b)]."""
    out = []
    for where, m in (("ocr", pg.get("match")), ("deep", pg.get("deep_match"))):
        for h in (m or {}).get("hits", []):
            kind = GROUPS.get((h.get("group") or "").strip().lower())
            if kind and h["strength"] == "HIT":
                out.append((kind, h["term"], where, h["line"], h["a"], h["b"]))
    return out


class NameIndex:
    """names: the latest [entities.Name]. on_change() is called (from the worker thread) when they, or the progress, change."""

    def __init__(self, cfg, hub, can_run=lambda: True, on_change=lambda: None, on_error=lambda text: None):
        self.cfg, self.hub, self.can_run, self.on_change, self.on_error = cfg, hub, can_run, on_change, on_error
        self.store = entities.NameStore(cfg)
        self.names, self.done, self.total, self.ready = [], 0, 0, False
        self.tags = {}                                       # {(piece, n): [your tags]}, given by the window
        self.first = None                                    # the open piece: its pages go first
        self.finder = self.gaz = None
        self.same = entities.SameWords()                     # words you have said mean the same
        self.tools = None
        self.wake_up, self.stopping, self.dirty = threading.Event(), False, True
        self.thread = None

    @property
    def enabled(self):
        return bool(self.cfg.get("find_names", True))

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, daemon=True, name="names")
            self.thread.start()

    def stop(self):
        self.stopping = True
        self.wake_up.set()
        if self.thread:
            self.thread.join(3)

    def changed(self):
        """Pages, matches or corrections have changed: look again."""
        self.dirty = True
        self.wake_up.set()

    def set_tags(self, tags):
        if tags != self.tags:
            self.tags = tags
            self.changed()

    def reload_tools(self):
        """After an install."""
        self.tools = None
        self.changed()

    def correct(self, changes):
        self.store.correct(changes)
        self.changed()

    # ------------------------------------------------------------ the worker
    def _load_tools(self):
        if self.tools is not None:
            return
        names, spots = lm.path(self.cfg, "names"), lm.path(self.cfg, "places")
        self.finder = self.gaz = None
        try:
            if spots:
                from pageturner.places import Gazetteer
                self.gaz = Gazetteer(spots)
            if names:
                from pageturner.ner import NameFinder
                self.finder = NameFinder(names, threads=1)
        except Exception as e:                               # a damaged file: carry on with what works
            self.on_error(f"The name finder could not be started ({e}). Names are found by rank and list only.")
        self.tools = f"{'model' if self.finder else ''}+{'places' if self.gaz else ''}"

    def _loop(self):
        if os.name == "nt":
            # Lower than the window, but above the deep read (an idle-priority program). It was idle priority too (-15), and
            # then it could be left waiting for the processor while holding Python's lock, which froze the window.
            ctypes.windll.kernel32.SetThreadPriority(ctypes.c_void_p(ctypes.windll.kernel32.GetCurrentThread()), -2)
        while not self.stopping:
            self.wake_up.wait(30)
            self.wake_up.clear()
            if self.stopping or not self.enabled:
                continue
            try:
                self.run_once()
            except Exception as e:
                self.on_error(f"Finding names stopped: {e}")
                time.sleep(5)

    def run_once(self):
        """Search the pages that need it, then group everything again if anything has changed."""
        self._load_tools()
        with self.hub.lock:
            pages = dict(self.hub.pages)
        todo = []
        for key, pg in pages.items():
            k = entities.text_key(pg, self.tools)
            if self.store.get(*key, k) is None:
                todo.append((key[0] != self.first, key, pg, k))
        todo.sort(key=lambda t: t[:2])
        self.done, self.total = len(pages) - len(todo), len(pages)
        shown, unsaved = time.time(), set()
        if todo and not self.ready:
            self._group(pages)                               # what is known already, straight away
        try:
            for _later, (prefix, n), pg, k in todo:
                while not self.can_run() and not self.stopping:
                    time.sleep(0.5)                          # reading pages comes first
                if self.stopping or not self.enabled:
                    return
                self.store.put(prefix, n, k, entities.page_mentions(pg, self.finder, self.gaz))
                unsaved.add(prefix)
                self.done += 1
                self.dirty = True
                if time.time() - shown > SAVE_EVERY:
                    self._save(unsaved)
                    self._group(pages)
                    shown = time.time()
        finally:
            self._save(unsaved)
        if self.dirty or not self.ready:
            self._group(pages)

    def _save(self, unsaved):
        for prefix in unsaved:
            try:
                self.store.save(prefix)
            except OSError as e:                             # e.g. held by a sync program: found again next time
                self.on_error(f"The names found in {prefix} could not be saved ({e}).")
        unsaved.clear()

    def _group(self, pages):
        self.dirty = False
        found, hits = {}, {}
        for key, pg in pages.items():
            got = self.store.get(*key, entities.text_key(pg, self.tools))
            if got:
                found[key] = got
            hits[key] = list_hits(pg)
        fixes = self.store.corrections()
        self.same = entities.SameWords(fixes)
        self.names = entities.build(pages, found, fixes, self.gaz, hits, self.tags)
        self.ready = True
        self.on_change()
