"""The search box above the page text: "3 of 7", previous / next, similar spellings or exact, on this page or the whole piece."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from settings import save_cfg
from ui import icons


NARROW = 520                    # pixels


class FindBar(QWidget):
    changed = Signal()              # the hits or the current hit changed: redraw
    go_to = Signal(int)             # the current hit is on another page: show it

    def __init__(self, ctl, current, scope="piece", parent=None):
        """current() -> (prefix, n) of the page being shown. scope: "piece" or "page", what is searched to begin with."""
        super().__init__(parent)
        self.ctl, self.current = ctl, current
        self.hits, self.i = [], -1
        both = QVBoxLayout(self)
        both.setContentsMargins(0, 0, 0, 0)
        both.setSpacing(4)
        lay, self.under = QHBoxLayout(), QHBoxLayout()
        for row in (lay, self.under):
            row.setSpacing(4)
            both.addLayout(row)
        self.under.addStretch()
        self.top = lay
        self.q = QLineEdit()
        self.q.setPlaceholderText("Find (Ctrl+F)\u2026")
        self.q.setClearButtonEnabled(True)
        lay.addWidget(self.q, 1)
        self.count = QLabel()
        self.count.setObjectName("muted")
        lay.addWidget(self.count)
        for icon, tip, d in (("back", "Previous match (Shift+Enter)", -1), ("next", "Next match (Enter)", 1)):
            b = QPushButton()
            b.setIcon(icons.icon(icon))
            b.setToolTip(tip)
            b.setStyleSheet("QPushButton { padding: 3px 8px; }")
            b.clicked.connect(lambda _c=False, d=d: self.step(d))
            lay.addWidget(b)
        self.similar = QPushButton("Fuzzy")
        self.similar.setObjectName("chip")
        self.similar.setCheckable(True)
        self.similar.setChecked(bool(ctl.cfg.get("find_similar", True)))
        self.similar.setToolTip("<b>On</b>: also find words spelled a little differently or that sound alike (Smith / Smyth), as old "
                                "writing is often misread.<br><b>Off</b>: only exactly what you type.")
        self.similar.toggled.connect(self._similar)
        lay.addWidget(self.similar)
        self.scope = QComboBox()
        self.scope.addItem("This piece", "piece")
        self.scope.addItem("This page", "page")
        self.set_scope(scope)
        lay.addWidget(self.scope)
        self.two_rows = False
        self._t = QTimer(self, singleShot=True, interval=250, timeout=self.search)
        self.q.textChanged.connect(lambda _t: self._t.start())
        self.q.returnPressed.connect(self._enter)
        self.scope.currentIndexChanged.connect(lambda _i: self.search())
        self._re = QTimer(self, singleShot=True, interval=600, timeout=self.refresh)
        ctl.page_updated.connect(lambda _n: self._re.start() if self.q.text().strip() else None)
        ctl.pages_changed.connect(lambda: self._re.start() if self.q.text().strip() else None)

    def resizeEvent(self, e):
        """In a narrow panel the choices go on a second row, so there is always room to see what you type."""
        super().resizeEvent(e)
        two = self.width() < NARROW
        if two != self.two_rows:
            self.two_rows = two
            for w in (self.similar, self.scope):
                (self.under if two else self.top).addWidget(w)          # takes it out of the other row

    def set_scope(self, scope):
        self.scope.setCurrentIndex(self.scope.findData(scope))

    def _similar(self, on):
        self.ctl.cfg["find_similar"] = on
        save_cfg(self.ctl.cfg)
        self.search()

    def _hits(self, q, prefix, n):
        return self.ctl.find(q, prefix, n if self.scope.currentData() == "page" else None, self.similar.isChecked())

    def focus(self):
        self.q.setFocus()
        self.q.selectAll()

    def _enter(self):
        if self._t.isActive():
            self.search()
            return
        self.step(-1 if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier else 1)

    def search(self):
        """Run the search again, starting from the first hit at or after the page shown."""
        self._t.stop()
        prefix, n = self.current()
        q = self.q.text().strip()
        self.hits = self._hits(q, prefix, n) if q and n else []
        self.i = next((i for i, h in enumerate(self.hits) if h["n"] >= n), 0) if self.hits else -1
        self._show_count()
        self.changed.emit()
        if self.i >= 0 and self.hits[self.i]["n"] != n:
            self.go_to.emit(self.hits[self.i]["n"])

    def refresh(self):
        """A page was retaken or read again: find the hits afresh without moving to another page."""
        prefix, n = self.current()
        q = self.q.text().strip()
        if not q or not n:
            return
        hits = self._hits(q, prefix, n)
        if hits != self.hits:
            self.hits = hits
            self.i = min(self.i, len(hits) - 1) if self.i >= 0 else (0 if hits else -1)
            self._show_count()
            self.changed.emit()

    def step(self, d):
        if not self.hits:
            return
        self.i = (self.i + d) % len(self.hits)
        self._show_count()
        if self.hits[self.i]["n"] != self.current()[1]:
            self.go_to.emit(self.hits[self.i]["n"])
        self.changed.emit()

    def page_changed(self):
        """Another page was shown by other means: a one-page search follows it, a piece search moves along."""
        if not self.q.text().strip():
            return
        prefix, n = self.current()
        if self.scope.currentData() == "page" or (self.hits and self.hits[0]["prefix"] != prefix):
            self.search()
        elif self.i < 0 or self.hits[self.i]["n"] != n:
            here = next((i for i, h in enumerate(self.hits) if h["n"] == n), None)
            if here is not None:
                self.i = here
                self._show_count()

    def _show_count(self):
        self.count.setText("" if not self.q.text().strip() else
                           f"{self.i + 1} of {len(self.hits)}" if self.hits else "none")

    # ------------------------------------------------------------ what to draw
    def boxes(self, prefix, n):
        """[(box, is the current one)] on a page."""
        return [(h["box"], i == self.i) for i, h in enumerate(self.hits)
                if (h["prefix"], h["n"]) == (prefix, n) and h["box"]]

    def spans(self, prefix, n):
        """{(source, line): [(a, b, is the current one)]} in a page's text."""
        out = {}
        for i, h in enumerate(self.hits):
            if (h["prefix"], h["n"]) == (prefix, n) and h["source"] != "note":
                out.setdefault((h["source"], h["line"]), []).append((h["a"], h["b"], i == self.i))
        return out
