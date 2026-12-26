"""Analysis > Translation: a page's text beside its English translation."""
import html
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSplitter

import language_models as lm
import secret
import translate as tr
from settings import save_cfg
from ui import icons, theme
from ui.workspaces.analysis import _Tab
from ui.workspaces.names_tabs import InstallBar


HERE = "this computer (OPUS-MT)"


class TranslationTab(_Tab):
    done = Signal(object, str)               # (piece, page), what went wrong ("" = fine)
    step = Signal(int, int)

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.install = InstallBar(ctl, list(tr.LOCAL), "Download French and German to English. They run on this computer, so nothing you "
                                  "translate with them leaves it.")
        self.lay.insertWidget(0, self.install)
        ctl.models_changed.connect(lambda _e: self._buttons())
        self.foreign = QCheckBox("Only pages not in English")
        self.foreign.setChecked(True)
        self.foreign.setToolTip("Hide pages that are in English, or have too little text to tell")
        self.foreign.toggled.connect(lambda _b: self.refresh())
        self.language = QComboBox()
        self.language.addItem("Language: detect", "")
        for k in tr.LOCAL:
            self.language.addItem(tr.LANGUAGES[k], k)
        self.language.setToolTip("The language of the page, if it is not recognised")
        self.language.currentIndexChanged.connect(lambda _i: self._buttons())
        self.local = QPushButton("Translate on this computer")
        self.local.setObjectName("primary")
        self.local.setIcon(icons.icon("sync", theme.ON_PRIMARY))
        self.local.clicked.connect(self._local)
        self.online = QPushButton("Send to DeepL\u2026")
        self.online.setToolTip("Any language DeepL knows. The text of this page is sent to DeepL over the internet, with your own key.")
        self.online.clicked.connect(self._online)
        self.top.addWidget(self.foreign)
        self.top.addStretch()
        for w in (self.language, self.local, self.online):
            self.top.addWidget(w)
        self.pages = QListWidget()
        self.pages.currentItemChanged.connect(lambda *_: self._show())
        self.lay.removeWidget(self.list)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.pages)
        split.addWidget(self.list)
        split.setSizes([230, 900])
        split.setStretchFactor(1, 1)
        self.lay.addWidget(split, 1)
        self.busy, self.current, self.models = False, None, {}
        self.languages = {}                  # text -> language, so each page is only looked at once
        self.done.connect(self._done)
        self.step.connect(self._stepped)

    def _stepped(self, i, n):
        self.info.setText(f"Translating: {i} of {n} sentences\u2026")
        if self.ctl.translating:
            self.ctl.translating = (self.ctl.translating[0], i, n)

    def _detect(self, pg):
        text = " ".join(l["text"] for l in pg["ocr"]["lines"])
        if text not in self.languages:
            self.languages[text] = tr.detect(text)
        return self.languages[text]

    def refresh(self):
        super().refresh()
        prefix = self.ctl.eng.prefix
        found = sorted(self.ctl.hub.for_prefix(prefix).items()) if prefix else []
        self.pages.blockSignals(True)
        self.pages.clear()
        for n, pg in found:
            lang = self._detect(pg)
            have = tr.saved(self.ctl.cfg, prefix, pg)
            if self.foreign.isChecked() and lang in ("en", "") and not have:
                continue
            it = QListWidgetItem(f"Page {n} \u00b7 {tr.LANGUAGES.get(lang, 'language not clear')}" + ("" if not have else f" \u00b7 {have['left']} changed" if have["left"] else " \u00b7 \u2713 translated"))
            it.setData(Qt.ItemDataRole.UserRole, (prefix, n))
            self.pages.addItem(it)
            if (prefix, n) == self.current:
                self.pages.setCurrentItem(it)
        if self.pages.count() and self.pages.currentRow() < 0:
            self.pages.setCurrentRow(0)
        self.pages.blockSignals(False)
        self._show()

    def _page(self):
        it = self.pages.currentItem()
        key = it.data(Qt.ItemDataRole.UserRole) if it else None
        return key, self.ctl.hub.get(*key) if key else None

    def _show(self):
        key, pg = self._page()
        self.current = key or self.current
        self.start_rows()
        if key:
            self.keys = [key]
            self.add_link(key)
        self._buttons()
        if not pg:
            self.list.set_rows("")
            if not self.busy:
                self.info.setText("No pages of this piece are in another language. Untick \u201cOnly pages not in English\u201d to choose any page."
                                  if self.foreign.isChecked() else "No pages of this piece have been read yet.")
            return
        have = tr.saved(self.ctl.cfg, key[0], pg)
        paras = have["paragraphs"] if have else [[[s, ""] for s in p] for p in tr.segments(pg["ocr"]["lines"])]
        cell = "width='50%' valign=top style='padding:4px 10px 8px 0'"
        new = f"<span style='color:{theme.MUTED}'>[changed since]</span>" if have else ""
        body = "".join(f"<tr><td {cell}>{html.escape(' '.join(s for s, _e in p))}</td><td {cell}>{' '.join(html.escape(e) or new for _s, e in p)}</td></tr>"
                       for p in paras)
        copy = ""
        if have:                                             # a second thing to copy
            self.add_link(key, text=lambda: "\n\n".join(" ".join(e or f"[not translated: {s}]" for s, e in p) for p in paras))
            copy = " &nbsp;&nbsp; <a href='copy:1' style='text-decoration:none'>Copy translation</a>"
        self.list.set_rows(f"<p><a href='open:0' style='text-decoration:none'><b>Page {key[1]}</b>: open the photo</a> &nbsp;&nbsp; "
                           f"<a href='copy:0' style='text-decoration:none'>Copy text</a>{copy} &nbsp;&nbsp; <a href='tag:0' style='text-decoration:none'>"
                           "Tag\u2026</a> &nbsp;&nbsp; <a href='cite:0' style='text-decoration:none'>Cite</a></p>"
                           f"<table width='100%'><tr><td {cell}><b>As read</b></td><td {cell}><b>English</b></td></tr>{body}</table>")
        if not self.busy:
            changed = f" The text has changed since: translate again to do the {have['left']} that are new." if have and have["left"] else ""
            self.info.setText(f"Translated by {have['by']}.{changed} A machine translation of text that may be misread: check anything you rely on."
                              if have else "Not translated yet.")

    def _source(self, pg):
        return self.language.currentData() or self._detect(pg)

    def _buttons(self):
        _key, pg = self._page()
        lang = self._source(pg) if pg else ""
        ready = lang in tr.LOCAL and lm.path(self.ctl.cfg, lang) is not None
        self.local.setEnabled(bool(pg) and ready and not self.busy)
        self.local.setToolTip("Nothing leaves this computer" if ready or not pg else
                              "Download the French and German models first" if lang in tr.LOCAL else
                              "Only French and German can be translated on this computer. Choose one if the page is in it.")
        self.online.setEnabled(bool(pg) and not self.busy)

    # ------------------------------------------------------------ translating
    def _start(self, work):
        """work(page) -> (by, language, paragraphs), in the background."""
        key, pg = self._page()
        if not pg or self.busy:
            return
        self.busy = True
        self.ctl.translating = (key[1], 0, 0)               # for the signs at the top of the window
        self._buttons()
        self.info.setText("Translating\u2026")

        def go():
            error = ""
            try:
                by, language, paragraphs = work(pg)
                tr.save(self.ctl.cfg, key[0], pg, by, language, paragraphs)
            except Exception as e:
                error = str(e) or type(e).__name__
            try:
                self.done.emit(key, error)
            except RuntimeError:                             # the window was closed meanwhile
                pass
        threading.Thread(target=go, daemon=True).start()

    def _done(self, _key, error):
        self.busy, self.ctl.translating = False, None
        self.refresh()
        if error:
            self.info.setText(f"Not translated: {error}")

    def _local(self):
        key, pg = self._page()
        lang = self._source(pg) if pg else ""
        folder = lm.path(self.ctl.cfg, lang) if lang in tr.LOCAL else None
        if not folder:
            return

        def work(pg):
            if lang not in self.models:
                self.models = {lang: tr.LocalTranslator(folder)}     # one at a time: each takes some memory
            done = tr.known(tr.saved(self.ctl.cfg, key[0], pg), HERE, lang)
            total, i = sum(s not in done for p in tr.segments(pg["ocr"]["lines"]) for s in p), 0

            def one(s):
                nonlocal i
                if s in done:
                    return done[s]
                i += 1
                self.step.emit(i, total)
                return self.models[lang].translate(s)
            return HERE, lang, tr.translate_page(pg, one)
        self._start(work)

    def _online(self):
        key, where = secret.load("deepl"), self._page()[0]
        if not key:
            QMessageBox.information(self, "DeepL", "Add your DeepL key first, in Settings, Entities and translation.\n\nA free key (DeepL API Free) "
                                    "comes with an account at deepl.com and has a monthly allowance.")
            return
        if not self.ctl.cfg.get("deepl_agreed"):
            ok = QMessageBox.question(self, "Send this page to DeepL?", "The text of this page will be sent to DeepL over the internet. "
                                      "With a free key, DeepL may keep the text and use it to improve its service.\n\nOnly the page you choose is "
                                      "sent, each time you press the button. You will not be asked again.\n\nSend it?")
            if ok != QMessageBox.StandardButton.Yes:
                return
            self.ctl.cfg["deepl_agreed"] = True
            save_cfg(self.ctl.cfg)

        def work(pg):
            paras, have = tr.segments(pg["ocr"]["lines"]), tr.saved(self.ctl.cfg, where[0], pg)
            done = tr.known(have, "DeepL")
            new = list(dict.fromkeys(s for p in paras for s in p if s not in done))         # only what it has not seen is sent
            english, found = tr.deepl(new, key)
            done.update(zip(new, english))
            return "DeepL", found or (have or {}).get("language", ""), [[[s, done[s]] for s in p] for p in paras]
        self._start(work)
