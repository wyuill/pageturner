"""Small icons. Most come from the Windows icon font (Segoe Fluent Icons on Windows 11, Segoe MDL2 Assets on 10);
the page-layout pictures are drawn. icon() gives a QIcon that turns white/accent when its button is checked and
grey when disabled, so it always matches the button text."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QIcon, QPainter, QPen, QPixmap

from pageturner.ui import theme

GLYPH = {
    "camera": 0xE722, "retake": 0xE72C, "keep": 0xE73E, "more": 0xE712, "stop": 0xE71A, "play": 0xE768,
    "pause": 0xE769, "rotate": 0xE7AD, "crop": 0xE7A8, "export": 0xE896, "expand": 0xE740, "delete": 0xE74D,
    "text": 0xE8D2, "auto": 0xE945, "keyboard": 0xE765, "settings": 0xE713, "help": 0xE897, "warn": 0xE7BA,
    "error": 0xE783, "info": 0xE946, "done": 0xE930, "star": 0xE735, "undo": 0xE7A7, "phone": 0xE8EA,
    "search": 0xE721, "folder": 0xE8B7, "photo": 0xE91B, "zoom": 0xE71E, "cancel": 0xE711, "sync": 0xE895,
    "lines": 0xE8E4, "back": 0xE72B, "next": 0xE72A, "whole": 0xE7C3,
    "brightness": 0xE706, "highlight": 0xE7E6, "copy": 0xE8C8, "cite": 0xE9B2, "tag": 0xE8EC, "findings": 0xE70B, "map": 0xE707,
    "people": 0xE716, "translate": 0xE8C1, "minus": 0xE738, "plus": 0xE710, "up": 0xE70E, "down": 0xE70D, "edit": 0xE70F,
    "bold": 0xE8DD, "italic": 0xE8DB, "list": 0xE8FD, "link": 0xE71B,
}
DRAWN = ("page_auto", "page1", "page_lr", "page_tb", "network", "deep", "area", "heading", "numbers", "table", "maybe")
_font = None


def _family():
    global _font
    if _font is None:
        fams = set(QFontDatabase.families())
        _font = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), "")
    return _font


def available():
    return bool(_family())


def _draw(p, name, col, s):
    pen = QPen(QColor(col), max(1.4, s / 14))
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    m = s * 0.14
    if name == "page1":
        r = QRectF(s * 0.28, m, s * 0.44, s - 2 * m)
        p.drawRect(r)
        for i in range(3):
            y = r.top() + r.height() * (0.28 + 0.2 * i)
            p.drawLine(r.left() + r.width() * 0.22, y, r.right() - r.width() * 0.22, y)
    elif name == "page_auto":                        # one page that may be two
        r = QRectF(s * 0.24, m, s * 0.52, s - 2 * m)
        p.drawRect(r)
        for x in (0.32, 0.46, 0.60):
            p.drawLine(QPointF(s * x, s * 0.5), QPointF(s * (x + 0.08), s * 0.5))
    elif name == "page_lr":
        for x in (s * 0.08, s * 0.52):
            r = QRectF(x, s * 0.2, s * 0.4, s * 0.6)
            p.drawRect(r)
            for i in range(2):
                y = r.top() + r.height() * (0.35 + 0.25 * i)
                p.drawLine(r.left() + r.width() * 0.22, y, r.right() - r.width() * 0.22, y)
    elif name == "network":
        a, b, c = QPointF(s * 0.24, s * 0.3), QPointF(s * 0.78, s * 0.24), QPointF(s * 0.52, s * 0.78)
        for u, v in ((a, b), (b, c), (c, a)):
            p.drawLine(u, v)
        p.setBrush(QColor(col))
        for u in (a, b, c):
            p.drawEllipse(u, s * 0.11, s * 0.11)
    elif name == "area":                            # a box being drawn round some writing
        pen.setStyle(Qt.PenStyle.CustomDashLine)
        pen.setDashPattern([2.2, 1.6])
        p.setPen(pen)
        p.drawRect(QRectF(s * 0.1, s * 0.18, s * 0.8, s * 0.64))
        p.setPen(QPen(QColor(col), max(1.4, s / 14)))
        for y, to in ((0.41, 0.72), (0.6, 0.56)):
            p.drawLine(QPointF(s * 0.27, s * y), QPointF(s * to, s * y))
    elif name in ("heading", "numbers"):
        f = QFont(theme.FONT.split(",")[0].strip('" '))
        f.setBold(True)
        f.setPixelSize(round(s * (.8 if name == "heading" else .42)))
        p.setFont(f)
        if name == "heading":
            p.drawText(QRectF(0, 0, s, s), Qt.AlignmentFlag.AlignCenter, "H")
        for k, y in enumerate((.26, .74)) if name == "numbers" else ():
            p.drawText(QRectF(0, s * (y - .25), s * .34, s * .5), Qt.AlignmentFlag.AlignCenter, str(k + 1))
            p.drawLine(QPointF(s * .42, s * y), QPointF(s * .92, s * y))
    elif name == "table":
        p.drawRect(QRectF(s * .1, s * .18, s * .8, s * .64))
        p.drawLine(QPointF(s * .1, s * .4), QPointF(s * .9, s * .4))
        p.drawLine(QPointF(s * .5, s * .18), QPointF(s * .5, s * .82))
    elif name == "maybe":                           # the ? of a maybe match, on its yellow
        p.fillRect(QRectF(s * .06, s * .06, s * .88, s * .88), QColor(col))
        f = QFont(theme.FONT.split(",")[0].strip('" '))
        f.setBold(True)
        f.setPixelSize(round(s * .8))
        p.setFont(f)
        p.setPen(QColor(theme.on("maybe") if col == theme.level_color("maybe") else "white"))
        p.drawText(QRectF(0, 0, s, s), Qt.AlignmentFlag.AlignCenter, "?")
    elif name == "deep":                            # the deep read's diamond
        p.setBrush(QColor(col))
        p.drawPolygon([QPointF(s * 0.5, s * 0.16), QPointF(s * 0.84, s * 0.5), QPointF(s * 0.5, s * 0.84), QPointF(s * 0.16, s * 0.5)])
    elif name == "page_tb":
        for y in (s * 0.08, s * 0.52):
            r = QRectF(s * 0.2, y, s * 0.6, s * 0.4)
            p.drawRect(r)
            p.drawLine(r.left() + r.width() * 0.2, r.center().y(), r.right() - r.width() * 0.2, r.center().y())


def pixmap(name, color=None, size=20):
    """size in device-independent pixels."""
    dpr = QGuiApplication.instance().devicePixelRatio() if QGuiApplication.instance() else 1.0
    px = int(round(size * dpr))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    col = color or theme.TEXT
    if name == "rotate_back":                  # the turning arrow, the other way round
        p.translate(px, 0)
        p.scale(-1, 1)
        name = "rotate"
    if name in DRAWN:
        _draw(p, name, col, px)
    elif name in GLYPH and _family():
        f = QFont(_family())
        f.setPixelSize(int(px * 0.82))
        p.setFont(f)
        p.setPen(QColor(col))
        p.drawText(QRectF(0, 0, px, px), Qt.AlignmentFlag.AlignCenter, chr(GLYPH[name]))
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def icon(name, color=None, size=20, checked_color=None):
    ic = QIcon()
    ic.addPixmap(pixmap(name, color, size), QIcon.Mode.Normal, QIcon.State.Off)
    ic.addPixmap(pixmap(name, checked_color or theme.CHECKED_TEXT, size), QIcon.Mode.Normal, QIcon.State.On)
    ic.addPixmap(pixmap(name, theme.DISABLED, size), QIcon.Mode.Disabled, QIcon.State.Off)
    ic.addPixmap(pixmap(name, theme.TEXT, size), QIcon.Mode.Disabled, QIcon.State.On)   # chosen but locked
    return ic


def glyph(name):
    """The character for a font icon, for use in rich text / painted labels with font_family()."""
    return chr(GLYPH[name]) if name in GLYPH and _family() else ""


def font_family():
    return _family()
