"""The capture controls, on one line: the big next-step button, a few secondary buttons, a 'More' menu, then the
setup choices as icon toggles (how photos are taken, how many pages per photo, overlap, how the text is read)."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QMenu, QPushButton, QSpinBox, QToolButton, QWidget

import deep_read
from ui import icons, theme

PRIMARY = {
    "no_book": ("Choose a piece", "Type or pick the piece reference in the Piece box at the top.", "next"),
    "phone": ("Check the phone", "The phone is not connected. Plug in the USB cable, unlock it and allow USB debugging, then click.", "phone"),
    "camera": ("Open the camera", "Opens the camera app on the phone for you.", "camera"),
    "ready": ("Start capturing", "Start watching the camera. In Automatic mode a photo is taken each time the page is turned and held still.", "play"),
    "auto": ("Pause  (P)", "Stop taking photos for a moment (e.g. while you sort out the documents), or when you are finished. Nothing is lost.", "pause"),
    "manual": ("Take photo (Space)", "Take a photo of the page now.", "camera"),
    "paused": ("Resume  (P)", "Carry on taking photos.", "play"),
    "problem": ("Retake page {page} (R)", "Put the page back under the camera and take it again. The bad photo is kept in _replaced.", "retake"),
    "retake_shoot": ("Retake {page} (Space)", "Take the replacement photo of page {page} now.", "camera"),
    "retake_wait": ("Cancel retake (R)", "Go back to capturing new pages without replacing this one.", "cancel"),
}


def _seg(options, icon_size=22):
    """Joined toggle buttons. options: [(icon, text, value, tooltip)]"""
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    g = QButtonGroup(w)
    btns = []
    rad = theme.RADIUS
    for i, (ic, text, value, tip) in enumerate(options):
        b = QPushButton(text)
        b.setIcon(icons.icon(ic, size=icon_size))
        b.setIconSize(QSize(icon_size, icon_size))
        b.setCheckable(True)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        r = f"{rad}px" if len(options) == 1 else (f"{rad}px 0 0 {rad}px" if i == 0 else f"0 {rad}px {rad}px 0" if i == len(options) - 1 else "0")
        pad = "6px 8px"
        b.setStyleSheet(f"QPushButton {{ border-radius: {r}; padding: {pad}; min-height: 28px; }}"
                        + ("" if i == 0 else " QPushButton { border-left: none; }"))
        g.addButton(b, i)
        lay.addWidget(b)
        btns.append((b, value))
    return w, g, btns


def _divider():
    d = QFrame()
    d.setFixedWidth(1)
    d.setStyleSheet(f"background: {theme.BORDER}; margin: 6px 0;")
    return d


class ActionBar(QFrame):
    focus_book = Signal()
    adjust_crop = Signal()

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setObjectName("panel")
        self.setStyleSheet("QPushButton, QToolButton { padding-left: 10px; padding-right: 10px; }")   # fits 1280 px
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(4)
        self.primary = QPushButton()
        self.primary.setObjectName("primary")
        self.primary.setMinimumHeight(50)
        self.primary.setFixedWidth(240)         # fixed: a longer label must not push the other buttons along
        self.primary.setIconSize(QSize(24, 24))
        self.primary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.primary.clicked.connect(self._primary)
        row.addWidget(self.primary)

        def btn(ic, text, tip, cb):
            b = QPushButton(text)
            b.setIcon(icons.icon(ic, size=20))
            b.setIconSize(QSize(20, 20))
            b.setMinimumHeight(42)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(cb)
            row.addWidget(b)
            return b
        self.take = btn("camera", "Take photo", "<b>Take photo now</b> (Space)<br>Takes a photo straight away, without waiting for the page to be still.", ctl.take_photo)
        self.retake = btn("retake", "Retake", "<b>Retake</b> (R)<br>Take the selected page again. Press again to cancel.", lambda: ctl.retake(ctl.sel))
        self.keep = btn("keep", "Keep", "<b>Keep as it is</b> (K)<br>The warning on the selected page is wrong, or good enough: clear it.", lambda: ctl.keep(ctl.sel))
        self.more = QToolButton()
        self.more.setIcon(icons.icon("more", size=20))
        self.more.setIconSize(QSize(20, 20))
        self.more.setMinimumSize(44, 42)
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.setToolTip("More fixes for the selected page: rotate, crop, read again, discard")
        m = QMenu(self.more)
        m.addAction(icons.icon("rotate"), "Rotate 90\u00b0", lambda: ctl.rotate(ctl.sel)).setToolTip("Turn the page a quarter turn clockwise")
        m.addAction(icons.icon("crop"), "Adjust crop\u2026", self.adjust_crop.emit)
        m.addAction(icons.icon("sync"), "Find the edges again", lambda: ctl.recrop(ctl.sel))
        m.addAction(icons.icon("photo"), "Use the whole photo (no crop)", lambda: ctl.recrop(ctl.sel, crop=False))
        m.addAction(icons.icon("text"), "Read the text again", lambda: ctl.reread(ctl.sel))
        m.addSeparator()
        m.addAction(icons.icon("delete"), "Discard page  (Del)", lambda: ctl.discard(ctl.sel))
        m.setToolTipsVisible(True)
        self.more.setMenu(m)
        row.addWidget(self.more)
        row.addWidget(_divider())

        # ---- setup, as icon toggles
        self.mode_w, self.mode_g, self.mode_b = _seg([
            ("auto", "Auto", False, "<b>Take photos automatically</b><br>A photo is taken by itself once you have turned the page and it is still."),
            ("keyboard", "Space", True, "<b>Take photos when I press Space</b><br>Only take a photo when you press Space or Take photo.")])
        row.addWidget(self.mode_w)
        self.lay_w, self.lay_g, self.lay_b = _seg([
            ("page1", "", None, "<b>1 page per photo</b>"),
            ("page_lr", "", "lr", "<b>2 pages side by side</b><br>An open book: each photo is split into a left page and a right page."),
            ("page_tb", "", "tb", "<b>2 pages stacked</b><br>Two pages one above the other: each photo is split into a top and a bottom page.")])
        row.addWidget(self.lay_w)
        self.ov = QSpinBox()
        self.ov.setRange(0, 25)
        self.ov.setSuffix("% overlap")
        self.ov.setFixedWidth(108)
        self.ov.setToolTip("<b>Overlap</b><br>How much of the middle to keep on both pages when splitting, so words at the fold are not lost.")
        row.addWidget(self.ov)
        # how the text is read: Off / Light / Deep (one choice for both readers)
        self.read_w, self.read_g, self.read_b = _seg([
            ("cancel", "Off", "off", "<b>Text reading off</b><br>Pages are not read, so there is no searching and no word-list "
                                     "matches. Shown in yellow so it is not missed."),
            ("text", "Light", "light", "<b>Light text reading</b><br>The fast reader reads each page within seconds of it being saved, "
                                       "for searching and word-list matches."),
            ("star", "Deep", "deep", "<b>Deep text reading</b><br>The fast reader, then a slower deep read of the hard parts "
                                     "(handwriting, form entries) in the background. Anything new it finds pops up.")], icon_size=18)
        self.read_off_btn = self.read_b[0][0]
        if deep_read.engine_paths(ctl.cfg) is None:
            deep_btn = self.read_b[2][0]
            deep_btn.setEnabled(False)
            deep_btn.setToolTip(deep_btn.toolTip() + "<br><br><b>Not installed.</b> Run <b>python tools/get_deep_reader.py</b> "
                                "(downloads about 2.3 GB) and restart.")
        row.addWidget(self.read_w)
        row.addStretch()

        self._load()
        self.mode_g.idClicked.connect(lambda i: self.ctl.set_option("manual_mode", self.mode_b[i][1]))
        self.lay_g.idClicked.connect(self._set_layout)
        self.ov.valueChanged.connect(lambda v: self.ctl.set_option("spread_overlap", round(v / 100, 4)))
        self.read_g.idClicked.connect(self._set_read)
        self.step = {"key": "no_book"}

    def _load(self):
        c = self.ctl.cfg
        self.mode_b[1 if c.get("manual_mode") else 0][0].setChecked(True)
        lay = c.get("spread_axis", "lr") if c.get("split_spread") else None
        for b, v in self.lay_b:
            b.setChecked(v == lay)
        self.ov.blockSignals(True)
        self.ov.setValue(int(round(c.get("spread_overlap", 0.03) * 100)))
        self.ov.blockSignals(False)
        self._show_read()
        self.ov.setEnabled(bool(c.get("split_spread")))

    def _set_read(self, i):
        self.ctl.set_text_level(self.read_b[i][1])
        self._show_read()

    def _show_read(self):
        """Tick the current text-reading choice; Off is shaded yellow when chosen, so it is not missed."""
        level = self.ctl.text_level()
        if level == "deep" and not self.read_b[2][0].isEnabled():
            level = "light"                      # the deep read is not installed: only the fast reader runs
        for b, v in self.read_b:
            b.setChecked(v == level)
        bg, fg = theme.MAYBE_HL
        off = self.read_off_btn
        base = off.styleSheet().split(" /*off*/")[0]
        if level == "off":
            off.setStyleSheet(base + f" /*off*/ QPushButton:checked {{ background: {bg}; color: {fg}; border-color: {bg}; }}")
            off.setIcon(icons.icon("cancel", fg, 18, checked_color=fg))
        else:
            off.setStyleSheet(base)
            off.setIcon(icons.icon("cancel", size=18))

    def _set_layout(self, i):
        v = self.lay_b[i][1]
        self.ctl.cfg["split_spread"] = v is not None
        if v:
            self.ctl.cfg["spread_axis"] = v
        self.ctl.set_option("split_spread", v is not None)
        self.ov.setEnabled(v is not None)

    def _primary(self):
        if self.step.get("key") == "no_book":
            self.focus_book.emit()
        else:
            self.ctl.primary()

    def apply_step(self, s):
        self.step = s
        k = s["key"]
        running = self.ctl.eng.running
        if k == "retake":
            k = "retake_shoot" if (self.ctl.cfg.get("manual_mode") or not running) else "retake_wait"
        label, tip, ic = PRIMARY.get(k, ("", "", ""))
        self.primary.setText("  " + label.format(page=s.get("page", "")))
        self.primary.setToolTip(tip.format(page=s.get("page", "")))
        self.primary.setIcon(icons.icon(ic, theme.ON_PRIMARY, 24) if ic else QIcon())
        has_pages = bool(self.ctl.pages)
        sel = self.ctl.page(self.ctl.sel)
        # everything always stays in place; what doesn't apply right now is greyed out
        self.take.setEnabled(bool(self.ctl.eng.prefix) and k not in ("no_book", "phone", "retake_shoot"))
        self.retake.setEnabled(has_pages and k not in ("problem", "retake_shoot", "retake_wait"))
        # any warning on the selected page can be cleared here, including "hard to read" / "maybe match"
        self.keep.setEnabled(bool(sel) and self.ctl.tile_level(sel) in ("problem", "check"))
        self.more.setEnabled(bool(sel))
        # a stray click shouldn't change how pages are split in the middle of a run: pause first
        locked = running and k == "auto"
        self.mode_w.setEnabled(not locked)
        self.lay_w.setEnabled(not locked)
        self.ov.setEnabled(not locked and bool(self.ctl.cfg.get("split_spread")))

    def refresh(self, *_):
        """Re-check which buttons apply, e.g. after another page is selected or a page's warning changes."""
        if getattr(self, "step", None):
            self.apply_step(self.step)

