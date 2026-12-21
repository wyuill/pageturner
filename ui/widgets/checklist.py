"""'Ready to start' card shown before the first photo: each item is ticked or has a Fix button."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QPushButton, QVBoxLayout

from ui import theme


class Checklist(QFrame):
    fix = Signal(str)      # "phone", "camera", "book", "page"

    ITEMS = (("phone", "Phone connected", "Plug in the USB cable, unlock the phone and tap Allow on the prompt."),
             ("camera", "Camera app open", "The camera app must be open and showing the page."),
             ("book", "Piece chosen", "Type or pick the piece reference in the Piece box at the top."),
             ("page", "Whole page in view", "Move the page until a green outline goes all the way round it."))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(36, 30, 36, 30)
        t = QLabel("Ready to start?")
        t.setStyleSheet(f"font-size: 18pt; font-weight: 700; color: {theme.GOLD_HI};")
        lay.addWidget(t)
        sub = QLabel("Check these four things, then press Start capturing.")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        lay.addWidget(sub)
        lay.addSpacing(12)
        g = QGridLayout()
        g.setVerticalSpacing(14)
        self.rows = {}
        for i, (key, label, tip) in enumerate(self.ITEMS):
            icon = QLabel()
            icon.setFixedWidth(34)
            icon.setStyleSheet("font-size: 18pt; font-weight: 800;")
            text = QLabel(label)
            text.setStyleSheet("font-size: 13pt;")
            text.setToolTip(tip)
            btn = QPushButton("Fix")
            btn.setObjectName("link")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(tip)
            btn.clicked.connect(lambda _=False, k=key: self.fix.emit(k))
            g.addWidget(icon, i, 0)
            g.addWidget(text, i, 1)
            g.addWidget(btn, i, 2)
            self.rows[key] = (icon, text, btn)
        g.setColumnStretch(1, 1)
        lay.addLayout(g)
        lay.addStretch()

    def set_state(self, key, ok):
        icon, text, btn = self.rows[key]
        if ok is None:
            icon.setText("\u2026")
            icon.setStyleSheet(f"font-size: 18pt; color: {theme.MUTED};")
        else:
            col = theme.LEVELS["ok" if ok else "problem"][0]
            icon.setText("\u2714" if ok else "\u2716")
            icon.setStyleSheet(f"font-size: 18pt; font-weight: 800; color: {col};")
        btn.setVisible(ok is False)
