"""A small window that pops up when the deep read finds a word-list term the fast reader missed, so nothing found in
the background goes unnoticed during a long session. It never takes the keyboard (Space etc. keep working in the
main window); finds pile up in it until it is closed."""
import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from results import all_hits
from ui import icons, theme
from ui.widgets.common import badge


class DeepFinds(QDialog):
    def __init__(self, ctl, main):
        super().__init__(main, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.ctl, self.main = ctl, main
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowTitle("Found by the deep read")
        self.resize(460, 260)
        lay = QVBoxLayout(self)
        intro = QLabel("The deep read (the slower reader for handwriting) found word-list terms the fast reader "
                       "missed. It can guess wrongly, so check each one against the photo.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        self.rows_host = QWidget()
        self.rows = QVBoxLayout(self.rows_host)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.addStretch()
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(self.rows_host)
        lay.addWidget(area, 1)
        bl = QHBoxLayout()
        allm = QPushButton("All matches")
        allm.setToolTip("Open Analysis \u2192 Matches, which lists every match in its sentence")
        allm.clicked.connect(self._all)
        bl.addWidget(allm)
        bl.addStretch()
        close = QPushButton("Close")
        close.setToolTip("Close this window (the finds stay in Analysis \u2192 Matches and the activity list)")
        close.clicked.connect(self._close)
        bl.addWidget(close)
        lay.addLayout(bl)

    def add(self, prefix, n, terms):
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 2, 0, 2)
        where = "" if prefix == self.ctl.eng.prefix else f"{html.escape(prefix)} "
        t = QLabel(f"<b>{where}Page {n}</b> &nbsp;" + " ".join(badge("hit", "\u2605\u25c6 " + html.escape(x)) for x in terms))
        t.setWordWrap(True)
        rl.addWidget(t, 1)
        b = QPushButton("Show")
        b.setIcon(icons.icon("zoom"))
        b.setToolTip("Open the page with its text; the find is outlined")
        b.clicked.connect(lambda _c=False: self._show(prefix, n, terms))
        rl.addWidget(b)
        self.rows.insertWidget(self.rows.count() - 1, row)
        self.setWindowTitle(f"Found by the deep read ({self.rows.count() - 1})")
        if not self.isVisible():
            g = self.main.geometry()
            self.move(g.right() - self.width() - 24, g.top() + 90)
        self.show()
        self.raise_()
        QApplication.alert(self.main)            # flash the taskbar if PageTurner is behind other windows

    def _show(self, prefix, n, terms):
        pg = self.ctl.hub.get(prefix, n)
        focus = next((i for i, h in enumerate(all_hits(pg)) if h.get("deep") and h["term"] in terms), -1)
        self.main.open_page([(prefix, n)], 0, focus=focus)

    def _all(self):
        a = self.main.workspace("Analysis")
        self.main.show_workspace(self.main.workspaces.index(a))
        a.tabs.setCurrentIndex(1)

    def _close(self):
        while self.rows.count() > 1:
            w = self.rows.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.hide()


def deep_status_text(pending, state):
    """The small header note about the deep read."""
    if state in ("off", "not installed"):
        return ""
    if state == "stopped":
        return f"<span style='color:{theme.LEVELS['check'][0]}'>\u25c6 Deep read stopped</span>"
    return f"\u25c6 Deep read\u2026 {pending}" if pending else ""
