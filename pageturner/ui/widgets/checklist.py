"""'Ready to start' card shown before the first photo: each item is ticked or has a Fix button."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QPushButton, QVBoxLayout

from pageturner.ui import theme
from pageturner.ui.guide import GUIDES


class Checklist(QFrame):
    fix = Signal(str)      # "phone", "camera", "book", "page"
    guide = Signal(str)    # "photos", "app": see guide.py
    lists = Signal()       # to choose a word list or a file list

    ITEMS = (("phone", "Phone connected", "Plug in the USB cable, unlock the phone and tap Allow on the prompt."),
             ("camera", "Camera app open", "The camera app must be open and showing the page."),
             ("book", "Piece chosen", "Type or pick the piece reference in the Piece box at the top."),
             ("page", "Whole page in view", "Move the page until a green outline goes all the way round it."))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 12, 22, 10)
        lay.setSpacing(4)
        t = QLabel("Ready to start?")
        t.setStyleSheet(f"font-size: 16pt; font-weight: 700; color: {theme.GOLD_HI};")
        lay.addWidget(t)
        g = QGridLayout()
        g.setVerticalSpacing(2)
        self.rows = {}
        for i, (key, label, tip) in enumerate(self.ITEMS):
            icon = QLabel()
            icon.setFixedWidth(34)
            icon.setStyleSheet("font-size: 16pt; font-weight: 800;")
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
            self.set_state(key, None)
        g.setColumnStretch(1, 1)
        lay.addLayout(g)
        lay.addSpacing(4)
        how = QLabel(" &nbsp;\u00b7&nbsp; ".join(f"<a href='{which}' style='color:{theme.GOLD}'>{name}</a>" for which, (name, _steps) in GUIDES.items()))
        how.setWordWrap(True)
        how.setStyleSheet("font-size: 12pt;")
        how.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        how.linkActivated.connect(self.guide)
        lay.addWidget(how)
        lists = QLabel(f"Optional: <a href='lists' style='color:{theme.GOLD}'>add a word list or a file list</a>")
        lists.setToolTip("<b>Word list</b>: names and words to look for on every page.<br><b>File list</b>: the pieces you plan to photograph, to pick "
                         "from in the Piece box.")
        lists.setWordWrap(True)
        lists.setStyleSheet("font-size: 12pt;")
        lists.setTextInteractionFlags(how.textInteractionFlags())
        lists.linkActivated.connect(lambda _l: self.lists.emit())
        lay.addWidget(lists)
        lay.addStretch()

    def ask_for_tool(self, missing):
        """The phone's line, while the program that talks to it is not there yet."""
        _icon, text, btn = self.rows["phone"]
        _key, label, tip = self.ITEMS[0]
        if missing:
            label, tip = "Phone tool (8 MB, from Google)", ("PageTurner talks to the phone with a small program from Google, called adb. By downloading it "
                                                          "you accept Google's terms for the Android SDK: developer.android.com/studio/terms")
        text.setText(label)
        btn.setText("Download" if missing else "Fix")
        for w in (text, btn):
            w.setToolTip(tip)

    def set_state(self, key, ok):
        icon, text, btn = self.rows[key]
        if ok is None:
            icon.setText("\u2026")
            icon.setStyleSheet(f"font-size: 16pt; color: {theme.MUTED};")
        else:
            col = theme.LEVELS["ok" if ok else "problem"][0]
            icon.setText("\u2713" if ok else "\u00d7")
            icon.setStyleSheet(f"font-size: 16pt; font-weight: 800; color: {col};")
        btn.setVisible(ok is False)
