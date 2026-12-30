"""Connecting the phone, one step at a time, where its picture will be. It moves on by itself, as the phone is looked for every few seconds."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from pageturner.ui import theme

# what is seen of the phone (see Phone.connected) -> (which step it is, heading, what to do, button: (words, what it asks for) or None)
STEPS = {
    "looking": (0, "Looking for your phone\u2026", "", None),
    "tool": (0, "Get the phone tool", "A small program from Google (8 MB) that lets PageTurner talk to your phone. You only do this once, and it needs the "
             "internet. By downloading it you accept <a href='https://developer.android.com/studio/terms'>Google's terms</a>.", ("Download", "tool")),
    "none": (1, "Plug in your phone", "Connect the phone to this computer with its USB cable, and unlock it.<br>"
             "<b>Nothing happening?</b> Try another cable: some only charge.", None),
    "unauthorized": (2, "Tap Allow on your phone", "The phone is asking whether to allow USB debugging. Tick <b>Always allow from this computer</b>, then tap <b>Allow</b>.<br>"
                     "<b>No question there?</b> Unlock the phone, then unplug it and plug it in again.", None),
    "offline": (2, "Unplug the phone, then plug it in again", "It is connected, but not answering. Unlock it first.", None),
    "other": (1, "This is another phone", "Settings says to use a different one. Plug that one in, or empty <b>Phone serial</b> in Settings, Phone and camera.",
              ("Settings\u2026", "settings")),
    "camera": (3, "Open the camera", "Open the camera app on the phone, or press the button to have it opened for you.", ("Open the camera", "camera")),
}
LAST = 3

ONCE = """<h2>The first time you use a phone</h2>
<p>The phone has to be told, once, that a computer may use it. The names differ a little from phone to phone.</p>
<ol>
<li style='margin-bottom:6px'>On the phone, open <b>Settings</b>, then <b>About phone</b>.</li>
<li style='margin-bottom:6px'>Find <b>Build number</b> and tap it <b>seven times</b>. The phone says that you are now a developer. (On some phones it is under
<b>Software information</b>.)</li>
<li style='margin-bottom:6px'>Go back to Settings and open <b>System</b>, then <b>Developer options</b>. (On some phones it is at the end of Settings.)</li>
<li style='margin-bottom:6px'>Turn on <b>USB debugging</b>, and say OK.</li>
<li style='margin-bottom:6px'>Plug the phone into this computer. When it asks, tick <b>Always allow from this computer</b> and tap <b>Allow</b>.</li>
</ol>
<p>Do this at home, before you go to the archive: it takes a few minutes. You can turn USB debugging off again afterwards.</p>"""


class FirstTime(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("The first time you use a phone")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 10, 24, 16)
        t = QLabel(ONCE)
        t.setWordWrap(True)
        t.setStyleSheet("font-size: 13pt;")
        t.setMinimumWidth(620)
        lay.addWidget(t)
        b = QPushButton("Close")
        b.clicked.connect(self.accept)
        lay.addWidget(b, 0, Qt.AlignmentFlag.AlignRight)


class PhoneSteps(QScrollArea):
    asked = Signal(str)                              # "tool", "camera" or "settings"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        w = QWidget()
        w.setObjectName("steps")
        w.setStyleSheet(f"QWidget#steps {{ background: {theme.VIEW_BG}; }}")
        self.setWidget(w)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        self.where, self.heading, self.says = QLabel(), QLabel(), QLabel()
        self.where.setStyleSheet(f"font-size: 12pt; color: {theme.MUTED};")
        self.heading.setStyleSheet(f"font-size: 17pt; font-weight: 700; color: {theme.GOLD_HI};")
        self.says.setStyleSheet("font-size: 13pt;")
        self.says.setOpenExternalLinks(True)
        for x in (self.heading, self.says):
            x.setWordWrap(True)
        for x in (self.where, self.heading, self.says):
            lay.addWidget(x)
        row = QHBoxLayout()
        self.button = QPushButton()
        self.button.setObjectName("primary")
        self.button.clicked.connect(lambda: self.asked.emit(STEPS[self.now][3][1]))
        self.once = QPushButton("First time with this phone?")
        self.once.setObjectName("link")
        self.once.setStyleSheet("font-size: 13pt;")
        self.once.setCursor(Qt.CursorShape.PointingHandCursor)
        self.once.clicked.connect(lambda: FirstTime(self.window()).exec())
        row.addWidget(self.button)
        row.addWidget(self.once)
        row.addStretch()
        lay.addLayout(row)
        lay.addStretch()
        self.now = ""
        self.show_step("looking")

    def show_step(self, now):
        if now == self.now:
            return
        self.now = now if now in STEPS else "none"
        k, heading, says, button = STEPS[self.now]
        self.where.setText(f"Step {k} of {LAST}" if k else "")
        self.where.setVisible(bool(k))
        self.heading.setText(heading)
        self.says.setText(says)
        self.says.setVisible(bool(says))
        self.button.setVisible(bool(button))
        self.button.setText(button[0] if button else "")
        self.once.setVisible(self.now == "none")
        self.setAccessibleName(f"{self.where.text()} {heading}".strip())
