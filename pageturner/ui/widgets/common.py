"""Small shared pieces: panel frames, status lines, tag badges, the (i) help icon and icon buttons."""
import html
import re

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QAbstractButton, QFrame, QHBoxLayout, QLabel, QMenu, QProgressBar, QPushButton, QSizePolicy, QToolButton, QToolTip, QVBoxLayout

from pageturner.ui import icons, theme


class InfoIcon(QLabel):
    """An (i) with help text. Hover to read it, or tap / click it (tablets have no hover)."""

    def __init__(self, tip, parent=None):
        super().__init__(parent)
        if icons.available():
            self.setPixmap(icons.pixmap("info", theme.MUTED, 18))
        else:
            self.setText("\u24d8")
            self.setStyleSheet(f"color: {theme.MUTED}; font-size: 13pt;")
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.WhatsThisCursor)

    def mousePressEvent(self, e):
        QToolTip.showText(QCursor.pos(), self.toolTip(), self, self.rect(), 20000)
        e.accept()


def info_icon(tip):
    return InfoIcon(tip)


def small(b, left=7, right=None):
    """A button of the height of those in the headings and bars: as tall as a "chip"."""
    b.setStyleSheet(f"{type(b).__name__} {{ padding: 3px {left if right is None else right}px 3px {left}px; min-height: 22px; max-height: 22px; }}"
                    " QToolButton::menu-indicator { image: none; }")
    return b


def icon_button(name, tip, cb, checkable=False):
    b = QPushButton()
    b.setIcon(icons.icon(name, size=18))
    b.setIconSize(QSize(18, 18))
    b.setToolTip(tip)
    b.setAccessibleName(plain(tip))
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    small(b)
    b.setCheckable(checkable)
    if cb:
        (b.toggled if checkable else b.clicked).connect(cb)
    return b


class Corner(QObject):
    """A small button in the top right corner of text boxes, which keep a strip free for it. It brings up a bar, and is away while that is there."""
    WIDTH = 34

    def __init__(self, icon, tip, bar, *boxes, opened=None):
        super().__init__(boxes[0])
        self.bar, self.buttons = bar, {}
        for box in boxes:
            b = icon_button(icon, tip, opened or bar.show)
            b.setStyleSheet("QPushButton { padding: 2px; min-height: 20px; border: none; }")
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)             # what is being typed in stays so
            b.setParent(box)
            b.setFixedSize(28, 26)
            box.setViewportMargins(0, 0, self.WIDTH, 0)
            box.installEventFilter(self)
            self.buttons[box] = b
        bar.hide()
        bar.installEventFilter(self)
        self._fit()

    def _fit(self):
        for box, b in self.buttons.items():
            b.setVisible(self.bar.isHidden())
            b.move(box.viewport().geometry().right() + 4, 5)
            b.raise_()

    def eventFilter(self, _o, e):
        if e.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.ShowToParent, QEvent.Type.HideToParent, QEvent.Type.LayoutRequest):
            self._fit()
        return False


def more_button(tip, size=18):
    """A "..." button. Returns (button, its menu)."""
    b = QToolButton()
    b.setIcon(icons.icon("more", size=size))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setAccessibleName(plain(tip))
    b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    small(b)
    m = QMenu(b)
    m.setToolTipsVisible(True)
    b.setMenu(m)
    return b, m


def plain(tip):
    """The first line of a tooltip, without its formatting."""
    line = re.split(r"<br>|\n", tip.strip())[0]
    return html.unescape(re.sub(r"<[^>]+>", "", line)).strip().rstrip(".")


def name_buttons(top):
    """Give every button that has only a picture its tooltip as its name, for screen readers."""
    for b in top.findChildren(QAbstractButton):
        if not b.text() and not b.accessibleName() and b.toolTip():
            b.setAccessibleName(plain(b.toolTip()))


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
    l.setStyleSheet(f"color: {theme.MUTED}; font-size: 11.5pt;")
    return l


def badge(level, text):
    """A small GOV.UK-style tag: tinted background, bold word in the level's colour."""
    col, tint = theme.level_color(level), theme.level_tint(level)
    fg = "#005a30" if level in ("hit", "ok") else theme.TEXT
    if level == "maybe":                 # a solid yellow tag: pale yellow is too faint to notice
        tint, fg = col, theme.on(level)
    return f"<span style='background:{tint}; color:{fg}; font-weight:700'>&nbsp;{html.escape(text).replace(' ', '&nbsp;') if len(text) < 24 else html.escape(text)}&nbsp;</span>"


def eta_short(seconds):
    """The same for a progress bar: '(approx 4min)', '(approx 4hr 30min)'."""
    m = int(round(float(seconds or 0) / 60))
    h, m = divmod(max(m, 1), 60)
    return "(approx " + " ".join(x for x in (f"{h}hr" if h else "", f"{m}min" if m else "") if x) + ")"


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


class OneLine(QLabel):
    """A label that keeps its height and never pushes its panel wider: what does not fit is left off (it is all in the
    tooltip), so nothing around it moves as the text changes."""

    def __init__(self, height=24):
        super().__init__()
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def minimumSizeHint(self):
        return QSize(0, self.height())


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
        """idle (still working), ok (all done), off (not in use), disabled (turned off with its switch: pale yellow).
        The bar itself is a plain progress bar whatever the level; only "turned off" is coloured."""
        if level == self._level:
            return                      # restyling every second would be wasteful
        self._level = level
        track, edge, fill = theme.INPUT_BG, theme.BORDER, "#b3cde6"
        fg = theme.MUTED if level == "off" else theme.TEXT
        if level == "disabled":
            track, edge = "#fff9d6", "#c9a800"
        self.setStyleSheet(f"QProgressBar {{ background: {track}; border: 1px solid {edge}; border-radius: 0;"
                           f" max-height: 20px; color: {fg}; font-size: 9.5pt; font-weight: 600; }}"
                           f" QProgressBar::chunk {{ background: {fill}; border-radius: 0; }}")

    def show_progress(self, done, total, text, level):
        self.setMaximum(max(total, 1))
        self.setValue(min(done, max(total, 1)) if total else (1 if level == "ok" else 0))
        self.setFormat(text)
        self.set_state(level)
