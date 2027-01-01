"""The controller's part for photos that hold two pages: noticing them, splitting them later (page 3 becomes 3_1 and 3_2, see
rename_page.py, and no other page changes its number) and putting two halves together again."""
import threading

import cv2
import numpy as np

from pageturner import page_detect
from pageturner import results
from pageturner.pages import page_path

WARNING = "two_pages"                                    # the code of the warning, with the others in page_rules.CHECK_TEXT


def second_first(axis, rotation):
    """Whether the right (or lower) half of a photo is the first page once the photo is turned to be read."""
    return rotation == "180" or (axis, rotation) in (("lr", "ccw"), ("tb", "cw"))


def shown_axis(axis, rotation):
    """How the halves lie on the page as shown: turned a quarter, side by side becomes one above the other. (Works both ways.)"""
    return axis if rotation in ("none", "180", None) else "tb" if axis == "lr" else "lr"


class TwoPages:
    """Mixed into Controller."""

    # ------------------------------------------------------------ noticing
    def _note_two(self, p, pg):
        """Note on the page whether it looks like two pages (found by the reader, see page_detect.two_pages)."""
        p["two"] = None
        if pg and self.cfg.get("two_pages", "warn") != "off" and not p["one_page"] and not p["halves"] and p["original"]:
            p["two"] = pg["ocr"].get("two")
        self._derive(p)

    def two_pages_changed(self):
        """The setting was changed."""
        self.to_split = set()
        for n, p in self.pages.items():
            self._note_two(p, self.hub.get(self.eng.prefix, n))
        self.look_for_two()
        self.pages_changed.emit()
        self.selected.emit(self.sel)
        self._emit_step(force=True)

    def _two_noticed(self, n):
        """A page just read looks like two."""
        p = self.pages[n]
        if not p["two"] or p["approved"]:
            return
        if p["auto_split"] and self.cfg.get("two_pages") == "auto":
            self.to_split.add(n)
            self._split_waiting()
            return                                       # if it could not be done just now, it is tried again every second
        self._log(f"Page {n}: {p['advice']}", "check")
        if self.eng.running and n == self.eng.last_saved:
            self.recent_check = n

    def look_for_two(self):
        """Pages read before this was looked for: look now, in the background."""
        prefix = self.eng.prefix
        todo = [n for n, p in sorted(self.pages.items()) if p["original"] and not p["halves"] and (pg := self.hub.get(prefix, n))
                and pg["ocr"].get("rv") and "two" not in pg["ocr"]]
        if not todo or self.hub.loading or self.cfg.get("two_pages", "warn") == "off":
            return

        def go():
            found = 0
            for n in todo:
                while self.svc.pending and not self._stopping:
                    threading.Event().wait(1)
                if self._stopping or self.eng.prefix != prefix:
                    return
                pg = self.hub.get(prefix, n)
                path = page_path(self.cfg["base_dir"], prefix, n)
                if not pg or "two" in pg["ocr"]:
                    continue
                try:
                    taken = path.stat().st_mtime_ns
                    img = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_REDUCED_COLOR_4)
                    two = page_detect.two_pages(img, results.as_read(pg)["lines"])
                    with self.numbers_lock:              # not if the page has been changed or split meanwhile
                        if self.hub.get(prefix, n) is not pg or path.stat().st_mtime_ns != taken:
                            continue
                        self.hub.set_two(prefix, n, two)
                except (OSError, cv2.error, ValueError):
                    continue
                if two:
                    found += 1
                    self.ev.put({"type": "match", "prefix": prefix, "n": n, "fresh": False})
            if found:
                self.ev.put({"type": "info", "level": "check", "text": f"{found} page{'s' if found != 1 else ''} of this piece may be two pages in "
                             "one photo. See To check in Check photos, or Split pages that look like two in the \u2026 menu there."})
        threading.Thread(target=go, daemon=True, name="two").start()

    def suggested(self):
        """The pages that look like two and that you have not decided on."""
        return [n for n, p in sorted(self.pages.items()) if p.get("two") and not p["approved"]]

    def one_page(self, n):
        """You say that it is one page: don't ask again."""
        p = self.pages.get(n)
        if not p or self._wait_for_redetect() or not self._set_meta(n, one_page=True):
            return
        p["one_page"] = True
        self.to_split.discard(n)
        self._note_two(p, self.hub.get(self.eng.prefix, n))
        if self.recent_check == n and p["level"] == "ok":
            self.recent_check = 0
        self.page_updated.emit(n)
        if self.sel == n:
            self.selected.emit(n)
        self._emit_step(force=True)

    # ------------------------------------------------------------ splitting
    def _numbers_wait(self):
        """Why a page cannot be given another number now, or ""."""
        if self.redetecting:
            return "the page edges are still being found again"
        if self.exporting:
            return "the PDF is still being made"
        if self.translate_busy:
            return "a page is still being translated"
        return ""

    def _plan(self, n, axis=None, at=None, by_hand=False):
        p = self.pages[n]
        two = p.get("two") or {}
        axis = axis or two.get("axis") or "tb"
        if at is None and two.get("axis") == axis:
            at = two["at"]
        return {"axis": axis, "at": at, "by_hand": by_hand, "second_first": second_first(axis, p["rotation"])}

    def can_split(self, n):
        p = self.pages.get(n)
        return bool(p and p["original"] and not p["halves"])

    def can_join(self, n):
        p = self.pages.get(n)
        return bool(p and p["original"] and p["halves"])

    def split_page(self, n, axis=None, at=None, by_hand=False):
        """Split a page into two (axis and at: on the photo as saved, not as turned). Without them: as it was noticed."""
        if not self.can_split(n):
            self._log(f"Page {n} cannot be split: " + ("it is half of a photo already." if self.pages.get(n) else "it is not there."), "check")
            return False
        made = self._split({n: self._plan(n, axis, at, by_hand)})
        if made:
            a, b = made[n]
            self.toast.emit(f"Page {n} split into {a} and {b}", lambda prefix=self.eng.prefix, uid=self.uid(a): self._undo_split(prefix, uid))
        return bool(made)

    def _undo_split(self, prefix, uid):
        n = next((n for n, p in self.pages.items() if p.get("uid") == uid), None) if prefix == self.eng.prefix else None
        if n is None:
            self._log(f"Open piece {prefix} to put the page together again (More, Make it one page again).", "check")
        else:
            self.join_page(n)

    def split_suggested(self):
        """Split every page that looks like two."""
        made = self._split({n: self._plan(n) for n in self.suggested()})
        if made:
            self._log(f"{len(made)} photo{'s' if len(made) != 1 else ''} split into two pages. To put one together again: More, "
                      "Make it one page again.", "ok")

    def _split_waiting(self):
        """Split the pages waiting for it in automatic mode, as soon as no photo is being worked on."""
        self.to_split &= set(self.suggested())
        if not self.to_split or self._numbers_wait():
            return
        made = self._split({n: self._plan(n) for n in self.to_split}, quiet=True)
        for n, (a, b) in (made or {}).items():
            self._log(f"Page {n} looked like two pages, so it is now pages {a} and {b}. Not right? More, Make it one page again.", "ok")

    def _split(self, wanted, quiet=False):
        """wanted: {n: see _plan}. Returns {n: (page, page)}, or None if it cannot be done just now."""
        def do():
            if not all(self.can_split(n) for n in wanted):   # asked for twice: the first time has only just been done
                raise OSError("it has been split already")
            for n in wanted:
                self.uid(n, create=True)                     # to find it again, whatever its number
            made = self.eng.split_pages(wanted)
            for n, (a, _b) in made.items():
                self._renamed(n, a)
                self.pages[a]["two"] = None                  # it is being done: no longer a question
                self.to_split.discard(a)
            return made
        return self._change_numbers(do, quiet) if wanted else None

    def join_page(self, n):
        """Make a split photo one page again."""
        if not self.can_join(n):
            return
        prefix = self.eng.prefix

        def do():
            first, whole, gone = self.eng.join_pages(n)
            if gone:
                self.hub.discard(prefix, gone)
                self.deep.cancel(prefix, gone)
                self.pages.pop(gone, None)
            self._renamed(first, whole)
            self.sel = whole
            return whole, gone
        done = self._change_numbers(do)
        if done:
            whole, gone = done
            self._notes_saved(0)
            self._log(f"Page {whole} is one page again." + (" Its two halves' notes and tags are together on it." if gone else ""), "ok")

    # ------------------------------------------------------------ page numbers
    def _change_numbers(self, do, quiet=False):
        """Do something that gives pages another number. Returns what do() does, or None if it cannot be done just now (and says so,
        unless quiet)."""
        why = self._numbers_wait()
        if quiet and (why or self.eng.working or not self.eng.jobs.empty() or self.eng.capture_lock.locked()):
            return None                                       # without disturbing what you are typing: it is tried again
        if why:
            if not quiet:
                self._log(f"Please wait: {why}.", "check")
            return None
        self.numbers_changing.emit()                          # things typed for a page are saved while its number is still right
        # the readers' results come in on other threads: held up meanwhile
        with self.numbers_lock, self.eng.quiet() as ok:
            if not ok:
                if not quiet:
                    self._log("A photo is being taken or saved. Try again in a moment.", "check")
                return None
            while not self.ev.empty():                        # what has been said about pages by their old numbers
                self._pump()
            try:
                out = do()
            except OSError as e:
                self.to_split.clear()
                self._log(f"That was not done: {e}. Try again in a moment.", "check")
                sel = self.sel                                # show what is there now
                self._load_pages()
                self.sel = sel if sel in self.pages else self.sel
                out = None
        self.pages_reset.emit()
        self.selected.emit(self.sel)
        self._emit_step(force=True)
        return out

    def _renamed(self, old, new):
        """Bring all that goes by page number up to date: page `old` is now page `new`."""
        if old == new:
            return
        prefix = self.eng.prefix
        self.svc.drop(prefix, old)
        self._again_forget((prefix, old))
        self.deep.cancel(prefix, old)
        self.hub.rename(prefix, old, new)
        self.notes.rename(prefix, old, new)
        if (prefix, old) in self.queued:
            self.queued.discard((prefix, old))
            self.photo_read[(prefix, old)] = "moved"          # a result still to come is of no use
        self.ocr_failed.discard((prefix, old))
        p = self.pages.pop(old)
        p["n"], p["path"] = new, str(page_path(self.cfg["base_dir"], prefix, new))
        self.pages[new] = p
        self.crop_wanted.pop(old, None)
        self.to_split = {new if n == old else n for n in self.to_split}
        self.sel, self.problem, self.recent_check = (new if n == old else n for n in (self.sel, self.problem, self.recent_check))
        self._item_starts.clear()
        self._notes_csv.start()
