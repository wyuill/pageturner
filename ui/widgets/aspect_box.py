"""Keeps one child widget at a fixed aspect ratio (4:3 by default), centred and letterboxed."""
from PySide6.QtCore import QSize
from PySide6.QtWidgets import QSizePolicy, QWidget


class AspectBox(QWidget):
    def __init__(self, child, ratio=4 / 3, parent=None):
        super().__init__(parent)
        self.child, self.ratio = child, ratio
        child.setParent(self)
        sp = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setSizePolicy(sp)
        self.setMinimumSize(240, 180)

    def set_ratio(self, ratio):
        self.ratio = ratio
        self._place()

    def sizeHint(self):
        return QSize(640, int(640 / self.ratio))

    def resizeEvent(self, e):
        self._place()

    def _place(self):
        W, H = self.width(), self.height()
        w = min(W, int(H * self.ratio))
        h = int(w / self.ratio)
        self.child.setGeometry((W - w) // 2, (H - h) // 2, w, h)
