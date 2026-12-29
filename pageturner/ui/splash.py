"""The logo, shown while PageTurner opens."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import QLabel

from pageturner.ui import theme

W, H, LOGO = 450, 435, 315


def picture():
    """The scaled logo with a transparent background."""
    dpr = QGuiApplication.primaryScreen().devicePixelRatio()
    logo = QPixmap(str(theme.LOGO))
    if not logo.isNull():
        logo = logo.scaled(
            round(LOGO * dpr),
            round(LOGO * dpr),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        logo.setDevicePixelRatio(dpr)
    return logo


class Splash(QLabel):
    """Not a QSplashScreen: that one waits a whole second for itself to appear."""

    def __init__(self):
        super().__init__(None, Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setPixmap(picture())
        self.setFixedSize(W, H)
        self.move(QGuiApplication.primaryScreen().availableGeometry().center() - self.rect().center())
