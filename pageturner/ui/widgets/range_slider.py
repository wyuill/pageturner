"""A slider with two handles, for the stretch of time looked at. It steps from one date that has something to the next, so that
empty years take no room. Drag a handle, or the stretch between them; with the keyboard, arrows move the end and Shift+arrows
the start."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from pageturner.ui import theme

R = 9           # of a handle, pixels


class RangeSlider(QWidget):
    changed = Signal()           # moved by you (not by set_range)

    own_drag = True

    def __init__(self, parent=None):
        super().__init__(parent)
        self.steps, self.lo, self.hi = 1, 0, 0
        self._grab = None
        self.setMinimumSize(160, 2 * R + 8)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("The stretch of time shown")

    def set_range(self, steps, lo=0, hi=None):
        self.steps = max(1, steps)
        self.hi = self.steps - 1 if hi is None else min(max(hi, 0), self.steps - 1)
        self.lo = min(max(lo, 0), self.hi)
        self.update()

    def full(self):
        return self.lo == 0 and self.hi == self.steps - 1

    def _x(self, i):
        return R + 1 + i / max(1, self.steps - 1) * (self.width() - 2 * R - 2)

    def _step(self, x):
        return min(self.steps - 1, max(0, round((x - R - 1) / max(1, self.width() - 2 * R - 2) * (self.steps - 1))))

    def paintEvent(self, _e):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        g.setPen(Qt.PenStyle.NoPen)
        g.setBrush(QColor(theme.BTN_HI))
        g.drawRoundedRect(QRectF(R, y - 3, self.width() - 2 * R, 6), 3, 3)
        g.setBrush(QColor(theme.GOLD))
        g.drawRect(QRectF(self._x(self.lo), y - 3, self._x(self.hi) - self._x(self.lo), 6))
        for i in (self.lo, self.hi):
            g.setBrush(QColor("#ffffff"))
            g.setPen(QPen(QColor(theme.TEXT if self.hasFocus() else theme.GOLD), 3))
            g.drawEllipse(QPointF(self._x(i), y), R - 1, R - 1)

    def _move(self, lo, hi):
        lo, hi = max(0, min(lo, self.steps - 1)), max(0, min(hi, self.steps - 1))
        if (lo, hi) != (self.lo, self.hi) and lo <= hi:
            self.lo, self.hi = lo, hi
            self.update()
            self.changed.emit()

    def mousePressEvent(self, e):
        x = e.position().x()
        a, b = self._x(self.lo), self._x(self.hi)
        if a + R < x < b - R:
            self._grab = ("both", self._step(x), self.lo, self.hi)
        else:           # the nearer handle; if they are on top of each other, the one that can go that way
            self._grab = ("lo" if abs(x - a) < abs(x - b) or (a == b and x < a) else "hi",)
            self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        if not self._grab:
            return
        at = self._step(e.position().x())
        if self._grab[0] == "lo":
            self._move(min(at, self.hi), self.hi)
        elif self._grab[0] == "hi":
            self._move(self.lo, max(at, self.lo))
        else:
            _w, start, lo, hi = self._grab
            by = max(-lo, min(at - start, self.steps - 1 - hi))
            self._move(lo + by, hi + by)

    def mouseReleaseEvent(self, _e):
        self._grab = None

    def keyPressEvent(self, e):
        by = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(e.key())
        if by is None:
            super().keyPressEvent(e)
        elif e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._move(min(self.lo + by, self.hi), self.hi)
        else:
            self._move(self.lo, max(self.hi + by, self.lo))
