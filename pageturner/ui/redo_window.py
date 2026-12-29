"""Shown while pages are cropped and read again: how far it is, a way to stop it, and how much of the computer it may use."""
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QSpinBox, QVBoxLayout

from pageturner.settings import redo_threads
from pageturner.ui.widgets.common import eta_text

STEPS = {"crop": ("Cropping again", "photos", "Stop cropping"), "read": ("Reading again", "pages", "Stop reading"), "back": ("Putting pages back", "pages", "Stop")}


class RedoWindow(QDialog):
    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setWindowTitle("Crop and read again")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 14, 20, 16)
        lay.setSpacing(10)
        title = QLabel("This can take a while")
        title.setStyleSheet("font-size: 16pt; font-weight: 700;")
        lay.addWidget(title)
        self.says = QLabel()
        lay.addWidget(self.says)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        lay.addWidget(self.bar)
        self.note = QLabel()
        self.note.setObjectName("muted")
        self.note.setWordWrap(True)
        self.note.setMinimumHeight(48)                       # the buttons stay where they are
        lay.addWidget(self.note)
        row = QHBoxLayout()
        self.threads = QSpinBox()
        cores = os.cpu_count() or 4
        self.threads.setRange(1, cores)
        self.threads.setValue(redo_threads(ctl.cfg))
        self.threads.setSuffix(f" of {cores} processor threads")
        self.threads.setToolTip("Fewer is slower, but leaves more of the computer for other things. You can change it while it is going on: it counts from the next page.")
        self.threads.valueChanged.connect(ctl.set_redo_threads)
        name = QLabel("Use")
        name.setBuddy(self.threads)
        row.addWidget(name)
        row.addWidget(self.threads)
        row.addStretch()
        self.stop = QPushButton()
        self.stop.clicked.connect(ctl.stop_redoing)
        hide = QPushButton("Hide")
        hide.setToolTip("It goes on. To see this again, choose Crop and read again in the settings menu, and there See progress.")
        hide.clicked.connect(self.hide)
        row.addWidget(self.stop)
        row.addWidget(hide)
        lay.addLayout(row)
        for b in (self.stop, hide):                           # Enter or Space typed for something else must not stop it
            b.setAutoDefault(False)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        ctl.work.connect(lambda _w: self.refresh() if self.isVisible() else None)

    def open_now(self):
        if self.refresh():
            self.show()
            self.raise_()

    def refresh(self):
        """Returns whether there is anything going on. When it is done the window goes away."""
        s = self.ctl.redo_state()
        if not s:
            self.hide()
            return False
        what, unit, stop = STEPS[s["step"]]
        left = "stopping after this one" if s["stopping"] and s["step"] == "crop" else f"{eta_text(s['left'])} left" if s["left"] is not None else ""
        self.says.setText(f"<b>{what}:</b> {s['done']} of {s['total']} {unit} done" + (f", {left}" if left else ""))
        self.bar.setMaximum(max(1, s["total"]))
        self.bar.setValue(s["done"])
        self.note.setText({"crop": "You cannot take photos or open another piece until the cropping is done. After that the pages are read again, and you can go on.",
                           "read": "You can go on working: new photos are read first. The deep read waits until this is done, and then goes on in the background.",
                           "back": "You cannot take photos or open another piece until this is done."}[s["step"]])
        self.stop.setText(stop)
        self.stop.setVisible(s["step"] != "back")
        self.stop.setEnabled(s["can_stop"])
        return True
