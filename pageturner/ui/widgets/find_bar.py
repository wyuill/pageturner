"""The search box for the page text: "3 of 7", previous / next, and in its "..." menu similar spellings or exact, this page or the
whole piece. FindPopup is the same box, called up by a button where there is no room for it (Capture)."""
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget

from pageturner.settings import save_cfg
from pageturner.ui import icons, theme
from pageturner.ui.widgets.common import icon_button, more_button, small


class FindBar(QWidget):
    changed = Signal()              # the hits or the current hit changed: redraw
    asked = Signal()                # it was opened
    go_to = Signal(object)          # the current hit is on another page: show it

    def __init__(self, ctl, current, scope="piece", parent=None, closes=False):
        """closes: it comes when asked for (focus()) and goes with Esc or its X, and what was found with it. current() -> (prefix, n) of the page being shown. scope: "piece" or "page", what is searched to begin with."""
        super().__init__(parent)
        self.ctl, self.current = ctl, current
        self.hits, self.i = [], -1
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.q = QLineEdit()
        self.q.setToolTip("Find a word in the text (Ctrl+F)")
        self.q.setClearButtonEnabled(True)
        lay.addWidget(self.q, 1)
        self.count = QLabel()
        self.count.setObjectName("muted")
        lay.addWidget(self.count)
        for icon, tip, d in (("back", "Previous match (Shift+Enter)", -1), ("next", "Next match (Enter)", 1)):
            b = QPushButton()
            b.setIcon(icons.icon(icon))
            b.setToolTip(tip)
            small(b)
            b.clicked.connect(lambda _c=False, d=d: self.step(d))
            lay.addWidget(b)
        self.more, menu = more_button("How to search: similar spellings or exact, this page or the whole piece")
        self.similar = menu.addAction("Also similar spellings")
        self.similar.setCheckable(True)
        self.similar.setChecked(bool(ctl.cfg.get("find_similar", True)))
        self.similar.setToolTip("<b>On</b>: also find words spelled a little differently or that sound alike (Smith / Smyth), as old "
                                "writing is often misread.<br><b>Off</b>: only exactly what you type.")
        self.similar.toggled.connect(self._similar)
        menu.addSeparator()
        self.where = {"piece": menu.addAction("In the whole piece"), "page": menu.addAction("On this page only")}
        one = QActionGroup(self)
        for a in self.where.values():
            a.setCheckable(True)
            one.addAction(a)
        self.set_scope(scope)
        one.triggered.connect(lambda _a: (self._say_how(), self.search()))
        lay.addWidget(self.more)
        self.closes = closes
        if closes:
            lay.addWidget(icon_button("cancel", "Close the search (Esc)", self.close_bar))
            self.q.installEventFilter(self)
        self._t = QTimer(self, singleShot=True, interval=250, timeout=self.search)
        self.q.textChanged.connect(lambda _t: self._t.start())
        self.q.returnPressed.connect(self._enter)
        self._re = QTimer(self, singleShot=True, interval=600, timeout=self.refresh)
        ctl.page_updated.connect(lambda _n: self._re.start() if self.q.text().strip() else None)
        ctl.pages_changed.connect(lambda: self._re.start() if self.q.text().strip() else None)

    @property
    def scope(self):
        return "page" if self.where["page"].isChecked() else "piece"

    def set_scope(self, scope):
        self.where[scope].setChecked(True)
        self._say_how()

    def _say_how(self):
        """What is chosen in the menu, said in the empty box."""
        self.q.setPlaceholderText(("Find in this piece" if self.scope == "piece" else "Find on this page") + ("" if self.similar.isChecked() else ", exactly") + "\u2026")

    def _similar(self, on):
        self.ctl.cfg["find_similar"] = on
        save_cfg(self.ctl.cfg)
        self._say_how()
        self.search()

    def _hits(self, q, prefix, n):
        return self.ctl.find(q, prefix, n if self.scope == "page" else None, self.similar.isChecked())

    def close_bar(self):
        self.q.clear()
        self.search()
        self.hide()

    def eventFilter(self, _o, e):
        if e.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress) and e.key() == Qt.Key.Key_Escape:
            e.accept()
            if e.type() == QEvent.Type.KeyPress:
                self.close_bar()
            return True
        return False

    def focus(self):
        if self.closes:
            self.show()
            self.asked.emit()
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
        if self.scope == "page" or (self.hits and self.hits[0]["prefix"] != prefix):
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


class FindPopup(QFrame):
    """The search box, opened under a button. A click beside it or Esc closes it; what was found stays marked until the box is emptied."""

    def __init__(self, ctl, current, parent):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("findPopup")
        self.setStyleSheet(f"QFrame#findPopup {{ background: {theme.PANEL}; border: 2px solid {theme.TEXT}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        self.find = FindBar(ctl, current)
        lay.addWidget(self.find)
        self.setFixedWidth(440)

    def open_under(self, button):
        """Level with the right side of the button, as it is at the right of the window."""
        self.adjustSize()
        self.move(button.mapToGlobal(QPoint(button.width() - self.width(), button.height() + 4)))
        self.show()
        self.find.focus()
