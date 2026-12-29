"""The controller's part for translating pages into English: the one you ask for (Review, or Analysis > Translation) or, if you choose
so in Settings, the French and German ones by themselves when they have been read. Only what you ask for is ever sent to DeepL."""
import threading
import time

from pageturner import language_models as lm
from pageturner import translate as tr

HERE = "this computer (OPUS-MT)"


class Stopped(Exception):
    pass


class Translating:
    """Mixed into Controller."""

    def _translate_start(self):
        self.translating = None          # ("piece, page 3", sentences done, sentences) while a page is being translated
        self.by_itself = False           # nobody asked for that one
        self._translate_asked = None     # what you asked for meanwhile
        self._translate_halt = False
        self._translate_thread = None
        self._translators = {}           # one at a time: each takes some memory
        self._languages = {}             # text -> language, so that each page is only looked at once
        self._looked_at = {}             # (piece, page) -> its text when it was looked at for translating by itself
        self._translate_end.connect(self._translate_done)
        self._translate_step.connect(self._translate_stepped)

    def language_of(self, pg):
        text = tr.shown_text(pg)
        if text not in self._languages:
            self._languages[text] = tr.detect(text)
        return self._languages[text]

    @property
    def translate_busy(self):
        """A page you asked for is being translated."""
        return bool(self._translate_asked or self.translating and not self.by_itself)

    def translate(self, key, language="", deepl_key="", by_itself=False):
        """Translate a page in the background: on this computer, or by DeepL if its key is given. Returns whether it will be."""
        pg = self.hub.get(*key)
        if not pg or self.translate_busy:
            return False
        if self.translating:                                 # yours goes first
            self._translate_asked, self._translate_halt = (key, language, deepl_key), True
            self.translate_step.emit()
            return True
        language = language or self.language_of(pg)
        self.translating, self.by_itself, self._translate_halt = (f"{key[0]}, page {key[1]}", 0, 0), by_itself, False

        def go():
            error = ""
            try:
                by, lang, paragraphs = self._by_deepl(key, pg, deepl_key) if deepl_key else self._on_this_computer(key, pg, language, by_itself)
                with self.numbers_lock:                      # not if the page has been read again or got another number meanwhile
                    now = self.hub.get(*key)
                    if not now or not tr.same_text(now, pg):
                        raise ValueError("the text of the page changed meanwhile. Try again")
                    tr.save(self.cfg, key[0], pg, by, lang, paragraphs)
            except Stopped:
                error = "stopped"
            except Exception as e:
                error = str(e) or type(e).__name__
            try:
                self._translate_end.emit(key, error)
            except RuntimeError:                             # the window was closed meanwhile
                pass
        self._translate_thread = threading.Thread(target=go, daemon=True, name="translate")
        self._translate_thread.start()
        self.translate_step.emit()
        return True

    def _on_this_computer(self, key, pg, language, by_itself):       # its own thread
        folder = lm.path(self.cfg, language) if language in tr.LOCAL else None
        if not folder:
            raise ValueError("it is not in a language that can be translated on this computer")
        done = tr.known(tr.saved(self.cfg, key[0], pg), HERE, language)
        total, i = sum(s not in done for p in tr.segments(pg) for s in p), 0
        threads = 1 if by_itself else 0                      # by itself it must not get in the way
        if (language, threads) not in self._translators:
            self._translators = {}
            self._translators = {(language, threads): tr.LocalTranslator(folder, threads)}
        translator = self._translators[language, threads]

        def one(s):
            nonlocal i
            if s in done:
                return done[s]
            if self._stopping or self._translate_halt:
                raise Stopped
            i += 1
            self._translate_step.emit(i, total)
            return translator.translate(s)
        return HERE, language, tr.translate_page(pg, one)

    def _by_deepl(self, key, pg, deepl_key):                         # its own thread
        paras, have = tr.segments(pg), tr.saved(self.cfg, key[0], pg)
        done = tr.known(have, "DeepL")
        new = list(dict.fromkeys(s for p in paras for s in p if s not in done))         # only what it has not seen is sent
        english, found = tr.deepl(new, deepl_key)
        done.update(zip(new, english))
        return "DeepL", found or (have or {}).get("language", ""), [[[s, done[s]] for s in p] for p in paras]

    def _translate_stepped(self, i, n):
        if self.translating:
            self.translating = (self.translating[0], i, n)
            self.translate_step.emit()

    def _translate_done(self, key, error):
        by_itself, asked = self.by_itself, self._translate_asked
        self.translating, self.by_itself, self._translate_asked = None, False, None
        if error == "stopped":
            self._looked_at.pop(key, None)                   # it is done later
        elif error and by_itself:
            self._log(f"In {key[0]}, page {key[1]}: not translated ({error}).", "check")
        self.translated.emit(key, "" if error == "stopped" else error)
        if asked:
            self.translate(*asked)

    # ------------------------------------------------------------ by themselves
    def translate_next(self):
        """Every second: the next French or German page that is not translated yet, the open piece's first, if nothing more urgent is
        going on. A page waiting for the deep read waits for that, as it may read better."""
        if self.cfg.get("translate") != "auto":
            return
        if self.translating or self._stopping or not self._deep_can_run():
            return
        with self.hub.lock:
            pages = [(k, pg) for k, pg in self.hub.pages.items() if pg["ocr"].get("rv")]
        todo = []
        for k, pg in pages:
            was = self._looked_at.get(k)
            if not was or was[0] is not pg["ocr"] or was[1] is not pg.get("deep"):
                todo.append((k, pg))
        if not todo:
            self._translators = {}                           # its memory is better used by others
            return
        here = [lang for lang in tr.LOCAL if lm.path(self.cfg, lang)]
        deep, until = self.deep.pending() and not self.deep_state(), time.time() + .03
        for k, pg in sorted(todo, key=lambda t: (t[0][0] != self.eng.prefix, t[0])) if here else ():
            if time.time() > until:                          # the window is waiting: the rest next time
                return
            if deep and (self.not_deep_read(pg) or self.deep.waiting(*k)):
                continue
            lang = self.language_of(pg)
            if lang in tr.LOCAL and lang not in here:
                continue
            self._looked_at[k] = pg["ocr"], pg.get("deep")   # once: a page that cannot be translated is not tried for ever
            have = tr.saved(self.cfg, k[0], pg) if lang in tr.LOCAL else None
            if lang in tr.LOCAL and (not have or have["left"] and have["by"] == HERE) and tr.segments(pg):
                self.translate(k, lang, by_itself=True)
                return
