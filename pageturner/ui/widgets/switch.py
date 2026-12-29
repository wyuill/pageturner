"""An on/off switch: a sliding knob with the word On or Off beside it, so the state never rests on colour alone."""
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton

from pageturner.ui import theme
from pageturner.ui.widgets.common import plain


class Switch(QAbstractButton):
    def __init__(self, tip="", parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(tip)
        self.setAccessibleName(plain(tip))
        self.setFixedSize(self.sizeHint())

    def sizeHint(self):
        return QSize(64, 24)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on, live = self.isChecked(), self.isEnabled()
        track = QColor(theme.GOLD if on else theme.MUTED) if live else QColor(theme.DISABLED)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 2, 38, 20), 10, 10)
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(20 if on else 2, 4, 16, 16))
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#ffdd00"), 2))
            p.drawRoundedRect(QRectF(1, 1, 36, 22), 11, 11)
        f = QFont(self.font())
        f.setPointSize(9)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT if live else theme.DISABLED))
        p.drawText(QRectF(43, 0, 22, 24), Qt.AlignmentFlag.AlignVCenter, "On" if on else "Off")
