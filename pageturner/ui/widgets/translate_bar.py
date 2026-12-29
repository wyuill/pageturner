"""What a page can be translated with: its language, and the buttons for this computer and for DeepL. In Review it comes with the
English of the page shown (TranslationPanel); Analysis > Translation has the two languages side by side."""
import html

from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSizePolicy, QTextBrowser, QVBoxLayout, QWidget

from pageturner import language_models as lm
from pageturner import secret
from pageturner import translate as tr
from pageturner.settings import save_cfg
from pageturner.ui import icons, theme
from pageturner.ui.widgets.common import small


class TranslateBar(QWidget):
    def __init__(self, ctl, narrow=False, parent=None):
        super().__init__(parent)
        self.ctl, self.key = ctl, None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.language = QComboBox()
        self.language.addItem("Detect" if narrow else "Language: detect", "")
        for k in tr.LOCAL:
            self.language.addItem(tr.LANGUAGES[k], k)
        self.language.setToolTip("The language of the page, if it is not recognised")
        self.language.currentIndexChanged.connect(lambda _i: self.refresh())
        self.local = QPushButton("Translate" if narrow else "Translate on this computer")
        self.local.setIcon(icons.icon("translate") if narrow else icons.icon("sync", theme.ON_PRIMARY))
        self.local.clicked.connect(lambda: self.ctl.translate(self.key, self.language.currentData()))
        self.online = QPushButton("DeepL\u2026" if narrow else "Send to DeepL\u2026")
        self.online.setToolTip("Any language DeepL knows. The text of this page is sent to DeepL over the internet, with your own key.")
        self.online.setAccessibleName("Send to DeepL")
        self.online.clicked.connect(self._online)
        for w in (self.language, self.local, self.online):
            lay.addWidget(w)
        if narrow:
            self.language.setStyleSheet("QComboBox { min-height: 20px; max-height: 20px; padding: 3px 34px 3px 8px; }"
                                        "QComboBox:focus, QComboBox:on { padding: 2px 33px 2px 7px; }")
            small(self.local, 9)
            small(self.online, 9)
            lay.addStretch()
        else:
            self.local.setObjectName("primary")
        ctl.models_changed.connect(lambda _e: self.refresh())
        ctl.translate_step.connect(self.refresh)

    def show_page(self, key):
        """key: (piece, page), or None."""
        self.key = key
        self.refresh()

    def source(self):
        """The language of the page: as chosen, or as recognised."""
        pg = self.ctl.hub.get(*self.key) if self.key else None
        return (self.language.currentData() or self.ctl.language_of(pg)) if pg else ""

    def refresh(self):
        pg, busy = self.ctl.hub.get(*self.key) if self.key else None, self.ctl.translate_busy
        lang = self.source()
        ready = lang in tr.LOCAL and lm.path(self.ctl.cfg, lang) is not None
        self.local.setEnabled(bool(pg) and ready and not busy)
        self.local.setToolTip("Translate this page into English on this computer. Nothing leaves it." if ready or not pg else
                              "Download the French and German models first" if lang in tr.LOCAL else
                              "Only French and German can be translated on this computer. Choose one if the page is in it.")
        self.online.setEnabled(bool(pg) and not busy)

    def _online(self):
        key, where = secret.load("deepl"), self.key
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
        self.ctl.translate(where, deepl_key=key)


def progress(ctl):
    t = ctl.translating
    return f"Translating: {t[1]} of {t[2]} sentences\u2026" if t and t[2] and not ctl.by_itself else "Translating\u2026"


def said(have):
    """What to know about a translation."""
    if not have:
        return "Not translated yet."
    changed = f" The text has changed since: translate again to do the {have['left']} that are new." if have["left"] else ""
    return f"Translated by {have['by']}.{changed} A machine translation of text that may be misread: check anything you rely on."


def install_bar(ctl):
    """The offer to download French and German, there while they are not."""
    from pageturner.ui.workspaces.names_tabs import InstallBar
    return InstallBar(ctl, list(tr.LOCAL), "Download French and German to English. They run on this computer, so nothing you translate with them leaves it.")


class TranslationPanel(QWidget):
    """The "Translation" tab beside "Page text" in Review: the English of the page shown, and the buttons to make it."""

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl, self.key, self.have, self.error, self._body, self.on_have = ctl, None, None, "", None, lambda _have: None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 6, 4, 4)
        lay.setSpacing(6)
        self.install = install_bar(ctl)
        lay.addWidget(self.install)
        self.bar = TranslateBar(ctl, narrow=True)
        lay.addWidget(self.bar)
        self.info = QLabel()
        self.info.setObjectName("info")
        self.info.setWordWrap(True)
        lay.addWidget(self.info)
        self.text = QTextBrowser()
        self.text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay.addWidget(self.text, 1)
        lay.addStretch()
        self.bar.language.currentIndexChanged.connect(lambda _i: self._install())
        ctl.translated.connect(self._translated)
        ctl.translate_step.connect(self._say)
        ctl.models_changed.connect(lambda _e: self._install())
        self.show_page(None)

    def show_page(self, key):
        if key != self.key:
            self.bar.language.setCurrentIndex(0)
        pg = self.ctl.hub.get(*key) if key else None
        self.key, self.error = key, ""
        self.bar.show_page(key if pg else None)
        self.have = tr.saved(self.ctl.cfg, key[0], pg) if pg else None
        self.text.setVisible(bool(self.have))
        body = "".join("<p>" + " ".join(html.escape(e) if e else f"<span style='color:{theme.MUTED}'>[changed since: {html.escape(s)}]</span>" for s, e in p) + "</p>"
                       for p in (self.have or {"paragraphs": ()})["paragraphs"])
        if body != self._body:
            self._body = body
            self.text.setHtml(body)
        self._install()
        self._say()
        self.on_have(self.have)

    def _install(self):
        self.install.check()
        if self.bar.source() not in tr.LOCAL:                # only where it would help
            self.install.hide()

    def _say(self):
        if not self.bar.key:
            self.info.setText("The page has not been read yet." if self.key else "")
        elif self.ctl.translate_busy:
            self.info.setText(progress(self.ctl))
        elif self.error:
            self.info.setText(f"Not translated: {self.error}")
        else:
            lang = tr.LANGUAGES.get(self.bar.source())
            self.info.setText(said(self.have) if self.have else "This page is in English." if lang == "English" else
                              f"In {lang}. {said(None)}" if lang else "The language is not clear. Choose it if it is French or German.")

    def _translated(self, key, error):
        if self.key == key:
            self.show_page(key)
            self.error = error
        self.bar.refresh()
        self._say()
