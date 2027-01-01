"""The engine's part for cropping pages again: once they have been read, and for a whole piece, with undo."""
import hashlib
import shutil
from datetime import datetime
from pathlib import Path

from pageturner import geometry
from pageturner import page_detect as pd
from pageturner import sheets
from pageturner.image_checks import in_words, load_upright
from pageturner.page_rules import cropped_by_hand, keeps_whole
from pageturner.pages import load_meta, meta_path, page_path, update_meta
from pageturner.settings import redo_threads

class Recropping:
    """Mixed into Engine."""

    # ------------------------------------------------------------ a better crop once the page has been read
    def to_tidy(self, prefix, n):
        """What the text reader needs to look for the one sheet to crop to on a page it is about to read (see ocr._tidy), or
        None if it need not."""
        m = load_meta(self.cfg["base_dir"], prefix, n)
        orig = self.original_of(n, m, prefix) if m.get("tidy") == "wait" else None
        if orig is None or m.get("how") == "sheet" or not self.to_sheet(prefix, m) or not sheets.installed(self.cfg):
            return None
        return {"original": str(orig), "geom": m["geom"], "cfg": {"deep_read_dir": self.cfg.get("deep_read_dir")}}

    def to_sheet(self, prefix, meta):
        """Whether this page may be cropped to one sheet of the open file."""
        return bool(self.cfg.get("crop_sheet")) and not meta.get("whole_file") and self.settings(prefix)["crop"] == "auto"

    @staticmethod
    def _lines(text, geom):
        """The lines of a page's text on its original photo: [(x0, y0, x1, y1)]."""
        return [(*geometry.to_original(x0, y0, geom), *geometry.to_original(x1, y1, geom)) for x0, y0, x1, y1 in text.get("slopes") or []]

    def tidy(self, prefix, n, text, sheet=None):
        """The page has been read. text: the fast reader's result; sheet: the corners to crop to, if ocr._tidy found them.
        Returns True if the page is now being cropped again (and so will be read again)."""
        m = load_meta(self.cfg["base_dir"], prefix, n)
        if m.get("tidy") != "wait":                      # changed by hand meanwhile
            return False
        lines = self._lines(text, m["geom"]) if self.cfg.get("straighten", True) and m.get("how") != "none" else []
        if sheet is None and not pd.slope(lines, m["geom"]["src"]) or self.original_of(n, m, prefix) is None:
            self._as_redetected(prefix, n, lambda: update_meta(self.cfg["base_dir"], prefix, n, tidy=None))
            return False
        if sheet is None and m.get("how") == "sheet":    # found when the edges were found again; now its lines are made level
            sheet = m["quad"]
        self.jobs.put(("__tidy__", prefix, n, m["original"], {"sheet": sheet, "lines": lines}))
        return True

    def _as_redetected(self, prefix, n, change):
        """Make a change that belongs to the last re-detect, if that is what the page still is, so that it can be undone with it."""
        after = self.redetect_undo.get(prefix, (None, {}))[1]
        mine = n in after and after[n] == self._state(prefix, n)
        change()
        if mine:
            after[n] = self._state(prefix, n)

    def may_uncrop(self, prefix, n):
        """The original photo of a page that PageTurner cropped by itself, for the text reader to look at if it finds no text on the page
        (see ocr.text_outside). None if you chose the crop, it was tried before, or two pages share the photo."""
        m = load_meta(self.cfg["base_dir"], prefix, n)
        if not m.get("cropped") or cropped_by_hand(m) or m.get("uncropped") or m.get("pages") or m.get("side"):
            return None
        return self.original_of(n, m, prefix)

    def uncrop(self, prefix, n):
        """There is text on the photo of this page but none where it was cropped, so the wrong thing was taken for the page (a bright blank
        sheet beside a dark one): use the whole photo. Returns True if that is being done (and the page will be read again)."""
        if self.may_uncrop(prefix, n) is None:           # changed by hand meanwhile
            return False
        self.jobs.put(("__uncrop__", prefix, n, load_meta(self.cfg["base_dir"], prefix, n)["original"]))
        return True

    def _do_uncrop(self, prefix, n, original):
        orig = self.may_uncrop(prefix, n)
        if orig is None or load_meta(self.cfg["base_dir"], prefix, n).get("original") != original:
            return

        def change():
            update_meta(self.cfg["base_dir"], prefix, n, uncropped=True, tidy=None)       # first: it is tried once, whatever happens
            self.process(prefix, n, orig, None, True, crop=False)
        self._as_redetected(prefix, n, change)
        self.log(prefix, n, f"{prefix}_{n:04d}.jpg", "", "RECROPPED", "", "uncropped: no text where it was cropped", "", "")
        self.info(f"{self.named(prefix, n)}: no text where it was cropped, but there is some elsewhere on the photo, so the whole photo is used. "
                  "Use Crop in Check photos to set the edges.", "check")

    def _do_tidy(self, prefix, n, original, read):
        m = load_meta(self.cfg["base_dir"], prefix, n)
        if m.get("tidy") != "wait" or m.get("original") != original:       # retaken, discarded or cropped by hand meanwhile
            return
        self._as_redetected(prefix, n, lambda: self.process(prefix, n, self.original_of(n, m, prefix), None, True, crop=True,
                                                            whole_file=m.get("whole_file"), read=read))

    def _as_it_was(self, prefix, n):
        """The page could not be cropped better: leave it as it is, and don't try for ever. What was read is not kept until a page has
        been cropped better, so it has to be read again."""
        update_meta(self.cfg["base_dir"], prefix, n, tidy=None)
        if self.on_saved:
            self.on_saved(prefix, n, page_path(self.cfg["base_dir"], prefix, n), "ok", [])

    def read_says(self, n, meta, img, text, outliner=None, prefix=None):
        """What an earlier reading of the page says about its crop (for process and analyse), or None. text: the fast reader's
        result. A page cropped to one sheet is found afresh: its text says nothing about the rest of the photo."""
        if not text or not meta.get("original") or meta.get("how") == "sheet" or meta.get("pages") or keeps_whole(meta):
            return None
        geom, prefix = geometry.from_meta(meta, (img.shape[1], img.shape[0])), prefix or self.prefix
        q = None
        if self.to_sheet(prefix, meta):
            now = self.analyse(prefix, img)["src"]                    # what it would be cropped to without this
            q = sheets.find(self.cfg, img, sheets.words_on(text["lines"], geom), now, outliner)
        return {"sheet": q, "lines": self._lines(text, geom), "again": "slopes" not in text}

    # ------------------------------------------------------------ re-detect a whole piece
    def original_of(self, n, meta=None, prefix=None):
        """The original photo of page n (of the current piece unless prefix is given), or None."""
        prefix = prefix or self.prefix
        meta = load_meta(self.cfg["base_dir"], prefix, n) if meta is None else meta
        if not meta.get("original"):
            return None
        orig = Path(meta["original"])
        if not orig.is_absolute():
            orig = Path(self.cfg["base_dir"]) / prefix / orig
        return orig if orig.exists() else None

    def redetect_candidates(self, ns, prefix=None, by_hand=False):
        """The pages that "re-detect all" would redo: those with an original photo and no hand-set corners (by_hand: those too).
        A spread is listed once, by its first page still there."""
        out, seen = [], set()
        for n in sorted(ns):
            m = load_meta(self.cfg["base_dir"], prefix or self.prefix, n)
            if (by_hand or not m.get("manual_quad")) and self.original_of(n, m, prefix) and m["original"] not in seen:
                out.append(n)
                seen.add(m["original"])
        return out

    def _state(self, prefix, n):
        """A fingerprint of a page's picture and settings, to see whether it has changed since."""
        h = hashlib.sha1()
        for f in (page_path(self.cfg["base_dir"], prefix, n), meta_path(self.cfg["base_dir"], prefix, n)):
            h.update(f.read_bytes() if f.exists() else b"-")
        return h.hexdigest()

    def redetect(self, ns, progress=None, text_of=lambda n: None, prefix=None, stop=lambda: False, more=False, by_hand=False):
        """Find the edges again on these pages (see redetect_candidates) of a piece (None: the open one), keeping notes, tags, pins,
        rotation, picture adjustments, match decisions and "kept". The old pages are copied aside so it can be undone while PageTurner is open (for a
        new go over several pieces, call forget_undo first; more: undone together with those before). text_of: what the fast reader read on a page. stop(): whether to leave the rest. by_hand: also replace what you chose by hand
        (see cropped_by_hand). Returns the pages redone."""
        prefix = prefix or self.prefix
        outliner = sheets.Outliner(self.cfg, threads=redo_threads(self.cfg)) if self.cfg.get("crop_sheet") and sheets.installed(self.cfg) else None
        folder = Path(self.cfg["base_dir"]) / prefix
        done, (keep, after) = [], more and self.redetect_undo.get(prefix) or (folder / "_redetect_undo" / f"{datetime.now():%Y%m%d_%H%M%S_%f}", {})
        self.redetect_undo[prefix] = (keep, after)                 # first: a folder not named here is cleared away (leftovers.py)
        keep.mkdir(parents=True, exist_ok=True)
        for i, n in enumerate(ns, 1):
            if stop():
                break
            m = load_meta(self.cfg["base_dir"], prefix, n)
            orig, pair = self.original_of(n, m, prefix), self._pair(n, m)
            only = self.made_from_same_photo(prefix, n, m)
            try:
                for k in only:
                    for src in (page_path(self.cfg["base_dir"], prefix, k), meta_path(self.cfg["base_dir"], prefix, k)):
                        if src.exists():
                            shutil.copy2(src, keep / src.name)
                axis = (m.get("axis") or self.cfg.get("spread_axis", "lr")) if pair else None

                def crop():
                    img = load_upright(orig)
                    was = {**m, "whole_file": False} if by_hand else m
                    read = self.read_says(n, was, img, text_of(n), outliner, prefix) if img is not None else None
                    self.process(prefix, min(pair or [n]), orig, None, True, pair or False, axis=axis,
                                 crop=False if keeps_whole(m) and not by_hand else None, only=set(only),
                                 whole_file=m.get("whole_file") and not by_hand, read=read)
                self.patiently(crop, stop=stop)
                after.update({k: self._state(prefix, k) for k in only})
                done.append(n)
                self.log(prefix, n, f"{prefix}_{n:04d}.jpg", "", "RECROPPED", "", "re-detected (whole piece)", "", "")
            except Exception as e:
                self.not_redone[(prefix, n)] = in_words(e)
                self.info(f"In {prefix}, page {n} could not be cropped again, as {in_words(e)}. It is unchanged. To try again: settings menu, "
                          "Crop and read again.", "problem")
            if progress:
                progress(i, len(ns))
        return done

    def undo_redetect(self, progress=lambda done, total: None):
        """Put back the pages as they were before the last re-detect, leaving alone any changed since (retaken,
        turned, decided on, discarded...). Returns the pages restored: [(piece, n)]."""
        back, base = [], self.cfg["base_dir"]
        k, total = 0, sum(len(after) for _keep, after in self.redetect_undo.values())
        for prefix, (keep, after) in sorted(self.redetect_undo.items()):
            changed = []
            for n, state in sorted(after.items()):
                k += 1
                progress(k, total)
                old = keep / page_path(base, prefix, n).name
                if not old.exists():
                    continue
                if self._state(prefix, n) != state:
                    changed.append(n)
                    continue
                final = page_path(base, prefix, n)
                shutil.copy2(old, final)
                sidecar = keep / f"{old.stem}.json"
                if sidecar.exists():
                    shutil.copy2(sidecar, meta_path(base, prefix, n))
                    self._backup_quiet(meta_path(base, prefix, n), prefix, "_meta")
                self._backup_quiet(final, prefix)
                back.append((prefix, n))
            if changed:
                self.info(("" if prefix == self.prefix else f"{prefix}: ") + "Left as they are, because they were changed after re-detecting: page(s) "
                          + ", ".join(map(str, changed)) + ".", "check")
        self.forget_undo()
        return back

    def forget_undo(self):
        """The last cropping cannot be undone any more: remove the copies kept for it."""
        gone, self.redetect_undo = self.redetect_undo, {}
        for keep, _after in gone.values():
            shutil.rmtree(keep, ignore_errors=True)
            try:
                keep.parent.rmdir()
            except OSError:                                        # not empty, or not there
                pass
