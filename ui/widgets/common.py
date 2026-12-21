"""Small shared pieces: panel frames, status lines, tag badges, the (i) help icon and icon buttons."""
import html

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton, QToolTip, QVBoxLayout

from ui import icons, theme


class InfoIcon(QLabel):
    """An (i) with help text. Hover to read it, or tap / click it (tablets have no hover)."""

    def __init__(self, tip, parent=None):
        super().__init__(parent)
        if icons.available():
            self.setPixmap(icons.pixmap("info", theme.MUTED, 18))
        else:
            self.setText("\u24d8")
            self.setStyleSheet(f"color: {theme.MUTED}; font-size: 12pt;")
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.WhatsThisCursor)

    def mousePressEvent(self, e):
        QToolTip.showText(QCursor.pos(), self.toolTip(), self, self.rect(), 20000)
        e.accept()


def info_icon(tip):
    return InfoIcon(tip)


def icon_button(name, tip, cb, checkable=False):
    b = QPushButton()
    b.setIcon(icons.icon(name, size=18))
    b.setIconSize(QSize(18, 18))
    b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet("QPushButton { padding: 3px 7px; min-height: 22px; }")
    b.setCheckable(checkable)
    if cb:
        (b.toggled if checkable else b.clicked).connect(cb)
    return b


def panel(title, tip):
    """A titled panel frame. Returns (frame, body layout, header layout, title label)."""
    f = QFrame()
    f.setObjectName("panel")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(12, 8, 12, 8)
    lay.setSpacing(4)
    head = QHBoxLayout()
    head.setSpacing(6)
    t = QLabel(title)
    t.setObjectName("panelTitle")
    head.addWidget(t)
    if tip:
        head.addWidget(info_icon(tip))
    head.addStretch()
    lay.addLayout(head)
    return f, lay, head, t


def status_label():
    l = QLabel()
    l.setStyleSheet("font-size: 13pt; font-weight: 700;")
    l.setMinimumHeight(26)
    return l


def set_status(label, level, text):
    if level == "maybe":                 # yellow text can't be read on white, so show it as a yellow highlight
        label.setText(f"<span style='background:{theme.level_color(level)}; color:{theme.on(level)};'>"
                      f"&nbsp;?&nbsp; {html.escape(text)}&nbsp;</span>")
        label.setStyleSheet("font-size: 13pt; font-weight: 700;")
        return
    col = theme.level_color(level) if level in ("problem", "check", "ok", "hit") else theme.MUTED
    icon = theme.LEVELS[level][2] if level in ("problem", "check", "ok", "hit") else ""
    label.setText(f"{icon}  {text}" if icon else text)
    label.setStyleSheet(f"font-size: 13pt; font-weight: 700; color: {col};")


def line_label():
    """A one-line rich-text label for tag badges."""
    l = QLabel()
    l.setTextFormat(Qt.TextFormat.RichText)
    l.setMinimumHeight(22)
    l.setStyleSheet(f"color: {theme.MUTED}; font-size: 10.5pt;")
    return l


def badge(level, text):
    """A small GOV.UK-style tag: tinted background, bold word in the level's colour."""
    col, tint = theme.level_color(level), theme.level_tint(level)
    fg = theme.TEXT if not theme.DARK else col
    if level in ("hit", "ok") and not theme.DARK:
        fg = "#005a30"
    if level == "maybe":                 # a solid yellow tag: pale yellow is too faint to notice
        tint, fg = col, theme.on(level)
    return f"<span style='background:{tint}; color:{fg}; font-weight:700'>&nbsp;{html.escape(text)}&nbsp;</span>"


def eta_text(seconds):
    """A rough, friendly time: 'under a minute', 'about 4 min', 'about 1 h 20 min'."""
    s = float(seconds or 0)
    if s < 60:
        return "under a minute"
    m = int(round(s / 60))
    if m < 60:
        return f"about {m} min"
    h, m = divmod(m, 60)
    return f"about {h} h {m} min" if m else f"about {h} h"


def ordinal(k):
    return f"{k}{'th' if 10 <= k % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(k % 10, 'th')}"


class QueueBar(QProgressBar):
    """A slim labelled progress bar for the reading backlog (text drawn on the bar)."""

    def __init__(self, tip=""):
        super().__init__()
        self.setTextVisible(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(20)
        self.setToolTip(tip)
        self._level = None
        self.set_state("idle")

    def set_state(self, level):
        """idle (still working), ok (all done), off (not in use), disabled (turned off in Settings: yellow)."""
        if level == self._level:
            return                      # restyling every second would be wasteful
        self._level = level
        if level == "disabled":
            bg, fg = theme.MAYBE_HL
            self.setStyleSheet(f"QProgressBar {{ background: {bg}; border: 1px solid {bg}; border-radius: 3px;"
                               f" max-height: 20px; color: {fg}; font-size: 9pt; font-weight: 600; }}"
                               f" QProgressBar::chunk {{ background: transparent; }}")
            return
        chunk = {"ok": theme.level_tint("ok"), "off": theme.PANEL2}.get(level, theme.level_tint("info"))
        edge = {"ok": theme.level_color("ok"), "off": theme.BORDER}.get(level, theme.level_color("info"))
        fg = theme.MUTED if level == "off" else theme.TEXT
        self.setStyleSheet(f"QProgressBar {{ background: {theme.PANEL}; border: 1px solid {edge}; border-radius: 3px;"
                           f" max-height: 20px; color: {fg}; font-size: 9pt; font-weight: 600; }}"
                           f" QProgressBar::chunk {{ background: {chunk}; border-radius: 2px; }}")

    def show_progress(self, done, total, text, level):
        self.setMaximum(max(total, 1))
        self.setValue(min(done, max(total, 1)) if total else (1 if level == "ok" else 0))
        self.setFormat(text)
        self.set_state(level)
