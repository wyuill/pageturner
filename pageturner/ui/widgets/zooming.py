"""Zooming a picture drawn by hand (the map and the timeline): + and - buttons in its corner, a pinch with two fingers on a touch
screen or a touchpad. A widget using it has zoom_by(factor, at), at being a point in it."""
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtWidgets import QPinchGesture, QPushButton


class Zooming:
    def _zoom_setup(self):
        self.grabGesture(Qt.GestureType.PinchGesture)
        self._buttons = []
        for words, factor, tip in (("+", 1.5, "Zoom in"), ("\u2212", 1 / 1.5, "Zoom out")):
            b = QPushButton(words, self)
            b.setStyleSheet("min-width: 0; padding: 0; font-size: 16pt; font-weight: 600;")
            b.setFixedSize(32, 32)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setCursor(Qt.CursorShape.ArrowCursor)
            b.clicked.connect(lambda _c=False, f=factor: self.zoom_by(f, QPointF(self.width() / 2, self.height() / 2)))
            self._buttons.append(b)

    def _place_buttons(self, top):
        for i, b in enumerate(self._buttons):
            b.move(self.width() - 40, top + i * 36)

    def event(self, e):
        if e.type() == QEvent.Type.Gesture:
            pinch = e.gesture(Qt.GestureType.PinchGesture)
            if pinch:
                self._drag = None                    # two fingers are not a drag, nor a tap
                if pinch.changeFlags() & QPinchGesture.ChangeFlag.ScaleFactorChanged:
                    self.zoom_by(pinch.scaleFactor(), self.mapFromGlobal(pinch.centerPoint()))
                e.accept(pinch)
                return True
        if e.type() == QEvent.Type.NativeGesture and e.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            self.zoom_by(1 + e.value(), e.position())
            return True
        return super().event(e)
