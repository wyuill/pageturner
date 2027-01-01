"""The engine's part for two pages found in one photo: splitting them, and making them one page again."""
from contextlib import contextmanager

import numpy as np

from pageturner import geometry
from pageturner import page_detect as pd
from pageturner import rename_page
from pageturner import waiting
from pageturner.page_rules import keeps_whole
from pageturner.notes import page_uid
from pageturner.pages import half, load_meta, numbers, page_path, read_meta

class Splitting:
    """Mixed into Engine."""

    # ------------------------------------------------------------ two pages in one photo, found out later
    @contextmanager
    def quiet(self):
        """with eng.quiet() as ok: ...  - a page may be given another number in the block if ok: no photo is being taken or worked on, and
        none will be before the block ends."""
        if not self.capture_lock.acquire(blocking=False):
            yield False
            return
        try:
            with self.taking:                            # jobs added in the block are begun after it
                yield not self.working and self.jobs.empty()
        finally:
            self.capture_lock.release()

    def _numbers(self):
        """The page numbers in use, with those of photos that could not be copied from the phone."""
        return numbers(self.cfg["base_dir"], self.prefix) | set(self.flagged)

    def _rename(self, old, new):
        """Give a page another number. Raises OSError, with nothing changed, if it cannot be done just now."""
        prefix = self.prefix
        rename_page.rename(self.cfg["base_dir"], prefix, old, new)
        waiting.renamed(self.cfg["base_dir"], prefix, old, new)

        def now(n):
            return new if n == old else n
        with self.flag_lock:
            self._flagged = {now(n): f for n, f in self._flagged.items()}
        self.retake, self.last_saved, self.live_ref_n = now(self.retake), now(self.last_saved), now(self.live_ref_n)
        self.backup_todo = {(p, now(n) if p == prefix else n) for p, n in self.backup_todo}
        if self.cfg.get("backup_dir"):
            self.jobs.put(("__renamed__", prefix, old, new))

    def _rename_backup(self, prefix, old, new):
        """The same in the backup folder, so that no copy is left there under the old number."""
        with self.backup_lock:
            if page_path(self.cfg["backup_dir"], prefix, old).exists():
                rename_page.rename(self.cfg["backup_dir"], prefix, old, new, over=True)

    def split_pages(self, wanted):
        """Split photos saved as one page into two: page 3 becomes 3_1 and 3_2, and no other page changes its number. Only within quiet().
        wanted: {n: {"axis": "lr"/"tb", "at": 0-1 or None, "second_first": the second half comes first, "by_hand"}}.
        Returns {n: (page, page)}. The splitting itself is done by the worker."""
        out, wrong = {}, None
        for n, how in sorted(wanted.items()):
            a, b = half(n, 1), half(n, 2)
            try:
                if n != a:                               # (it is, if an earlier split was cut short)
                    self._rename(n, a)
            except OSError as e:
                wrong = e
                self.info(f"Page {n} was not split: {e}. Try again in a moment.", "check")
                continue
            out[n] = (a, b)
            self.jobs.put(("__split__", self.prefix, a, (b, a) if how.get("second_first") else (a, b), how["axis"], how.get("at"),
                           bool(how.get("by_hand"))))
            if self.retake == a:
                self.retake_pair = (a, b)
            if self.last_saved == a:
                self.last_saved = b
            for k in (a, b):
                self.log(self.prefix, k, f"{self.prefix}_{k:04d}.jpg", "", "SPLIT", "", f"split from page {n}", "", "")
        if wrong and not out:
            raise wrong
        return out

    def can_split(self, n, meta=None):
        """Whether page n is a whole photo that can be split."""
        meta = load_meta(self.cfg["base_dir"], self.prefix, n) if meta is None else meta
        return not meta.get("pages") and self.original_of(n, meta) is not None

    def _do_split(self, prefix, n, pair, axis, at, by_hand):
        m = read_meta(self.cfg["base_dir"], prefix, n)
        orig = self.original_of(n, m, prefix)
        if m.get("pages") or orig is None:
            raise OSError("its photo as taken is missing" if orig is None else "it is split already")
        self.process(prefix, n, orig, "", True, pair, axis=axis, at=at, fold=by_hand, now=m)
        self._share_pins(prefix, n, pair[0] if pair[1] == n else pair[1])

    def _share_pins(self, prefix, n, other):
        """Pins that are on the other half now belong to that page."""
        base = self.cfg["base_dir"]
        a, b = (load_meta(base, prefix, k) for k in (n, other))
        on = lambda pin, m: all(0 <= v <= 1 for v in geometry.to_page(pin["x"], pin["y"], m["geom"]))
        self.notes.move_pins(prefix, a.get("uid"), b.get("uid"), n, other, lambda pin: not on(pin, a) and on(pin, b))

    def halves(self, n):
        """The pages made from the same photo as page n, in order."""
        return sorted(self.made_from_same_photo(self.prefix, n, load_meta(self.cfg["base_dir"], self.prefix, n)))

    def join_pages(self, n):
        """Make the two halves of a photo one page again: 3_1 and 3_2 become 3. (Of pages 3 and 4, taken as two, 4 is then free.) Only
        within quiet(). Notes, tags and pins of both are kept. Returns (the first half's number, the page's number now, the number
        that has gone or None)."""
        base, prefix = self.cfg["base_dir"], self.prefix
        halves = self.halves(n)
        first, gone = halves[0], halves[1] if len(halves) > 1 else None
        uids = [page_uid(base, prefix, k) for k in halves]
        if None in uids:
            raise OSError("a page cannot be read just now")
        whole = int(first)
        if first != whole:
            self._rename(first, whole)
        try:
            if gone and not self.discard_page(gone, notes=False):
                raise OSError(f"page {gone} is not there")
        except OSError:
            if first != whole:
                self._rename(whole, first)
            raise
        if self.retake == whole:
            self.retake_pair = None
        if gone:
            self.notes.join(prefix, uids[1], uids[0], whole)
        self.jobs.put(("__join__", prefix, whole))
        self.log(prefix, whole, f"{prefix}_{whole:04d}.jpg", "", "JOINED", "", "one page again", "", "")
        return first, whole, gone

    def _do_join(self, prefix, n):
        m = read_meta(self.cfg["base_dir"], prefix, n)
        orig = self.original_of(n, m, prefix)
        if orig is None:
            raise OSError("its photo as taken is missing")
        self.process(prefix, n, orig, "", True, False, now=m, layout="one")

    def _as_now(self, prefix, img, meta):
        """Like analyse, but with the corners the page has now."""
        size = (img.shape[1], img.shape[0])
        geom = geometry.from_meta(meta, size, self.cfg.get("crop_margin", 0.015), self.cfg.get("spread_overlap", 0.03))
        how = meta.get("how") or ("warp" if meta.get("cropped") else "none")
        quad = meta.get("quad")
        found = self.analyse(prefix, img, quad if meta.get("manual_quad") else None, False if keeps_whole(meta) else None,
                             quad if how == "sheet" else None)
        src = np.float32(geom["src"])
        find = pd.PageFind(quad=np.float32(quad), size=size, confident=True) if quad else pd.PageFind(size=size)
        return {**found, "find": find, "src": src, "how": how, "flat": img if how == "none" else pd.warp(img, src),
                "turned": meta.get("turned") or 0.0}
