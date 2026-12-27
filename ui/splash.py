"""The logo, shown while PageTurner opens."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QLabel

from ui import theme

W, H, LOGO = 300, 290, 210


def picture():
    """The logo and "Opening..." on a white card."""
    dpr = QGuiApplication.primaryScreen().devicePixelRatio()
    pm = QPixmap(round(W * dpr), round(H * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(QColor("#ffffff"))
    p = QPainter(pm)
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    p.setPen(QPen(QColor(theme.BORDER), 2))
    p.drawRect(QRectF(1, 1, W - 2, H - 2))
    logo = QPixmap(str(theme.LOGO))
    if not logo.isNull():
        logo = logo.scaled(round(LOGO * dpr), round(LOGO * dpr), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        logo.setDevicePixelRatio(dpr)
        p.drawPixmap(round((W - LOGO) / 2), 24, logo)
    f = QFont(QGuiApplication.font())
    f.setPointSizeF(13)
    p.setFont(f)
    p.setPen(QColor(theme.TEXT))
    p.drawText(QRectF(0, LOGO + 32, W, 34), Qt.AlignmentFlag.AlignCenter, "Opening\u2026")          # the name is in the logo
    p.end()
    return pm


class Splash(QLabel):
    """Not a QSplashScreen: that one waits a whole second for itself to appear."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setPixmap(picture())
        self.setFixedSize(W, H)
        self.move(QGuiApplication.primaryScreen().availableGeometry().center() - self.rect().center())
