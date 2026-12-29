"""The signs at the top right for what is going on in the background: cropping again, reading, the deep read, finding names,
translating. A sign is white, with a dot under it, while its work is going on. Hover for how much is left of each; click (or tap)
for the same in a pop-up, with a Stop button while pages are being cropped or read again."""
import html

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QToolTip, QVBoxLayout, QWidget

from pageturner.ui import icons, theme

SIGNS = {"crop": "crop", "read": "text", "deep": "deep", "names": "people", "translate": "translate"}
CELL = 30


class WorkPopup(QFrame):
    """What each sign says. Clicking anywhere else closes it."""

    def __init__(self, ctl, parent):
        super().__init__(parent, Qt.WindowType.Popup)
        self.ctl = ctl
        self.setObjectName("workPopup")
        self.setStyleSheet(f"QFrame#workPopup {{ background: #ffffff; border: 2px solid {theme.TEXT}; }}"
                           f"QFrame#workPopup QLabel {{ color: {theme.TEXT}; background: transparent; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 12)
        self.text = QLabel()
        self.stop = QPushButton()
        self.stop.setToolTip("Stop after the one it is on. Those not done yet can be done another time.")
        self.stop.clicked.connect(ctl.stop_redoing)
        lay.addWidget(self.text)
        lay.addWidget(self.stop, 0, Qt.AlignmentFlag.AlignLeft)

    def show_work(self, text, can_stop):
        self.text.setText(text)
        s = self.ctl.redo_state()
        self.stop.setText("Stop reading again" if s and s["step"] == "read" else "Stop cropping again")
        self.stop.setVisible(can_stop)
        self.adjustSize()


class WorkSigns(QWidget):
    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.popup = WorkPopup(ctl, self)
        self.work = {}
        self.bright = True                       # the dots blink slowly
        self.setFixedSize(CELL * len(SIGNS), 38)
        self.setCursor(Qt.CursorShape.WhatsThisCursor)
        self.setAccessibleName("Work going on in the background")
        self.pics = {k: (icons.pixmap(ic, "#ffffff", 20), icons.pixmap(ic, "#b1b4b6", 20)) for k, ic in SIGNS.items()}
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
            if self.popup.isVisible():
                self.popup.show_work(self.status(), self.can_stop())
            elif QToolTip.isVisible() and self.underMouse():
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

    def can_stop(self):
        return any(w.get("stop") for w in self.work.values())

    def _tip(self):
        text = self.status() + (" <b>Click to stop it.</b>" if self.can_stop() else "")
        QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), text, self, self.rect(), 20000)

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:
            self._tip()
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        QToolTip.hideText()
        self.popup.show_work(self.status(), self.can_stop())
        self.popup.move(self.mapToGlobal(QPoint(self.width() - self.popup.width(), self.height())))
        self.popup.show()
        e.accept()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, k in enumerate(SIGNS):
            w = self.work.get(k, {"on": False, "off": False})
            x = i * CELL
            p.setOpacity(0.6 if w["off"] else 1.0)
            p.drawPixmap(x + 5, 5, self.pics[k][0 if w["on"] else 1])
            p.setOpacity(1.0)
            if w["on"]:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(theme.BRAND if self.bright else "#8a6a2e"))
                p.drawEllipse(QRectF(x + 12, 29, 6, 6))
