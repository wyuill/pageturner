"""A short message near the bottom of the window, optionally with an Undo button."""
from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from ui import theme


class Toast(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setStyleSheet(f"Toast {{ background: {theme.TOAST_BG}; border: 2px solid {theme.GOLD_DK}; border-radius: {theme.RADIUS + 2}px; }}"
                           f" QPushButton#link {{ color: {theme.GOLD_DK if not theme.DARK else theme.GOLD}; font-weight: 700; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 8, 8, 8)
        self.label = QLabel()
        self.label.setStyleSheet(f"font-weight: 700; background: transparent; color: {theme.TOAST_TEXT};")
        self.btn = QPushButton("Undo")
        self.btn.setObjectName("link")
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        lay.addWidget(self.label)
        lay.addWidget(self.btn)
        self.timer = QTimer(self, singleShot=True, timeout=self.hide)
        self._cb = None
        self.btn.clicked.connect(self._undo)
        self.hide()

    def show_message(self, text, undo=None, action_label="Undo", ms=7000):
        self.label.setText(text)
        self._cb = undo
        self.btn.setText(action_label)
        self.btn.setVisible(undo is not None)
        self.adjustSize()
        p = self.parentWidget()
        self.move((p.width() - self.width()) // 2, p.height() - self.height() - 150)
        self.show()
        self.raise_()
        self.timer.start(ms)

    def _undo(self):
        cb, self._cb = self._cb, None
        self.hide()
        if cb:
            cb()
