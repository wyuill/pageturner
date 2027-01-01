"""The controller's part for the pages of the open piece: loading them, how each is shown (colour, warnings, which way up), and
going from one to the next."""
import csv
from pathlib import Path

from pageturner.page_rules import FAILED_CODES, advice_for, page_level, piece_rules
from pageturner.pages import file_no, half, load_meta, page_no, page_path
from pageturner.settings import safe_prefix
from pageturner.ui.two_pages import WARNING


class Pages:
    """Mixed into Controller."""

    def _listed(self, prefix):
        """A piece in the file list, however its reference is spelt there."""
        return next((it for it in self.files if safe_prefix(it["ref"]).lower() == prefix.lower()), None)

    def _blank(self, n):
        return {"n": n, "path": str(page_path(self.cfg["base_dir"], self.eng.prefix, n)), "original": None,
                "level": "ok", "codes": [], "advice": "", "notes": "", "approved": False, "rotation": "none",
                "rotation_set": False, "adjust": None, "ocr_status": None, "summary": "", "readable": None, "cropped": False,
                "quad": None, "how": None, "mtime": 0, "sharpness": None, "raw_codes": [], "uid": None, "colour": None,
                "suggest": None, "two": None, "one_page": False, "auto_split": False, "halves": False, "old_crop": False,
                "text_final": False}

    def _from_record(self, p, m):
        """What a page's record says about two pages in one photo, and whether its crop was made by an older version."""
        p["one_page"], p["auto_split"], p["halves"] = bool(m.get("one_page")), bool(m.get("auto_split")), bool(m.get("pages"))
        p["old_crop"] = self.crop_outdated(m)
        p["text_final"] = bool(m.get("text_final"))

    def _load_pages(self):
        """Build page states from the files on disk, their sidecars and (for older pages) the capture log."""
        prefix = self.eng.prefix
        self.pages, self.sel, self.problem, self.recent_check = {}, 0, 0, 0
        folder = Path(self.cfg["base_dir"]) / prefix
        if not prefix or not folder.exists():
            self.eng.restore_flags({})
            return
        logged = {}
        log_csv = Path(self.cfg["base_dir"]) / "capture_log.csv"
        if log_csv.exists():
            try:
                with open(log_csv, encoding="utf-8") as f:
                    for row in csv.DictReader(f):
                        if row.get("prefix") == prefix and (n := page_no(row.get("number"))) is not None:
                            logged[n] = (row.get("verdict", "OK"), row.get("notes", ""))
            except Exception:
                pass
        flags = {}
        for f in folder.iterdir():
            n = file_no(prefix, f.name)
            if n is None:
                continue
            p = self._blank(n)
            p["path"], p["mtime"] = str(f), f.stat().st_mtime
            m = load_meta(self.cfg["base_dir"], prefix, n)
            if m:
                p["raw_codes"] = list(m.get("codes") or [])
                p["uid"], p["colour"] = m.get("uid"), m.get("colour")
                p["approved"] = bool(m.get("approved"))
                p["rotation"] = m.get("rotation", "none")
                p["rotation_set"] = bool(m.get("rotation_set"))
                p["adjust"] = m.get("adjust")
                p["cropped"], p["quad"], p["how"] = bool(m.get("cropped")), m.get("quad"), m.get("how")
                self._from_record(p, m)
                if "covered" in p["raw_codes"] and not m.get("geom"):   # 0.1 used this for any odd outline
                    p["raw_codes"] = ["uneven" if c == "covered" else c for c in p["raw_codes"]]
                p["sharpness"] = m.get("sharpness")
                if m.get("original"):
                    o = Path(m["original"])
                    p["original"] = str(o if o.is_absolute() else folder / o)
            else:
                verdict, notes = logged.get(n, ("OK", ""))
                if verdict in ("RETAKE", "ERROR", "PULL_FAILED"):
                    p["raw_codes"], p["notes"] = ["processing"] if not notes else ["legacy"], notes
                elif verdict == "APPROVED":
                    p["approved"] = True
            if logged.get(n, ("",))[0] == "APPROVED":
                p["approved"] = True
            self._derive(p)
            if p["level"] != "ok":
                flags[n] = {"level": p["level"], "codes": p["codes"], "advice": p["advice"], "notes": p["notes"]}
            self.pages[n] = p
            self._apply_ocr(p, self.hub.get(prefix, n))
        for s in self.eng.stuck(prefix):                 # taken, but still only on the phone: shown as red, not forgotten
            p = self.pages.setdefault(s.n, self._blank(s.n))
            p["raw_codes"] = [c for c in p["raw_codes"] if c not in FAILED_CODES] + ["file_failed" if s.source else "copy_failed"]
            p["notes"], p["approved"] = s.error or "PageTurner was closed before the photo had been copied", False
            self._derive(p)
            flags[s.n] = {"level": p["level"], "codes": p["codes"], "advice": p["advice"], "notes": p["notes"]}
            self.problem = self.problem or s.n
        self.eng.restore_flags(flags)
        for n in self.pages:
            self._suggest_cover(n)
        if self.pages:
            self.sel = self.problem or max(self.pages)

    def _derive(self, p):
        """Level + advice from codes (approved pages are always 'ok'). The piece's settings decide which of the
        page's warnings count."""
        p["codes"] = piece_rules(p["raw_codes"] + ([WARNING] if p.get("two") else []), self.eng.settings())
        if p["approved"]:
            p["level"], p["advice"] = "ok", ""
            return
        if "legacy" in p["codes"]:
            p["level"], p["advice"] = "problem", p["notes"].split(";")[0].strip().capitalize() or "Flagged for retake"
            return
        p["level"] = page_level(p["codes"])
        p["advice"] = advice_for(p["codes"], self.eng.rot())

    def _apply_ocr(self, p, pg):
        if not pg:
            return
        m, o = pg["match"], pg["ocr"]
        # results from before the % read measure was improved (no "rv") are re-read in the background; until then
        # their old figure is not used to flag pages
        p["ocr_status"], p["summary"], p["readable"] = m["status"], m["summary"], o.get("readable") if o.get("rv") else None
        dm = pg.get("deep_match")
        if dm and dm["status"] in ("HIT", "MAYBE"):           # the deep read can find what the fast reader missed
            if dm["status"] == "HIT" or p["ocr_status"] not in ("HIT",):
                p["ocr_status"] = "HIT" if "HIT" in (dm["status"], m["status"]) else "MAYBE"
            p["summary"] = ", ".join(dict.fromkeys([t for t in (m["summary"] + ", " + dm["summary"]).split(", ") if t]))
        if not p["rotation_set"]:
            p["rotation"] = o.get("rotation", "none")
        self._note_two(p, pg)

    # ------------------------------------------------------------------ derived views
    def issues(self):
        """Page numbers to retake (red) and to check (amber), in page order."""
        red = sorted(n for n, p in self.pages.items() if p["level"] == "problem")
        amber = sorted(n for n, p in self.pages.items() if self.tile_level(p) == "check")
        return red, amber

    def hard_to_read(self, p):
        if p.get("suggest") or self.item_at(p["n"]):        # a cover with little to read is not a bad page
            return False
        return p["readable"] is not None and p["readable"] < float(self.cfg.get("min_readable", 0.5))

    def unread(self, p):
        """Much of its text could not be read, and you have not said that its text is finished with."""
        return not p["text_final"] and self.hard_to_read(p)

    def tile_level(self, p):
        if p["level"] in ("problem", "check"):
            return p["level"]
        if not p["approved"] and self.unread(p):
            return "check"
        if not p["approved"] and p["ocr_status"] == "MAYBE":
            return "maybe"            # possible match: yellow, worth a look but nothing to fix
        if p["ocr_status"] == "HIT":
            return "hit"
        return "ok"

    def tile_reason(self, p):
        """The short reason shown in a coloured bar over a strip thumbnail ('' when there is none)."""
        lv, c = self.tile_level(p), p["codes"]
        if lv == "problem":
            return "Cut off" if any(x.startswith("cut_") for x in c) else "Covered" if "covered" in c else "Retake"
        if lv == "check":
            return "Two pages?" if WARNING in c else "Blurry" if "blurry" in c else "Duplicate?" if "duplicate" in c else \
                   "No edges" if "not_found" in c else "At edge" if any(x.startswith("edge_") for x in c) else \
                   "Ragged" if "uneven" in c else "Hard to read"
        if lv == "maybe":
            return "Maybe match"
        if lv == "hit":
            return "Match"
        if any(x.startswith("edge_") for x in c):
            return "At edge"
        return ""

    def tile_caption(self, p):
        return f"Page {p['n']}"

    def page(self, n):
        return self.pages.get(n)

    def display_rotation(self, n):
        p = self.pages.get(n)
        return p["rotation"] if p else "none"

    def ocr_page(self, n):
        return self.hub.get(self.eng.prefix, n)

    def page_ref(self, prefix, n):
        """Where any saved page (of any piece) is and how it is turned: {prefix, n, path, rotation, mtime, state}.
        state is the page dict for pages of the current piece, else None."""
        if prefix == self.eng.prefix and n in self.pages:
            p = self.pages[n]
            return {"prefix": prefix, "n": n, "path": p["path"], "rotation": p["rotation"], "mtime": p["mtime"],
                    "adjust": p.get("adjust"), "state": p}
        pg = self.hub.get(prefix, n)
        path = Path(self.cfg["base_dir"]) / prefix / pg["file"] if pg else page_path(self.cfg["base_dir"], prefix, n)
        m = load_meta(self.cfg["base_dir"], prefix, n)
        rot = m.get("rotation", "none") if m.get("rotation_set") or not pg else pg["ocr"].get("rotation", "none")
        try:
            mtime = Path(path).stat().st_mtime
        except OSError:
            mtime = 0
        return {"prefix": prefix, "n": n, "path": str(path), "rotation": rot, "mtime": mtime, "adjust": m.get("adjust"),
                "state": None}

    def _on_page(self, e):
        if e["prefix"] != self.eng.prefix:
            if e["path"]:                             # its picture is new: its text is read again
                self.hub.discard(e["prefix"], e["n"])
                self.deep.cancel(e["prefix"], e["n"])
                self.deep_tried.discard((e["prefix"], e["n"]))
            return
        n = e["n"]
        p = self.pages.get(n) or self._blank(n)
        if e["path"]:
            p["path"] = e["path"]
            try:
                p["mtime"] = Path(e["path"]).stat().st_mtime
            except OSError:
                pass
        if e.get("original"):
            p["original"] = e["original"]
        p.update(raw_codes=list(e.get("raw_codes", e["codes"])), notes=e["notes"], ocr_status=None, summary="",
                 readable=None, suggest=None, two=None)
        m = load_meta(self.cfg["base_dir"], self.eng.prefix, n)
        p["rotation"], p["rotation_set"] = m.get("rotation", "none"), bool(m.get("rotation_set"))
        p["adjust"] = m.get("adjust")
        self.crop_wanted.pop(n, None)
        p["cropped"], p["quad"], p["sharpness"] = bool(m.get("cropped")), m.get("quad"), m.get("sharpness")
        p["how"] = m.get("how")
        self._from_record(p, m)
        self.to_split.discard(n)
        p["uid"], p["colour"] = m.get("uid"), m.get("colour")
        p["approved"] = bool(m.get("approved")) and not set(p["raw_codes"]) & set(FAILED_CODES)
        self._derive(p)
        self.pages[n] = p
        self.hub.discard(self.eng.prefix, n)
        self.deep.cancel(self.eng.prefix, n)
        if e.get("tidied"):                          # the page was there already: only its crop is better now
            if self.problem == n and p["level"] != "problem":
                self.problem = 0
            if self.recent_check == n and p["level"] == "ok":
                self.recent_check = 0
            self.page_updated.emit(n)
            if self.sel == n:
                self.selected.emit(n)
            return
        if p["level"] == "problem":
            self.problem = n
            self._log(f"Page {n}: {p['advice']}", "problem")
            self._chime("problem")
        elif self.problem == n:
            self.problem = 0
        if p["level"] == "check":
            self.recent_check = n
            self._log(f"Page {n}: {p['advice']}", "check")
        else:
            if p["level"] == "ok":
                self._log(f"Page {n} saved.", "ok")
            if self.recent_check and self.recent_check != n:
                self.recent_check = 0
        if self.follow_latest or not self.sel or self.sel == n:
            self.sel = n
            self.page_updated.emit(n)
            self.selected.emit(n)
        else:                           # someone is looking closely at another page: don't pull them away
            self.missed_latest = True
            self.page_updated.emit(n)

    def select(self, n):
        """Show page n. (A page noted down as 3 may be 3_1 by now, and the other way round.)"""
        n = next((k for k in (n, half(n, 1), half(n, 2), int(n)) if k in self.pages), n)
        if n in self.pages:
            self.sel = n
            self.selected.emit(n)

    def step_page(self, delta):
        if not self.pages:
            return
        ns = sorted(self.pages)
        i = ns.index(self.sel) if self.sel in ns else len(ns) - 1
        self.select(ns[max(0, min(len(ns) - 1, i + delta))])

    def beside(self, n):
        """The pages just after and before page n."""
        ns = sorted(self.pages)
        i = ns.index(n) if n in self.pages else len(ns)
        return [*ns[i + 1:i + 2], *ns[max(0, i - 1):i]]

    def next_issue(self, kind=None):
        red, amber = self.issues()
        found = sorted(n for n, p in self.pages.items() if p["ocr_status"] == "HIT")
        maybe = sorted(n for n, p in self.pages.items() if self.tile_level(p) == "maybe")
        pool = {"problem": red, "check": amber, "hit": found, "maybe": maybe}.get(kind) if kind else sorted(red + amber)
        if not pool:
            self._log("No pages need attention.", "ok")
            return
        nxt = next((n for n in pool if n > self.sel), pool[0])
        self.select(nxt)
