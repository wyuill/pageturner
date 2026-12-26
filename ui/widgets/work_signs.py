"""The signs at the top right for what is going on in the background: reading, the deep read, finding names, translating.
A sign is bright, with a dot under it, while its work is going on. Hover (or tap) for how much is left of each."""
import html

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QToolTip, QWidget

from ui import icons, theme

SIGNS = {"read": "text", "deep": "deep", "names": "people", "translate": "translate"}
CELL = 30


class WorkSigns(QWidget):
    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.work = {}
        self.bright = True                       # the dots blink slowly
        self.setFixedSize(CELL * len(SIGNS), 38)
        self.setCursor(Qt.CursorShape.WhatsThisCursor)
        self.setAccessibleName("Work going on in the background")
        self.pics = {k: (icons.pixmap(ic, "#ffffff", 20), icons.pixmap(ic, "#6f777b", 20)) for k, ic in SIGNS.items()}
        self._blink = QTimer(self, interval=700, timeout=self._tick)
        ctl.work.connect(self.show_work)
        self.show_work(ctl.work_list())

    def sizeHint(self):
        return QSize(self.width(), self.height())

    def show_work(self, work):
        work = {w["key"]: w for w in work}
        if work != self.work:
            self.work = work
            self.setAccessibleDescription(". ".join(w["text"] for w in work.values()))
            if QToolTip.isVisible() and self.underMouse():
                self._tip()
            self.update()
        busy = any(w["on"] for w in work.values())
        if busy != self._blink.isActive():
            self._blink.start() if busy else self._blink.stop()

    def _tick(self):
        self.bright = not self.bright
        if self.isVisible():
            self.update()

    def status(self):
        """Everything, as the tooltip."""
        rows = "".join(f"<tr><td>{'<b>' if w['on'] else ''}{html.escape(w['text'])}{'</b>' if w['on'] else ''}</td></tr>" for w in self.work.values())
        return f"<b>In the background</b><table cellpadding=3 width=380>{rows}</table>The times are rough."

    def _tip(self):
        QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), self.status(), self, self.rect(), 20000)

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            self._tip()
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        self._tip()
        e.accept()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, k in enumerate(SIGNS):
            w = self.work.get(k, {"on": False, "off": False})
            x = i * CELL
            p.setOpacity(0.55 if w["off"] else 1.0)
            p.drawPixmap(x + 5, 5, self.pics[k][0 if w["on"] else 1])
            p.setOpacity(1.0)
            if w["on"]:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(theme.BRAND if self.bright else "#8a6a2e"))
                p.drawEllipse(QRectF(x + 12, 29, 6, 6))
