"""Help on touch screens and tablets, which have no hover: press and hold anything for a moment to see its tooltip.

The hold shows the help instead of pressing: the button is let go of without being clicked. Only touch and pen
presses count (they arrive as mouse presses that Qt or Windows made from the touch), so mouse users are unaffected."""
from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QAbstractButton, QApplication, QToolTip, QWidget

HOLD_MS = 600
SLOP = 14          # pixels a finger may wander before it counts as a drag


class TouchTips(QObject):
    def __init__(self, app):
        super().__init__(app)
        self.timer = QTimer(self, singleShot=True, interval=HOLD_MS, timeout=self._fire)
        self.widget, self.local, self.glob, self.swallow = None, QPoint(), QPoint(), None
        self.by_key = False              # the last thing used was the keyboard, not the mouse (for key_focus.py)
        app.installEventFilter(self)

    def eventFilter(self, obj, e):
        t = e.type()
        if t == QEvent.Type.KeyPress or t == QEvent.Type.MouseButtonPress:
            self.by_key = t == QEvent.Type.KeyPress
        if t == QEvent.Type.MouseButtonPress and isinstance(obj, QWidget) and obj.isWindow() is False:
            if e.source() != Qt.MouseEventSource.MouseEventNotSynthesized and e.button() == Qt.MouseButton.LeftButton:
                self.widget, self.local, self.glob = obj, e.position().toPoint(), e.globalPosition().toPoint()
                self.swallow = None
                self.timer.start()
        elif t == QEvent.Type.MouseMove and self.timer.isActive() and obj is self.widget:
            if (e.globalPosition().toPoint() - self.glob).manhattanLength() > SLOP:
                self.timer.stop()
        elif t == QEvent.Type.MouseButtonRelease:
            self.timer.stop()
            if self.swallow is not None and obj is self.swallow:
                self.swallow = None
                return True                              # the hold showed help: don't also press the button
        return False

    def _fire(self):
        w = self.widget
        if w is None:
            return
        try:
            QApplication.sendEvent(w, QHelpEvent(QEvent.Type.ToolTip, self.local, self.glob))
        except RuntimeError:                             # the widget went away
            return
        if QToolTip.isVisible():
            self.swallow = w
            b = w if isinstance(w, QAbstractButton) else None
            if b is not None:
                b.setDown(False)
