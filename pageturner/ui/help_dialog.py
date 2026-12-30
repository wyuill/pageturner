"""The help window: the list of pages (help.py), the page chosen, and a find box that looks in all of them."""
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut, QTextCharFormat, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTextBrowser, QTextEdit,
                               QVBoxLayout)

from pageturner import applog
from pageturner.ui import icons, theme
from pageturner.ui.guide import Guide
from pageturner.ui.help import pages
from pageturner.ui.widgets.common import name_buttons


# left out of a question
SMALL = set("a an and are be can do does for from get has have how i if in is it me my not of on or that the there this to what when where which why with".split())


class HelpDialog(QDialog):
    def __init__(self, parent=None, at="start"):
        super().__init__(parent)
        self.setWindowTitle("PageTurner - help")
        room = self.screen().availableGeometry()
        self.resize(min(1040, room.width() - 40), min(760, room.height() - 60))
        self.pages, self.docs = pages(), []
        self.keys = [key for _g, key, _t, _h in self.pages]
        self.hits, self.i = [], -1               # [(page, from, to)]: the places found, and the one shown
        self.at, self.been = -1, []              # the page shown, and those before it
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.back = QPushButton("Back")
        self.back.setToolTip("The page you were on before")
        self.back.setAutoDefault(False)
        self.back.clicked.connect(self.go_back)
        row.addWidget(self.back)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Find in help (Ctrl+F)\u2026")
        self.q.setClearButtonEnabled(True)
        row.addWidget(self.q, 1)
        self.count = QLabel()
        self.count.setObjectName("muted")
        self.count.setMinimumWidth(64)
        row.addWidget(self.count)
        for icon, tip, d in (("up", "Previous (Shift+Enter)", -1), ("down", "Next (Enter)", 1)):
            b = QPushButton()
            b.setIcon(icons.icon(icon))
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _c=False, d=d: self.step(d))
            row.addWidget(b)
        lay.addLayout(row)
        both = QHBoxLayout()
        both.setSpacing(16)
        self.list = QListWidget()
        self.list.setFixedWidth(300)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setStyleSheet("QListWidget { font-size: 12pt; } QListWidget::item { padding: 5px 6px; }")
        self.items, self.groups = [], {}
        for group, _key, title, _html in self.pages:
            if group not in self.groups:
                head = self.groups[group] = QListWidgetItem(group)
                head.setFlags(Qt.ItemFlag.NoItemFlags)
                head.setForeground(QColor(theme.MUTED))
                self.list.addItem(head)
            self.items.append(QListWidgetItem(title))
            self.list.addItem(self.items[-1])
        both.addWidget(self.list)
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.anchorClicked.connect(self._link)
        self.text.setStyleSheet("border: none;")
        both.addWidget(self.text, 1)
        lay.addLayout(both, 1)
        under = QHBoxLayout()
        for words, fn in (("Show the log of errors", self._show_log), ("Close", self.accept)):
            b = QPushButton(words)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            under.addWidget(b)
        under.insertStretch(1)
        lay.addLayout(under)
        name_buttons(self)
        self._t = QTimer(self, singleShot=True, interval=200, timeout=self.find)
        self.q.textChanged.connect(lambda _t: self._t.start())
        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(lambda: (self.q.setFocus(), self.q.selectAll()))
        QShortcut(QKeySequence("F3"), self).activated.connect(lambda: self.step(1))
        QShortcut(QKeySequence("Shift+F3"), self).activated.connect(lambda: self.step(-1))
        self.go(at)
        self.list.currentRowChanged.connect(self._picked)
        self.q.setFocus()

    # ------------------------------------------------------------ the pages
    def go(self, key, back=False):
        """Show a page."""
        k = self.keys.index(key)
        if k == self.at:
            return
        if self.at >= 0 and not back:
            self.been.append(self.keys[self.at])
        self.at = k
        self.back.setEnabled(bool(self.been))
        self.text.setHtml(self.pages[k][3])
        self.list.blockSignals(True)
        self.list.setCurrentItem(self.items[k])
        self.list.blockSignals(False)

    def go_back(self):
        if self.been:
            self.go(self.been.pop(), back=True)
            self._mark()

    def _picked(self, row):
        item = self.list.item(row)
        if item in self.items:
            self.go(self.keys[self.items.index(item)])
            here = [i for i, h in enumerate(self.hits) if h[0] == self.at]
            if here:                             # the first place on it
                self.i = here[0]
                self._show()

    def _link(self, url):
        if url.fragment() in self.keys and not url.scheme():
            self.go(url.fragment())
            self._mark()
        elif url.scheme() == "guide":                      # e.g. guide:app/app-3-review.png
            which, at = url.path().split("/")
            Guide(which, self, at).exec()
        else:
            QDesktopServices.openUrl(url)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.q.hasFocus():
            back = e.modifiers() & Qt.KeyboardModifier.ShiftModifier
            self.find() if self._t.isActive() else self.step(-1 if back else 1)
            return
        super().keyPressEvent(e)

    def _show_log(self):
        path = applog.path()
        if not (path.exists() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))):
            QMessageBox.information(self, "The log", f"There is nothing in the log yet. It is kept in {path}" if not path.exists() else f"The log could not be opened. It is {path}")

    # ------------------------------------------------------------ finding
    def _places(self, words):
        """[(page, from, to)] of these words on every page."""
        out = []
        for k, doc in enumerate(self.docs):
            for w in words:
                at = doc.find(w, 0)
                while not at.isNull():
                    out.append((k, at.selectionStart(), at.selectionEnd()))
                    at = doc.find(w, at)
        return sorted(out)

    def find(self):
        """Every place the words are, the pages about them first. If they are nowhere next to each other: the pages that have all of them."""
        self._t.stop()
        if not self.docs:
            for _g, _k, _t, html in self.pages:
                self.docs.append(QTextDocument(self))
                self.docs[-1].setHtml(html)
        q = " ".join(self.q.text().split())
        self.hits = self._places([q]) if q else []
        if not self.hits:
            words = [w[:-1] if w.endswith("s") and len(w) > 3 else w for w in q.strip("?").split() if w.lower() not in SMALL]       # "photos" also finds "photo"
            found = {w: self._places([w]) for w in words}
            both = set.intersection(*({h[0] for h in hs} for hs in found.values())) if found else set()
            self.hits = sorted({h for hs in found.values() for h in hs if h[0] in both})
        self.hits.sort(key=lambda h: q.lower() not in self.pages[h[0]][2].lower())
        there = {h[0] for h in self.hits}
        for k, item in enumerate(self.items):
            item.setHidden(bool(self.hits) and k not in there)
        for group, head in self.groups.items():
            head.setHidden(bool(self.hits) and not any(self.pages[k][0] == group for k in there))
        self.i = 0 if self.hits else -1
        self._show()

    def step(self, d):
        if self.hits:
            self.i = (self.i + d) % len(self.hits)
            self._show()

    def _mark(self):
        """Colour the places on the page shown."""
        marks = []
        for k, (page, a, b) in enumerate(self.hits):
            if page == self.at:
                s, fmt = QTextEdit.ExtraSelection(), QTextCharFormat()
                fmt.setBackground(QColor("#ffdd00" if k == self.i else theme.LEVELS["info"][1]))
                fmt.setForeground(QColor(theme.TEXT))
                cur = QTextCursor(self.text.document())
                cur.setPosition(a)
                cur.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
                s.cursor, s.format = cur, fmt
                marks.append(s)
        self.text.setExtraSelections(marks)

    def _show(self):
        """Go to the place that is next."""
        if self.i >= 0:
            page, a, _b = self.hits[self.i]
            self.go(self.keys[page])
            here = QTextCursor(self.text.document())
            here.setPosition(a)
            self.text.setTextCursor(here)
            sb = self.text.verticalScrollBar()             # a little way down the window, with what comes before it in view
            sb.setValue(sb.value() + self.text.cursorRect(here).top() - self.text.viewport().height() // 3)
        self._mark()
        self.count.setText("" if not self.q.text().strip() else f"{self.i + 1} of {len(self.hits)}" if self.hits else "none")
