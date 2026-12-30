"""The controller's part for the text and what is looked for in it: corrections, highlighting, searching, the word list, the file
list and the names found."""
import threading
import time
from collections import Counter
from pathlib import Path

from pageturner import backup
from pageturner import deep_read
from pageturner import file_list
from pageturner import results
from pageturner import search
from pageturner import textfix
from pageturner import wordlist
from pageturner.notes import page_uid
from pageturner.pages import load_meta, update_meta
from pageturner.settings import safe_prefix, save_cfg


class Words:
    """Mixed into Controller."""

    # ------------------------------------------------------------------ names (see name_index.py)
    def _names_soon(self, *_):
        """Text or matches changed: look for names again once things have settled (not after every page of a batch)."""
        self.names.first = self.eng.prefix
        if not self._names_timer.isActive():
            self._names_timer.start()

    def _look_for_names(self):
        self.names.tags = self.page_tags()
        self.names.changed()

    def page_tags(self):
        """{(piece, n): [tags]} of every piece, which are listed with the names found."""
        out = {}
        for prefix in self.notes.pieces():
            for n, e in self._noted_pages(prefix):
                if e.get("tags"):
                    out[(prefix, n)] = list(e["tags"])
        return out

    def correct_names(self, changes):
        """Your corrections to the names found. Returns the changes that would undo them, or None if they were not saved."""
        try:
            before = self.names.store.corrections()
            self.names.correct(changes)
        except OSError as e:
            self._log(f"Your correction was not saved ({e}).", "check")
            return None
        return {k: before.get(k) for k in changes}

    # ------------------------------------------------------------------ word / file lists
    def load_word_list(self, path, quiet=False):
        try:
            terms, problems = wordlist.load_word_list(path)
        except Exception as e:
            self._log(f"Word list could not be read ({Path(path).name}): {e}", "problem")
            return False
        for pr in problems:
            self._log(f"Word list: {pr}", "check")
        if not terms:
            self._log("Word list not loaded. The previous list, if any, is still in use.", "check")
            return False
        self.cfg["word_list"] = str(path)
        save_cfg(self.cfg)
        c = Counter(t["strength"] for t in terms)
        self._log(f"Word list loaded: {len(terms)} terms ({c['HIT']} strong, {c['MAYBE']} weaker, {c['INFO']} page labels)." if self.own_list() else
                  f"Looking for {len(terms)} word{'s' if len(terms) != 1 else ''} on every page.", "ok")
        if self.hub.loading and self.hub.terms is None:           # starting up: the text is matched as it is loaded
            self.hub.terms = terms
            return True

        self._look_for(terms)
        return True

    def _look_for(self, terms):
        """Look on every page again, in the background, without reading them again."""
        self._wanted = terms

        def go():
            while self.hub.loading and not self._stopping:       # a list chosen while the saved text is still loading
                time.sleep(0.1)
            if self._wanted is not terms:                        # another list was chosen since
                return
            self.hub.rematch(terms, notify=lambda pg: self.ev.put({"type": "match", "prefix": pg["prefix"], "n": pg["n"], "fresh": False}))
            self.ev.put({"type": "call", "fn": self.deep_backlog})     # new possible matches: deep read their lines
        threading.Thread(target=go, daemon=True).start()

    def leave_out_again(self):
        """The setting for text the deep read seems to have made up was changed: use it on every page."""
        threading.Thread(target=self.hub.leave_out_again, daemon=True, args=(
            lambda pg: self.ev.put({"type": "match", "prefix": pg["prefix"], "n": pg["n"], "fresh": False}),)).start()

    def load_file_list(self, path, quiet=False):
        try:
            self.files = file_list.load_file_list(path)
        except Exception as e:
            self._log(f"File list could not be read: {e}", "problem")
            return False
        self.cfg["file_list"] = str(path)
        save_cfg(self.cfg)
        self.files_loaded.emit(self.files)
        if not quiet:
            self._log(f"File list loaded: {len(self.files)} records from {Path(path).name}.", "ok")
        return True

    def file_entries(self):
        """Display strings for the Piece box: '✓ 3. ABC 12/34   Title'."""
        out = []
        for it in self.files:
            done = "\u2713 " if (Path(self.cfg["base_dir"]) / safe_prefix(it["ref"])).exists() else ""
            rank = f"{int(it['rank'])}. " if it["rank"] != 9999 else ""
            out.append((f"{done}{rank}{it['ref']}   {it['title'][:50]}", it["ref"]))
        return out

    # ------------------------------------------------------------------ correcting the text (see textfix.py)
    def text_base(self, prefix, n):
        """What there is to correct on a page: {reader: (lines as read, lines as shown, indexes left out)}."""
        pg = self.hub.get(prefix, n)
        return {r: (results.as_read(pg, r)["lines"], pg[r]["lines"], tuple(pg.get("left_out", ())) if r == "deep" else ())
                for r in textfix.READERS if pg and pg.get(r) and results.as_read(pg, r)}

    def correct_text(self, prefix, n, texts, base=None):
        """Make the text of a page say this. texts: {reader: [its lines]}; base: the text_base they were typed over, in case the
        page has been read again since. What was read is kept, so it can be put back. Returns whether it was saved."""
        pg, base = self.hub.get(prefix, n), base or self.text_base(prefix, n)
        lost = pg.get("lost", {}) if pg else {}
        return self._save_fixes(prefix, n, {r: textfix.compare(*base[r][:2], texts[r], base[r][2]) + lost.get(r, []) for r in texts if r in base})

    def text_final(self, prefix, n):
        """Whether you have said that the text of a page is finished with."""
        if prefix == self.eng.prefix and n in self.pages:
            return self.pages[n]["text_final"]
        return bool(load_meta(self.cfg["base_dir"], prefix, n).get("text_final"))

    def set_text_final(self, prefix, n, on):
        """Say that a page's text is as good as it will get (or not), so that it is no longer listed as unread. What could not be
        read is still marked. Returns whether it was saved."""
        try:
            update_meta(self.cfg["base_dir"], prefix, n, text_final=bool(on))
        except OSError as e:
            self._log(f"Page {n} was not changed: {e}. Try again in a moment.", "check")
            return False
        if prefix == self.eng.prefix and n in self.pages:
            self.pages[n]["text_final"] = bool(on)
            self.page_updated.emit(n)
            if self.sel == n:
                self.selected.emit(n)
        self.text_changed.emit(prefix, n)
        return True

    def keep_guess(self, prefix, n, lines=None):
        """Lines the deep read seemed to have made up (indexes as read, or None for all of them) are right: put them back."""
        pg = self.hub.get(prefix, n)
        if pg:
            read = results.as_read(pg, "deep")["lines"]
            self._save_fixes(prefix, n, {"deep": self._fixes(prefix, n).get("deep", []) + [
                textfix.fix(read[i], [read[i]["text"]], kept=True) for i in pg.get("left_out", {}) if lines is None or i in lines]})

    def drop_lost(self, prefix, n):
        """Forget the corrections that no longer fit the text of a page."""
        pg = self.hub.get(prefix, n)
        if pg:
            self._save_fixes(prefix, n, {r: [f for f in self._fixes(prefix, n).get(r, []) if f not in lost] for r, lost in pg.get("lost", {}).items()})

    def as_it_was_read(self, prefix, n):
        """Forget every correction of a page."""
        self._save_fixes(prefix, n, {r: [] for r in textfix.READERS})

    def _page_id(self, prefix, n, create=False):
        return self.uid(n, create) if prefix == self.eng.prefix and n in self.pages else page_uid(self.cfg["base_dir"], prefix, n, create)

    def _fixes(self, prefix, n):
        return self.notes.text_fixes(prefix, self._page_id(prefix, n))

    def _save_fixes(self, prefix, n, changed, undoing=False):
        uid = self._page_id(prefix, n, create=True)
        before = dict(self.notes.text_fixes(prefix, uid)) if uid else {}
        after = {**before, **changed}
        if uid and {k: v for k, v in after.items() if v} == before:
            return True                                      # nothing has changed
        if not uid or not self.notes.set_text_fixes(prefix, uid, after):
            self._log(f"Page {n}: your corrections were NOT saved, as its files cannot be read just now. Try again in a moment.", "problem", stay=True)
            return False
        pg = self.hub.correct(prefix, n, uid)
        if prefix == self.eng.prefix and n in self.pages:
            self._apply_ocr(self.pages[n], pg)
            self.page_updated.emit(n)
        self.text_changed.emit(prefix, n)
        if not undoing:
            self.toast.emit(f"Text of page {n} corrected", lambda: self._save_fixes(prefix, n, {r: before.get(r, []) for r in textfix.READERS}, True))
        return True

    # ------------------------------------------------------------------ highlighting, search and words
    HIGHLIGHTS = ("all", "matches", "none")

    def highlight(self):
        h = self.cfg.get("highlight")
        if h not in self.HIGHLIGHTS:                      # settings from before there were three states
            h = "all" if self.cfg.get("show_text_areas", True) else "matches"
        return h

    def set_highlight(self, state):
        self.cfg["highlight"] = state
        save_cfg(self.cfg)
        self.highlight_changed.emit(state)

    def cycle_highlight(self):
        self.set_highlight(self.HIGHLIGHTS[(self.HIGHLIGHTS.index(self.highlight()) + 1) % 3])

    def find(self, query, prefix, n=None, similar=True):
        """Hits for the search box: on page (prefix, n), or on the whole piece if n is None. Covers the fast
        reader's text, the deep read and your notes and tags. similar: also words spelled a little differently."""
        with self.hub.lock:
            pages = {k: {"ocr": pg["ocr"]["lines"], "deep": (pg.get("deep") or {}).get("lines", []),
                         "parts": lambda pg=pg: deep_read.in_place(pg["ocr"], pg.get("deep"))}
                     for k, pg in self.hub.pages.items() if k[0] == prefix and n in (None, k[1])}
        for num, texts in self.note_texts(prefix).items():
            if n in (None, num):
                pages.setdefault((prefix, num), {})["notes"] = texts
        return search.find_hits(query, [(p, k, parts) for (p, k), parts in pages.items()], similar)

    def note_texts(self, prefix):
        """{page number: [note, tags, pin notes]} for searching."""
        return {n: [t for t in [e.get("note", ""), " ".join(e.get("tags", []))] + [p.get("note", "") for p in e.get("pins", [])] if t]
                for n, e in self._noted_pages(prefix)}

    def _noted_pages(self, prefix):
        """[(page number, its notes)] of any piece."""
        here = prefix == self.eng.prefix
        numbers = {u: n for n, u in self.uid_map().items()} if here else {}
        pages = [(numbers.get(uid) if here else e.get("n"), e) for uid, e in self.notes.doc(prefix)["pages"].items()]
        return [(n, e) for n, e in pages if n is not None]

    def added_texts(self, prefix):
        """{page number: [(where it is, text)]} of what you have added: "note", "tag", "pin" and "item" (its title)."""
        out = {}
        for n, e in self._noted_pages(prefix):
            out[n] = [(w, t) for w, t in [("note", e.get("note", ""))] + [("tag", t) for t in e.get("tags", [])]
                      + [("pin", p.get("note", "")) for p in e.get("pins", [])] if t.strip()]
        items = {i["start_uid"]: i["title"] for i in self.notes.items(prefix)}
        if items:
            if prefix == self.eng.prefix:
                numbers = {u: n for n, u in self.uid_map().items()}
            else:                                                # looked up once, as it means opening a file for each page
                ns = [n for p, n in self.hub.pages.copy() if p == prefix]
                key = (prefix, tuple(items), len(ns))
                if key not in self._item_starts:
                    self._item_starts[key] = {load_meta(self.cfg["base_dir"], prefix, n).get("uid"): n for n in ns}
                numbers = self._item_starts[key]
            for uid, title in items.items():
                if numbers.get(uid) is not None:
                    out.setdefault(numbers[uid], []).append(("item", title))
        return out

    def _rematch_piece(self):
        prefix = self.eng.prefix

        def go():
            self.hub.rematch_piece(prefix, notify=lambda pg: self.ev.put(
                {"type": "match", "prefix": pg["prefix"], "n": pg["n"], "fresh": False}))
        threading.Thread(target=go, daemon=True).start()
        self.words_changed.emit()

    def add_word(self, word):
        """Highlight a word on every page of this piece (without changing the word list)."""
        word = " ".join(word.split())[:80]
        if not self.eng.prefix or not wordlist.word_term(word):
            return False
        self.notes.add_word(self.eng.prefix, word)
        self._log(f'Highlighting "{word}" on this piece.', "ok")
        self._rematch_piece()
        return True

    def remove_word(self, word):
        self.notes.remove_word(self.eng.prefix, word)
        self._rematch_piece()

    def own_list(self):
        """The word list of your own that is used (a CSV file), or "" if there is none or the words were typed in."""
        now = self.cfg.get("word_list") or ""
        return "" if now and Path(now).parts[-2:] == wordlist.typed_path("").parts[-2:] else now

    def typed_words(self):
        """The words typed in to look for, if there is no list of your own; None if there is one."""
        return None if self.own_list() else wordlist.typed(self.cfg.get("word_list") or wordlist.typed_path(self.cfg["base_dir"]))

    def look_for(self, words):
        """Look for these words, typed in, on every page. With a list of your own (a CSV file) they are added to it. Returns whether they are saved."""
        words = list(dict.fromkeys(w for w in (" ".join(w.split())[:80] for w in words) if w and wordlist.word_term(w)))
        before = self.typed_words()
        if before is None:
            return all([self.save_word_to_list(w) for w in words])
        path = wordlist.typed_path(self.cfg["base_dir"])
        if words == before and (not words or self.hub.terms and Path(self.cfg.get("word_list") or "") == path):
            return True
        if (now := self.cfg.get("word_list")) and Path(now) != path:      # another save folder: keep the words already there too
            words = list(dict.fromkeys([*words, *wordlist.typed(path)]))
        try:
            wordlist.save_typed(path, words)
        except OSError as e:
            self._log(f"The words to look for could not be saved ({e}). Try again in a moment.", "problem", stay=True)
            return False
        if wrong := backup.copy_soon(self.cfg, path):
            self._log(f"The words to look for are saved, but not copied to the backup ({wrong}).", "check")
        if words:
            return self.load_word_list(path, quiet=True)
        self.cfg["word_list"] = ""                          # none left: nothing is looked for
        save_cfg(self.cfg)
        self._look_for([])
        return True

    def save_word_to_list(self, word):
        """Add a word to the CSV word list for good."""
        word = " ".join(word.split())[:80]
        path = self.own_list()
        if not path:
            before = self.typed_words()
            if word.lower() in (w.lower() for w in before):
                self._log(f"\u201c{word}\u201d is already one of the words to look for.", "info")
                return True
            return self.look_for([*before, word])
        if not Path(path).exists():
            self._log(f"Your word list {Path(path).name} is not where it was, so \u201c{word}\u201d was not added. Choose it again in Settings, "
                      "Word list and file list.", "check")
            return False
        try:
            added = wordlist.append_term(path, word)
        except PermissionError:
            self._log(f"{Path(path).name} is open in another program (Excel?). Close it and try again.", "problem")
            return False
        except (OSError, ValueError, UnicodeError) as e:
            self._log(f"The word list could not be changed: {e}", "problem")
            return False
        self._log(f'"{word}" {"added to" if added else "is already in"} {Path(path).name}.', "ok")
        self.load_word_list(path, quiet=True)
        return True
