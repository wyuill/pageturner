"""The pop-up that opens on a page from a list, the text of a search or a finding: Check photos for that page, without the pages,
so the text has the whole height. Previous and Next go through the list it was opened from, which may go across pieces. A page of
another piece than the open one can be read, searched, noted on and its possible matches decided, but not cropped or retaken."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QPushButton, QSplitter, QToolTip, QVBoxLayout

from pageturner.pages import half
from pageturner.ui import icons
from pageturner.ui.widgets.common import name_buttons, small
from pageturner.ui.widgets.photos import photos
from pageturner.ui.workspaces.page_reader import PageReader


class PageView(PageReader):
    """PageReader for one page of a list [(piece, page)]."""

    def __init__(self, ctl, main, dlg):
        super().__init__(ctl, main)
        self.dlg, self.keys, self.i, self.follow = dlg, [], 0, False
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 10)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(10)
        root.addWidget(split, 1)
        self._build_photo()
        split.addWidget(self.page)
        split.addWidget(self._build_text())
        split.setSizes([900, 440])
        split.setStretchFactor(0, 1)
        self.find.set_scope("page")
        self.hint.setText(self._usual_hint.replace("Delete to discard", "\u2190 \u2192 change page"))
        self._usual_hint = self.hint.text()
        self.to_review = QPushButton("Open in Check photos")
        self.to_review.setIcon(icons.icon("search"))
        self.to_review.setToolTip("See this page among the others of its piece")
        self.to_review.clicked.connect(self._to_review)
        small(self.to_review, 9)
        row = QHBoxLayout()
        row.addWidget(self.hint, 1)                # moved from below the photo, to be beside the button
        row.addWidget(self.to_review)
        self.page.layout().addLayout(row)
        self._follow()
        ctl.notes_changed.connect(lambda _n: self._cover() if self.showing() else None)
        ctl.text_changed.connect(lambda prefix, n: self._show(n) if prefix != ctl.eng.prefix and (prefix, n) == (self.prefix, self.n) else None)
        ctl.book_changed.connect(lambda _p: self._show(self.n) if self.keys else None)

    @property
    def prefix(self):
        return self.keys[self.i][0] if self.keys else self.ctl.eng.prefix

    @property
    def n(self):
        return self.keys[self.i][1] if self.keys else 0

    def showing(self):
        return self.dlg.isVisible() and bool(self.keys)

    def _show(self, n):
        if not self.showing():
            return
        if self.prefix == self.ctl.eng.prefix and n and n not in self.ctl.pages:         # split or joined since
            now = next((k for k in (half(n, 1), half(n, 2), int(n)) if k in self.ctl.pages), None)
            if now:
                self.keys[self.i], n = (self.prefix, now), now
        super()._show(n)
        piece = self.prefix
        self.dlg.setWindowTitle(f"{piece} \u2014 page {n}")
        photos().soon([self.ctl.page_ref(*self.keys[k]) for k in (self.i + 1, self.i - 1) if 0 <= k < len(self.keys)])
        if self.follow and self.here() and self.ctl.sel != n:
            self.ctl.select(n)

    def _caption(self, n):
        piece = f"{self.prefix} \u00b7 " if self.prefix != self.ctl.eng.prefix else ""
        return f"{piece}Page {n}" + (f" ({self.i + 1} of {len(self.keys)})" if len(self.keys) > 1 else "")

    def _arrows(self, there):
        self.prev.setEnabled(self.i > 0)
        self.next.setEnabled(self.i < len(self.keys) - 1)

    def show_at(self, i):
        if self.cropping:
            self.cancel_crop()
        self._save_typed()                        # it belongs to the page being left
        self.view.draw_area(False)
        self.i = i
        self._show(self.n)

    def step(self, d):
        i = max(0, min(len(self.keys) - 1, self.i + d))
        if self.keys and i != self.i:
            self.show_at(i)

    def select(self, n):
        """Another page of the same piece, e.g. where the search went."""
        key = (self.prefix, n)
        if key == (self.prefix, self.n):
            return
        if key not in self.keys:
            self.keys = sorted(set(self.keys) | {key})
        self.show_at(self.keys.index(key))

    def retake(self):
        super().retake()
        self.dlg.close()

    def discard(self):
        super().discard()
        self.dlg.close()                          # the page is gone, and Undo is in the main window

    def cite(self):
        """Copy a citation for the page shown."""
        if self.keys:
            text = self.ctl.citation_for([self.n], self.prefix)
            QApplication.clipboard().setText(text)
            QToolTip.showText(self.mapToGlobal(self.rect().center()), f"Copied: {text}", self)

    def _to_review(self):
        prefix, n = self.keys[self.i]
        self.dlg.close()
        self.main.show_workspace(1)
        self.main.workspace("Review").go_to(prefix, n)


class PageDialog(QDialog):
    def __init__(self, ctl, main):
        super().__init__(main)
        self.ctl, self.main = ctl, main
        self.setWindowTitle("Page")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.reader = v = PageView(ctl, main, self)
        lay.addWidget(v)

        def key(seq, fn, typing_ok=False):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setAutoRepeat(seq in ("Left", "Right"))
            sc.activated.connect(lambda: None if not typing_ok and main._typing() else fn())
        key("Left", lambda: v.step(-1))
        key("Right", lambda: v.step(1))
        key("Ctrl+F", v.find.focus, True)
        key("H", ctl.cycle_highlight)
        key("I", v.notes.start_item)
        key("K", lambda: v.keep() if v.here() else None)
        key("R", lambda: v.retake() if v.here() else None)
        key("Delete", lambda: v.notes.delete_current_pin() if QApplication.focusWidget() in (v.notes.pins, v.view) else None)
        key("Ctrl+Shift+C", v.cite, True)
        name_buttons(self)
        room = self.screen().availableGeometry()
        self.resize(min(1340, room.width() - 40), min(860, room.height() - 60))

    # what is in it, by the names Check photos has for them
    keys = property(lambda self: self.reader.keys)
    view = property(lambda self: self.reader.view)
    text = property(lambda self: self.reader.text)
    notes = property(lambda self: self.reader.notes)
    find = property(lambda self: self.reader.find)

    def open(self, keys, index, focus=-1, follow=False, extra=None):
        v = self.reader
        if self.isVisible():
            self.flush()
        v.keys, v.follow = list(keys), follow
        v.i = max(0, min(index, len(keys) - 1))
        v.page.extra = extra or {}
        v.find.set_scope("page")
        self.show()
        v._show(v.n)
        if focus >= 0:
            v.text.focus_hit(focus)
        self.raise_()
        self.activateWindow()

    def step(self, d):
        self.reader.step(d)

    def cite(self):
        self.reader.cite()

    def flush(self):
        """Save what was typed or set."""
        if self.reader.cropping:
            self.reader.cancel_crop()
        self.reader._save_typed()

    def done(self, r):
        self.flush()
        super().done(r)

    def keyPressEvent(self, e):
        v = self.reader
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):          # typed in a box: it must not press a button
            return
        if e.key() == Qt.Key.Key_Escape and (v.cropping or v.area_btn.isChecked()):
            v.cancel_crop() if v.cropping else v.view.draw_area(False)
            return
        super().keyPressEvent(e)
