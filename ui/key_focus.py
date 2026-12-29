"""A yellow edge round the button, list or box that the keyboard is on, so the app can be used without a mouse.

Buttons have no focus mark of their own in this style, and a different border for each kind would move their text about. So one
see-through frame is laid over whichever has the keyboard. Not after a click: the mouse already says where you are."""
from PySide6.QtCore import QEvent, QObject, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSlider, QGraphicsView, QTabBar, QTextBrowser, QWidget)

KINDS = (QAbstractButton, QAbstractItemView, QAbstractSlider, QGraphicsView, QTabBar, QTextBrowser)     # boxes to type in have their own edge


class Ring(QWidget):
    """Drawn inside the edge of its parent, so it moves with it and is never cut off."""

    def __init__(self, on):
        super().__init__(on)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setGeometry(on.rect())
        self.show()
        self.raise_()

    def paintEvent(self, _e):
        p = QPainter(self)
        for col, wide, inset in (("#ffdd00", 3, 1.5), ("#0b0c0c", 1, 3.5)):       # dark inside the yellow: seen on white and on yellow
            p.setPen(QPen(QColor(col), wide, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap, Qt.PenJoinStyle.MiterJoin))
            p.drawRect(QRectF(self.rect()).adjusted(inset, inset, -inset, -inset))


class KeyFocus(QObject):
    def __init__(self, app, by_key):
        """by_key() -> whether the keyboard was used last."""
        super().__init__(app)
        self.on, self.ring, self.by_key = None, None, by_key
        app.focusChanged.connect(self._changed)

    def _changed(self, _old, new):
        self._clear()
        if isinstance(new, KINDS) and self.by_key():
            self.on, self.ring = new, Ring(new)
            new.installEventFilter(self)

    def _clear(self):
        on, ring, self.on, self.ring = self.on, self.ring, None, None
        for fn in (lambda: on.removeEventFilter(self), lambda: (ring.hide(), ring.deleteLater())):
            try:
                if on is not None:
                    fn()
            except RuntimeError:                     # it was closed, and the ring with it
                pass

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.Resize and self.ring is not None and obj is self.on:
            self.ring.setGeometry(obj.rect())
        elif e.type() == QEvent.Type.MouseButtonPress and obj is self.on:
            self._clear()
        return False
