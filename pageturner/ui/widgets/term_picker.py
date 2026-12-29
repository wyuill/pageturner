"""Choosing several terms from a list: a button that drops down a list of tick boxes with a filter. Nothing ticked = all."""
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout

from pageturner.ui import theme


class TermPicker(QPushButton):
    changed = Signal()

    def __init__(self, every="All terms", some="terms", parent=None):
        super().__init__(parent)
        self.every, self.some = every, some
        self.counts, self.chosen = {}, set()
        self.setMinimumWidth(200)
        self.setObjectName("select")                 # looks like the other drop-downs
        self.arrow = QPixmap(str(theme.CHEVRON))
        self.setToolTip("Tick the terms to show. With none ticked, all are shown.")
        self.box = QFrame(self, Qt.WindowType.Popup)
        self.box.setObjectName("panel")
        lay = QVBoxLayout(self.box)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Filter the list\u2026")
        self.q.setClearButtonEnabled(True)
        self.q.textChanged.connect(self._filter)
        lay.addWidget(self.q)
        self.list = QListWidget()
        self.list.itemChanged.connect(self._ticked)
        self.list.itemClicked.connect(self._clicked)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        for text, tip, fn in (("Tick listed", "Tick every term in the list as filtered", lambda: self._set_all(True)),
                              ("Untick all", "Show all terms again", lambda: self._set_all(False))):
            b = QPushButton(text)
            b.setObjectName("chip")
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            row.addWidget(b)
        lay.addLayout(row)
        self.box.resize(320, 420)
        self.clicked.connect(self._open)
        self._say()

    def set_terms(self, counts):
        """{term: how many matches}. Terms that are ticked but no longer there are forgotten."""
        if counts == self.counts:
            return
        self.counts = dict(counts)
        self.chosen &= set(counts)
        self._fill()
        self._say()

    def choose(self, terms):
        self.chosen = set(terms) & set(self.counts)
        self._fill()
        self._say()
        self.changed.emit()

    def wants(self, term):
        return not self.chosen or term in self.chosen

    def _fill(self):
        self.list.blockSignals(True)
        self.list.clear()
        for t in sorted(self.counts, key=str.lower):
            it = QListWidgetItem(f"{t} ({self.counts[t]})")
            it.setData(Qt.ItemDataRole.UserRole, t)
            it.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if t in self.chosen else Qt.CheckState.Unchecked)
            self.list.addItem(it)
        self.list.blockSignals(False)
        self._filter(self.q.text())

    def _say(self):
        text = self.every if not self.chosen else next(iter(self.chosen)) if len(self.chosen) == 1 else f"{len(self.chosen)} {self.some}"
        self.setText(text)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawPixmap(QRect(self.width() - 26, (self.height() - 16) // 2, 16, 16), self.arrow)
        p.end()

    def _open(self):
        self._was = {i: self.list.item(i).checkState() for i in range(self.list.count())}
        self.q.clear()
        self.box.move(self.mapToGlobal(QPoint(0, self.height())))
        self.box.show()
        self.q.setFocus()

    def _filter(self, text):
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(text.strip().lower() not in it.data(Qt.ItemDataRole.UserRole).lower())

    def _clicked(self, it):
        """Clicking the word ticks it too, not only the little box (which has already changed by the time this comes)."""
        i = self.list.row(it)
        if it.checkState() == self._was.get(i):
            it.setCheckState(Qt.CheckState.Unchecked if it.checkState() == Qt.CheckState.Checked else Qt.CheckState.Checked)
        self._was[i] = it.checkState()

    def _ticked(self, it):
        t = it.data(Qt.ItemDataRole.UserRole)
        (self.chosen.add if it.checkState() == Qt.CheckState.Checked else self.chosen.discard)(t)
        self._say()
        self.changed.emit()

    def _set_all(self, on):
        self.choose({self.list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.list.count())
                     if not self.list.item(i).isHidden()} | self.chosen if on else ())
