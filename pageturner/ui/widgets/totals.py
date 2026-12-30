"""The bar under Check photos: all pieces together. Closed it is one line of totals. Opened it has a line for each piece: how many pages it has, how
many have been read and deep read, and how many have to be retaken or checked, have a match or may have one. Press a number to go to such a page."""
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QHBoxLayout, QHeaderView, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget

from pageturner.ui import icons, theme
from pageturner.ui.widgets.common import OneLine, small

KINDS = (("problem", "To retake", "Pages with a red problem"), ("check", "To check", "Pages with an amber warning"),
         ("hit", "Matches", "Pages with a word you are looking for"), ("maybe", "Maybe", "Pages with possible matches still to accept or remove"),
         ("unread", "Hard to read", "Pages with much text that could not be read, and not marked as final"))
COUNTS = (("pages", "Pages", "How many pages the piece has"), ("read", "Read", "Pages whose text has been read"),
          ("deep", "Deep read", "Pages whose hard parts (handwriting, form entries) have been read again by the deep reader"),
          ("todo", "To deep read", "Pages still to be deep read"))
ROWS = 5                                      # shown before the table scrolls


class Totals(QWidget):
    go_to = Signal(str, object)              # a piece, and a page of it (None: wherever it was)

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl, self.found, self.pieces = ctl, {}, []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(10)
        self.bar = small(QPushButton("Summary of all pieces"), 10)
        self.bar.setCheckable(True)
        self.bar.setToolTip("Show or hide how far each piece has got")
        self.bar.toggled.connect(self._open)
        top.addWidget(self.bar)
        self.read = OneLine(26)
        self.read.setObjectName("muted")
        top.addWidget(self.read, 1)
        lay.addLayout(top)
        self.table = QTableWidget(0, 1 + len(COUNTS) + len(KINDS))
        self.table.setHorizontalHeaderLabels(["Piece", *(w for _k, w, _t in COUNTS), *(w for _k, w, _t in KINDS)])
        tips = ["The piece's reference. Press it to open the piece.", *(t for _k, _w, t in COUNTS),
                *(f"{t}. Press a number to go to one; press it again for the next." for _k, _w, t in KINDS)]
        for c, tip in enumerate(tips):
            self.table.horizontalHeaderItem(c).setToolTip(tip)
        self.table.setObjectName("totals")
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setHighlightSections(False)
        self.table.setStyleSheet(f"QTableWidget#totals {{ background: {theme.PANEL}; border: 1px solid {theme.BORDER}; }}"
                                 f"QTableWidget#totals::item {{ border-bottom: 1px solid {theme.BORDER}; padding: 0 8px; }}"
                                 f"QHeaderView {{ background: {theme.PANEL}; }}"
                                 f"QHeaderView::section {{ background: {theme.PANEL}; color: {theme.TEXT}; font-weight: 700; border: none; "
                                 f"border-bottom: 2px solid {theme.BORDER}; padding: 4px 8px; }}")
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)           # the arrow keys go on turning the pages
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.cellClicked.connect(self.press)
        lay.addWidget(self.table)
        self._t = QTimer(self, singleShot=True, interval=150, timeout=self.refresh)
        self.bar.setChecked(bool(ctl.cfg.get("all_pieces_open")))
        self._open(self.bar.isChecked())

    def _open(self, on):
        if bool(self.ctl.cfg.get("all_pieces_open")) != on:
            self.ctl.set_option("all_pieces_open", on)
        self.bar.setIcon(icons.icon("down" if on else "up"))
        self.table.setVisible(on)
        self.refresh()

    def soon(self):
        if not self._t.isActive():
            self._t.start()

    def refresh(self):
        self.found = found = self.ctl.totals()
        if not self.ctl.counted_elsewhere:
            self.read.setText("Counting\u2026")
        else:
            many = {k: sum(by[k] for by in found.values()) for k, _w, _t in COUNTS if k != "todo"}
            parts = [f"{len(found)} piece{'s' if len(found) != 1 else ''}", f"{many['pages']} pages", f"{many['read']} read", f"{many['deep']} deep read"]
            parts += [f"{k} {'match' if key == 'hit' and k == 1 else words.lower()}" for key, words, _t in KINDS[:3] if (k := sum(len(by[key]) for by in found.values()))]
            self.read.setText(" \u00b7 ".join(parts))
            self.read.setToolTip(self.read.text())
        if self.table.isHidden():
            return
        here = self.ctl.eng.prefix
        self.pieces = sorted(found, key=lambda p: (p != here, p))                      # the open piece first
        self.table.setRowCount(len(self.pieces))
        for r, piece in enumerate(self.pieces):
            by = found[piece]
            name = QTableWidgetItem(self.ctl.piece_name(piece) + ("  (open)" if piece == here else ""))
            name.setToolTip("The piece that is open" if piece == here else "Press to open this piece")
            self.table.setItem(r, 0, name)
            cells = [(by["pages"] - by["deep"] if k == "todo" else by[k], None) for k, _w, _t in COUNTS] + [(len(by[k]), k) for k, _w, _t in KINDS]
            for c, (k, key) in enumerate(cells, 1):
                it = QTableWidgetItem(str(k))
                it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if key and k:
                    font = it.font()
                    font.setUnderline(True)
                    it.setFont(font)
                    it.setForeground(QColor(theme.GOLD))                               # it can be pressed
                elif not k:
                    it.setForeground(QColor(theme.MUTED))
                self.table.setItem(r, c, it)
        self.table.setFixedHeight(self.table.horizontalHeader().sizeHint().height() + 28 * min(max(len(self.pieces), 1), ROWS) + 4)

    def press(self, r, c):
        """Go to the piece, or to a page of it that is counted in this cell: in the open piece, the next one."""
        if r >= len(self.pieces):
            return
        piece, here = self.pieces[r], self.ctl.eng.prefix
        if c == 0:
            if piece != here:
                self.go_to.emit(piece, None)
            return
        k = c - 1 - len(COUNTS)
        ns = self.found.get(piece, {}).get(KINDS[k][0]) if k >= 0 else None
        if ns:
            self.go_to.emit(piece, next((n for n in ns if n > self.ctl.sel), ns[0]) if piece == here else ns[0])
