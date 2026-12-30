"""The big status strip under the header. Red problems are large, sticky and carry their own buttons."""
from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton

from pageturner.ui import theme


class Banner(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(64)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(22, 6, 16, 6)
        lay.setSpacing(14)
        self.icon = QLabel()
        self.icon.setStyleSheet("font-size: 26pt; font-weight: 800; background: transparent;")
        self.text = QLabel()
        self.text.setStyleSheet("font-size: 18.5pt; font-weight: 700; background: transparent;")
        self.text.setWordWrap(False)
        lay.addWidget(self.icon)
        lay.addWidget(self.text, 1)
        self.btns = []
        self._bg = QColor(theme.PANEL2)
        self._level = None
        self.anim = QPropertyAnimation(self, b"flash", self)
        self.anim.setDuration(1400)
        self.anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        self.set_state("idle", "Starting...")

    # animated background brightness for the attention pulse
    def _get_flash(self):
        return 0.0

    def _set_flash(self, v):
        base = QColor(self._bg)
        c = base.lighter(int(100 + 45 * v))
        self._paint(c)

    flash = Property(float, _get_flash, _set_flash)

    def _paint(self, bg):
        fg = theme.BANNER.get(self._level, theme.BANNER["idle"])[1]
        # GOV.UK notification style: a strong left edge in the level colour when the background is quiet
        edge = theme.level_color(self._level) if self._level in ("idle", "info", "ok") and \
            bg.name().lower() == "#ffffff" else bg.name()
        self.setStyleSheet(f"Banner {{ background: {bg.name()}; border: none; border-left: 10px solid {edge};"
                           f" border-bottom: 1px solid {theme.BORDER}; }} QLabel {{ color: {fg}; }}")

    def set_state(self, level, text, actions=(), tooltip=""):
        """actions: [(label, callback, object_name)]"""
        icon = theme.LEVELS.get(level, theme.LEVELS["idle"])[2]
        bg, fg = theme.BANNER.get(level, theme.BANNER["idle"])
        new_problem = level == "problem" and (self._level != "problem" or text != self.text.text())
        self._level, self._bg = level, QColor(bg)
        self._paint(self._bg)
        self.icon.setText(icon if level in ("problem", "check", "ok") else "")
        self.icon.setVisible(level in ("problem", "check", "ok"))
        self.text.setText(text)
        self.text.setToolTip(tooltip)
        self.setToolTip(tooltip)
        for b in self.btns:
            b.hide()
            b.deleteLater()
        self.btns = []
        for label, cb, name in actions:
            b = QPushButton(label)
            b.setObjectName(name or "")
            b.setMinimumHeight(44)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            if level in ("problem", "check") or (level in ("info", "ok") and fg == "white"):
                # on a strong colour: a white button for the main action, an outlined one for the other
                if name:
                    b.setStyleSheet(f"QPushButton {{ background: white; color: {theme.level_color(level) if level != 'check' else '#0b0c0c'};"
                                    f" border: none; border-bottom: 3px solid rgba(0,0,0,0.45); font-weight: 800; padding: 6px 20px; min-height: 29px; max-height: 29px; }}"
                                    " QPushButton:hover { background: #f3f2f1; }")
                else:
                    b.setStyleSheet(f"QPushButton {{ background: rgba(0,0,0,0.18); color: {fg}; border: 2px solid {fg};"
                                    " font-weight: 700; padding: 6px 18px; min-height: 28px; max-height: 28px; } QPushButton:hover { background: rgba(0,0,0,0.32); }")
            b.clicked.connect(cb)
            self.layout().addWidget(b)
            self.btns.append(b)
        if new_problem:
            self.anim.stop()
            self.anim.setStartValue(0.0)
            self.anim.setKeyValueAt(0.25, 1.0)
            self.anim.setKeyValueAt(0.5, 0.0)
            self.anim.setKeyValueAt(0.75, 1.0)
            self.anim.setEndValue(0.0)
            self.anim.start()
