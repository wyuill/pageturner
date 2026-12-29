"""Analysis > Translation: a page's text beside its English translation."""
import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QListWidget, QListWidgetItem, QSplitter

from pageturner import translate as tr
from pageturner.ui import theme
from pageturner.ui.widgets.translate_bar import TranslateBar, install_bar, progress, said
from pageturner.ui.workspaces.analysis import _Tab


class TranslationTab(_Tab):
    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.install = install_bar(ctl)
        self.lay.insertWidget(0, self.install)
        self.foreign = QCheckBox("Only pages not in English")
        self.foreign.setChecked(True)
        self.foreign.setToolTip("Hide pages that are in English, or have too little text to tell")
        self.foreign.toggled.connect(lambda _b: self.refresh())
        self.bar = TranslateBar(ctl)
        self.language, self.local, self.online = self.bar.language, self.bar.local, self.bar.online
        self.top.addWidget(self.foreign)
        self.top.addStretch()
        self.top.addWidget(self.bar)
        self.pages = QListWidget()
        self.pages.currentItemChanged.connect(lambda *_: self._show())
        self.lay.removeWidget(self.list)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.pages)
        split.addWidget(self.list)
        split.setSizes([230, 900])
        split.setStretchFactor(1, 1)
        self.lay.addWidget(split, 1)
        self.current = None
        ctl.translated.connect(self._done)
        ctl.translate_step.connect(lambda: self.info.setText(progress(ctl)) if self.busy else None)

    @property
    def busy(self):
        return self.ctl.translate_busy

    def refresh(self):
        super().refresh()
        prefix = self.ctl.eng.prefix
        found = sorted(self.ctl.hub.for_prefix(prefix).items()) if prefix else []
        self.pages.blockSignals(True)
        self.pages.clear()
        for n, pg in found:
            lang = self.ctl.language_of(pg)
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
        self.bar.show_page(key)
        if not pg:
            self.list.set_rows("")
            if not self.busy:
                self.info.setText("No pages of this piece are in another language. Untick \u201cOnly pages not in English\u201d to choose any page."
                                  if self.foreign.isChecked() else "No pages of this piece have been read yet.")
            return
        have = tr.saved(self.ctl.cfg, key[0], pg)
        paras = have["paragraphs"] if have else [[[s, ""] for s in p] for p in tr.segments(pg)]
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
            self.info.setText(said(have))

    def _done(self, key, error):
        if not self.isVisible():
            self.dirty = True
            return
        self.refresh()
        if error and key == self.current:
            self.info.setText(f"Not translated: {error}")
