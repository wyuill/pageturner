"""Phone status, in line with the live camera title: battery (icon and %), free storage and a very short status.
Click it to check the phone again."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel

from pageturner.ui import theme

ICON_H = 16


def _canvas(w, h):
    dpr = QGuiApplication.instance().devicePixelRatio() if QGuiApplication.instance() else 1.0
    pm = QPixmap(int(round(w * dpr)), int(round(h * dpr)))
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return pm, p


def battery_pixmap(pct, color, h=ICON_H):
    """A battery on its side, filled to pct (None = unknown: empty)."""
    w = h * 1.7
    pm, p = _canvas(w, h)
    lw = max(1.3, h / 11)
    body = QRectF(lw / 2, h * 0.18, w * 0.86 - lw, h * 0.64)
    p.setPen(QPen(QColor(color), lw))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(body, 2, 2)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    p.drawRect(QRectF(body.right() + lw / 2, h * 0.36, w * 0.1, h * 0.28))           # the nub
    if pct is not None:
        inner = body.adjusted(lw * 1.2, lw * 1.2, -lw * 1.2, -lw * 1.2)
        inner.setWidth(max(1.0, inner.width() * max(0, min(100, pct)) / 100))
        p.drawRect(inner)
    p.end()
    return pm


def storage_pixmap(color, h=ICON_H):
    """A memory card: a rectangle with one corner cut off."""
    w = h * 0.8
    pm, p = _canvas(w, h)
    lw = max(1.3, h / 11)
    l, t, r, b = lw / 2 + w * 0.08, lw / 2 + h * 0.05, w - lw / 2 - w * 0.08, h - lw / 2 - h * 0.05
    path = QPainterPath()
    path.moveTo(l + (r - l) * 0.38, t)
    path.lineTo(r, t)
    path.lineTo(r, b)
    path.lineTo(l, b)
    path.lineTo(l, t + (r - l) * 0.38)
    path.closeSubpath()
    p.setPen(QPen(QColor(color), lw))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    for i in range(3):                                                              # the contacts
        x = l + (r - l) * (0.45 + 0.17 * i)
        p.drawLine(x, t + h * 0.14, x, t + h * 0.3)
    p.end()
    return pm


class StatusLabel(QLabel):
    """Asks for room for the whole status, but on a narrow panel shows just its coloured dot (the tooltip has it all)."""

    def __init__(self):
        super().__init__()
        self.full = ""

    def set_full(self, text):
        self.full = text
        self.updateGeometry()
        self._fit()

    def _fit(self):
        fits = self.fontMetrics().horizontalAdvance(self.full) <= self.width() + 1
        self.setText(self.full if fits else self.full[:1])

    def sizeHint(self):
        h = super().sizeHint()
        h.setWidth(self.fontMetrics().horizontalAdvance(self.full) + 2)
        return h

    def minimumSizeHint(self):
        h = super().minimumSizeHint()
        h.setWidth(self.fontMetrics().horizontalAdvance(self.full[:1] or "\u25cf") + 2)
        return h

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit()


class PhoneChip(QFrame):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("phoneStatus")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(4)
        self.bat_icon, self.bat_text = QLabel(), QLabel()
        self.sto_icon, self.sto_text = QLabel(), QLabel()
        self.status = StatusLabel()
        for w in (self.bat_text, self.sto_text, self.status):
            f = w.font()
            f.setBold(True)
            w.setFont(f)
        for w in (self.bat_icon, self.bat_text):
            lay.addWidget(w)
        lay.addSpacing(10)
        for w in (self.sto_icon, self.sto_text):
            lay.addWidget(w)
        lay.addSpacing(10)
        lay.addWidget(self.status)
        self.update_info({})

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self.rect().contains(ev.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(ev)

    def update_info(self, i):
        conn = i.get("connected")
        bat, temp, free = i.get("battery"), i.get("temp"), i.get("free_gb")
        known = bool(conn)
        bat_lv = None if not known or bat is None else ("problem" if bat <= 10 else "check" if bat <= 20 else None)
        sto_lv = None if not known or free is None else ("problem" if free < 1 else "check" if free < 2 else None)

        bat_col = theme.level_color(bat_lv) if bat_lv else (theme.TEXT if known else theme.MUTED)
        self.bat_icon.setPixmap(battery_pixmap(bat if known else None, bat_col))
        self.bat_text.setText(f"{bat}" if known and bat is not None else "\u2013")
        self.bat_text.setStyleSheet(f"color: {bat_col}")

        sto_col = theme.level_color(sto_lv) if sto_lv else (theme.TEXT if known else theme.MUTED)
        self.sto_icon.setPixmap(storage_pixmap(sto_col))
        self.sto_text.setText(f"{free:g} GB" if known and free is not None else "\u2013")
        self.sto_text.setStyleSheet(f"color: {sto_col}")

        if conn is None:
            lv, text = "idle", "Checking\u2026"
        elif not conn:
            lv, text = "problem", "Not connected"
        elif i.get("camera") is False:
            lv, text = "check", "Open Camera"
        elif bat_lv or sto_lv:
            lv, text = "check", "Low battery" if bat_lv else "Low storage"
        else:
            lv, text = "ok", "Ready"
        col = theme.MUTED if lv == "idle" else theme.level_color(lv)
        self.status.set_full(f"\u25cf {text}")
        self.status.setStyleSheet(f"color: {col}")

        tip = ["<b>Phone</b>"]
        if conn:
            tip.append("Connected over USB.")
            tip.append("Camera app is open." if i.get("camera") else "<b>Camera app does not look open.</b>")
            if bat is not None:
                tip.append(f"Battery {bat}%" + (f", {temp}\u00b0C" if temp else ""))
            if free is not None:
                tip.append(f"{free:g} GB free for photos")
            tip.append("Click to check again.")
        elif conn is False:
            tip += ["Not found. To connect:", "1. Plug in the USB cable.", "2. Unlock the phone.",
                    "3. Tap <i>Allow</i> on the USB debugging prompt.", "Click to check again."]
        else:
            tip.append("Looking for the phone\u2026")
        self.setToolTip("<br>".join(tip))
