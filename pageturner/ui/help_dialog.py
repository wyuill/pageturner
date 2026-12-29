"""The help window: the help page (help.py) with a find box."""
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QTextBrowser, QTextEdit,
                               QVBoxLayout)

from pageturner import applog
from pageturner.ui import icons, theme
from pageturner.ui.guide import GUIDES, Guide
from pageturner.ui.help import help_html
from pageturner.ui.widgets.common import name_buttons


class HelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("PageTurner - help")
        self.resize(860, 760)
        self.hits, self.i = [], -1
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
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
        row.addSpacing(8)
        for which in ("app", "photos"):
            b = QPushButton(GUIDES[which][0])
            b.setAutoDefault(False)
            b.clicked.connect(lambda _c=False, which=which: Guide(which, self).exec())
            row.addWidget(b)
        lay.addLayout(row)
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        self.text.setStyleSheet("border: none;")
        self.text.setHtml(help_html())
        lay.addWidget(self.text, 1)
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
        self.q.setFocus()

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

    def find(self):
        """Every place the words are, starting from the top."""
        self._t.stop()
        q, doc = " ".join(self.q.text().split()), self.text.document()
        self.hits, at = [], QTextCursor(doc)
        while q:
            at = doc.find(q, at)
            if at.isNull():
                break
            self.hits.append(at)
        self.i = 0 if self.hits else -1
        self._show()

    def step(self, d):
        if self.hits:
            self.i = (self.i + d) % len(self.hits)
            self._show()

    def _show(self):
        marks = []
        for k, cur in enumerate(self.hits):
            s, fmt = QTextEdit.ExtraSelection(), QTextCharFormat()
            fmt.setBackground(QColor("#ffdd00" if k == self.i else theme.LEVELS["info"][1]))
            fmt.setForeground(QColor(theme.TEXT))
            s.cursor, s.format = cur, fmt
            marks.append(s)
        self.text.setExtraSelections(marks)
        if self.i >= 0:
            here = QTextCursor(self.hits[self.i])
            here.clearSelection()
            self.text.setTextCursor(here)
            sb = self.text.verticalScrollBar()             # a little way down the window, with what comes before it in view
            sb.setValue(sb.value() + self.text.cursorRect(here).top() - self.text.viewport().height() // 3)
        self.count.setText("" if not self.q.text().strip() else f"{self.i + 1} of {len(self.hits)}" if self.hits else "none")
