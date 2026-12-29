"""The row above Review: all pieces together. How many pages there are, how many have been read and deep read, and how many have a match,
have to be retaken or checked, or may have a match: press one of those for the pieces they are in, and choose one to go to it."""
from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMenu, QPushButton, QWidget

from pageturner.ui.widgets.common import small

KINDS = (("problem", "To retake", "Pages with a red problem"), ("unread", "Unread", "Pages with much text that could not be read, and not marked as final"),
         ("check", "To check", "Pages with an amber warning"),
         ("maybe", "Maybe", "Pages with possible matches still to accept or remove"), ("hit", "Matches", "Pages with word-list matches"))


class Totals(QWidget):
    go_to = Signal(str, object)              # a piece, and a page of it

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl, self.found = ctl, {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(6)
        name = QLabel("All pieces")
        name.setObjectName("panelTitle")
        lay.addWidget(name)
        lay.addSpacing(8)
        self.read = QLabel()
        self.read.setObjectName("muted")
        lay.addWidget(self.read)
        lay.addStretch()
        self.buttons = {}
        for key, words, tip in KINDS:
            b = small(QPushButton(words), 10, 26)         # room for the arrow
            b.setToolTip(f"{tip}, in all pieces. Press to choose a piece.")
            b.setMenu(QMenu(b))
            b.menu().aboutToShow.connect(lambda key=key: self.fill(key))
            lay.addWidget(b)
            self.buttons[key] = b
        self._t = QTimer(self, singleShot=True, interval=150, timeout=self.refresh)

    def soon(self):
        if not self._t.isActive():
            self._t.start()

    def refresh(self):
        self.found = found = self.ctl.totals()
        pages, read, deep = (sum(by[k] for by in found.values()) for k in ("pages", "read", "deep"))
        known = self.ctl.counted_elsewhere
        self.read.setText(f"{pages} pages \u00b7 {read} read \u00b7 {deep} deep read" if known else "Counting\u2026")
        left = [f"{self._name(piece)}: {by['pages'] - by['read']} not read, {by['read'] - by['deep']} not deep read" for piece, by in found.items() if by["deep"] < by["pages"]]
        self.read.setToolTip("\n".join(left) if left else "Every page has been read and deep read")
        for key, words, _tip in KINDS:
            b, k = self.buttons[key], sum(len(by[key]) for by in found.values())
            b.setText(f"{words}: {k}" if known else words)
            b.setMinimumWidth(b.fontMetrics().horizontalAdvance(b.text()) + 46)
            b.setEnabled(bool(k) and known)

    def _name(self, piece):
        return self.ctl.notes.settings(piece).get("reference") or piece

    def fill(self, key):
        m, here = self.buttons[key].menu(), self.ctl.eng.prefix
        m.clear()
        for piece, by in sorted(self.found.items(), key=lambda t: (t[0] != here, t[0])):
            if by[key]:
                ns = by[key]
                n = next((n for n in ns if n > self.ctl.sel), ns[0]) if piece == here else ns[0]           # in the open piece: the next one
                m.addAction(f"{self._name(piece)}:  {len(ns)}" + ("  (open now)" if piece == here else ""), lambda piece=piece, n=n: self.go_to.emit(piece, n))
