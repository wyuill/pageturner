"""The signs at the top right for what is going on in the background: cropping again, reading, the deep read, finding names,
translating. A sign is white, with a dot under it, while its work is going on. Hover over them, or click (or tap), for a panel saying how
much is left of each, with a switch to pause the deep read, and a Stop button while pages are being cropped or read again."""
import html

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QPainter
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QToolTip, QVBoxLayout, QWidget

from pageturner.ui import icons, theme
from pageturner.ui.widgets.switch import Switch

SIGNS = {"crop": "crop", "read": "text", "deep": "deep", "names": "people", "translate": "translate"}
CELL = 30


class WorkPopup(QFrame):
    """What each sign says. Opened by a click it closes on a click anywhere else; opened by hovering, when the mouse leaves."""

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
        self.deep_row = QWidget()
        row = QHBoxLayout(self.deep_row)
        row.setContentsMargins(0, 2, 0, 2)
        self.deep = Switch("<b>Deep read</b><br>Off pauses it, for example while the computer is wanted for something else. What has been read stays, "
                           "and it carries on when you switch it on again.")
        self.deep.setFocusPolicy(Qt.FocusPolicy.NoFocus)         # Space must go on taking photos
        self.deep.clicked.connect(lambda on: ctl.pause_deep(not on))
        row.addWidget(QLabel("<b>Deep read</b>"))
        row.addWidget(self.deep)
        row.addStretch()
        lay.addWidget(self.deep_row)
        lay.addWidget(self.stop, 0, Qt.AlignmentFlag.AlignLeft)

    def show_work(self, text, can_stop):
        self.text.setText(text)
        s = self.ctl.redo_state()
        self.stop.setText("Stop reading again" if s and s["step"] == "read" else "Stop cropping again")
        self.stop.setVisible(can_stop)
        on = self.ctl.deep_switch()
        self.deep_row.setVisible(on is not None)
        self.deep.setChecked(bool(on))
        self.adjustSize()

    def open_at(self, sign, hovering):
        """Under the signs. hovering: it takes neither the keyboard nor the clicks meant for elsewhere."""
        self.hide()
        kind = Qt.WindowType.ToolTip if hovering else Qt.WindowType.Popup
        self.setWindowFlags(kind | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, hovering)
        self.adjustSize()
        self.move(sign.mapToGlobal(QPoint(sign.width() - self.width(), sign.height())))
        self.show()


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
        self._watch = QTimer(self, interval=300, timeout=self._leave)      # closes what hovering opened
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

    def open_panel(self, hovering=False):
        QToolTip.hideText()
        self.popup.show_work(self.status(), self.can_stop())
        self.popup.open_at(self, hovering)
        self._watch.start() if hovering else self._watch.stop()

    def _leave(self):
        """The mouse has gone from the signs and the panel, or PageTurner is no longer in front."""
        over = QRect(self.mapToGlobal(QPoint(0, 0)), self.size()).united(self.popup.geometry()).contains(QCursor.pos())
        if not over or QApplication.activeWindow() is None:
            self.popup.hide()
        if not self.popup.isVisible():
            self._watch.stop()

    def event(self, e):
        if e.type() == QEvent.Type.ToolTip:                  # the mouse has rested on the signs
            if not self.popup.isVisible():
                self.open_panel(hovering=True)
            return True
        return super().event(e)

    def mousePressEvent(self, e):
        self.open_panel()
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
