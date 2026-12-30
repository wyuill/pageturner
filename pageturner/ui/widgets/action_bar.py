"""The capture controls: the big next-step button, and beside it two rows. Above, what to do with a page, a 'More' menu and "I've finished"; below, the
setup choices as icon toggles (how photos are taken, how many pages per photo, overlap). On a narrow window the page choices lose their words."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QMenu, QPushButton, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget

from pageturner import waiting
from pageturner.ui import icons, theme
from pageturner.ui.split_dialog import split
from pageturner.ui.widgets.common import plain

PRIMARY = {
    "no_book": ("Choose a piece", "Type or pick the piece reference in the Piece box at the top.", "next"),
    "phone": ("Check the phone", "The phone is not connected. Plug in the USB cable, unlock it and allow USB debugging, then click.", "phone"),
    "camera": ("Open the camera", "Opens the camera app on the phone for you.", "camera"),
    "ready": ("Start capturing", "Start watching the camera. In Automatic mode a photo is taken each time the page is turned and held still.", "play"),
    "auto": ("Pause  (P)", "Stop taking photos for a moment (e.g. while you sort out the documents), or when you are finished. Nothing is lost.", "pause"),
    "manual": ("Take photo (Space)", "Take a photo of the page now.", "camera"),
    "paused": ("Resume  (P)", "Carry on taking photos.", "play"),
    "problem": ("Retake page {page} (R)", "Put the page back under the camera and take it again. The bad photo is kept in _replaced.", "retake"),
    "copy": ("Copy it again (Space)", "The photo was taken but has not been copied from the phone. Plug the phone in and unlock it, then copy it again.", "phone"),
    "retake_shoot": ("Retake {page} (Space)", "Take the replacement photo of page {page} now.", "camera"),
    "retake_wait": ("Cancel retake (R)", "Go back to capturing new pages without replacing this one.", "cancel"),
}


PAGES = ("1 or 2", "1 page", "2 L/R", "2 T/B")          # the first is only there if you chose it in Settings
# what gives way as the window narrows: the page choices' words, the overlap's word and at last the words for how photos are taken
MODES, NONE = ("Auto", "Space"), ("", "", "", "")
FITS = ((PAGES, "% overlap", MODES), ((PAGES[0], "1", *PAGES[2:]), "% overlap", MODES), ((PAGES[0], "1", *PAGES[2:]), "%", MODES), (NONE, "%", MODES),
        (NONE, "%", ("", "")))


def seg(options, icon_size=22, height=28):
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
        if ic:
            b.setIcon(icons.icon(ic, size=icon_size))
            b.setIconSize(QSize(icon_size, icon_size))
        b.setCheckable(True)
        b.setToolTip(tip)
        b.setAccessibleName(plain(tip))          # it may lose its words
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        r = f"{rad}px" if len(options) == 1 else (f"{rad}px 0 0 {rad}px" if i == 0 else f"0 {rad}px {rad}px 0" if i == len(options) - 1 else "0")
        pad = "6px 8px"
        b.setStyleSheet(f"QPushButton {{ border-radius: {r}; padding: {pad}; min-height: {height}px; }}"
                        + ("" if i == 0 else " QPushButton { border-left: 1px solid white; }"))
        g.addButton(b, i)
        lay.addWidget(b)
        btns.append((b, value))
    return w, g, btns


class Stepper(QWidget):
    """A number with big - and + buttons (a spin box's own arrows are too small to hit)."""

    def __init__(self, lo, hi, suffix, tip):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.box = QSpinBox()
        self.box.setRange(lo, hi)
        self.box.setSuffix(suffix)
        self.box.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.box.setStyleSheet("QSpinBox { padding: 5px 2px; }")           # no room is needed for arrows
        self.box.setFixedHeight(38)
        self.box.setToolTip(tip)
        for icon, d, name in (("minus", -1, "Less"), ("plus", 1, "More")):
            b = QPushButton()
            b.setIcon(icons.icon(icon, size=16))
            b.setFixedSize(38, 38)
            b.setAutoRepeat(True)
            b.setToolTip(f"{name} overlap")
            b.setAccessibleName(f"{name} overlap")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)             # Space must go on taking photos
            b.clicked.connect(lambda _c=False, d=d: self.box.setValue(self.box.value() + d))
            lay.addWidget(b)
            if d < 0:
                lay.addWidget(self.box)


def _divider():
    d = QFrame()
    d.setFixedWidth(1)
    d.setStyleSheet(f"background: {theme.BORDER}; margin: 6px 0;")
    return d


class ActionBar(QFrame):
    focus_book = Signal()
    adjust_crop = Signal()
    add_photos = Signal()
    finished = Signal()

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl, self.needs, self.room = ctl, [], 0
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setObjectName("toolbar")
        self.setStyleSheet("QPushButton, QToolButton { padding-left: 10px; padding-right: 10px; }")   # fits 1280 px
        whole = QHBoxLayout(self)
        whole.setContentsMargins(8, 7, 8, 7)
        whole.setSpacing(8)
        rows = QVBoxLayout()
        rows.setSpacing(5)
        row, low = QHBoxLayout(), QHBoxLayout()
        for r in (row, low):
            r.setSpacing(4)
            rows.addLayout(r)
        self.primary = QPushButton()
        self.primary.setObjectName("primary")
        self.primary.setProperty("big", True)     # the one to press next
        self.primary.setFixedWidth(240)         # fixed: a longer label must not push the other buttons along
        self.primary.setIconSize(QSize(24, 24))
        self.primary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.primary.clicked.connect(self._primary)
        self.primary.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)       # as high as the two rows
        whole.addWidget(self.primary)
        whole.addLayout(rows)

        def btn(ic, text, tip, cb):
            b = QPushButton(text)
            b.setIcon(icons.icon(ic, size=20))
            b.setIconSize(QSize(20, 20))
            b.setFixedHeight(40)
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
        self.more.setMinimumWidth(44)
        self.more.setFixedHeight(40)
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more.setToolTip("<b>More</b><br>For the selected page: adjust the crop or undo it, find the edges again, split it, read it again. For the piece: add photos you already have.")
        m = QMenu(self.more)
        m.addAction(icons.icon("crop"), "Adjust crop\u2026", self.adjust_crop.emit)
        self.whole = m.addAction(icons.icon("photo"), "Use the whole photo", lambda: (ctl.toggle_crop(ctl.sel), self.refresh()))
        m.addAction(icons.icon("sync"), "Find the edges again", lambda: ctl.recrop(ctl.sel))
        m.addAction(icons.icon("expand"), "Crop to the whole open file", lambda: ctl.recrop(ctl.sel, whole_file=True))
        self.split = m.addAction(icons.icon("page_tb"), "Split into two pages\u2026", lambda: split(ctl, ctl.sel, self))
        self.join = m.addAction(icons.icon("page1"), "Make it one page again", lambda: ctl.join_page(ctl.sel))
        m.aboutToShow.connect(lambda: (self.split.setVisible(ctl.can_split(ctl.sel)), self.join.setVisible(ctl.can_join(ctl.sel))))
        m.addAction(icons.icon("text"), "Read the text again", lambda: ctl.reread(ctl.sel))
        of_page = [a for a in m.actions() if not a.isSeparator()]
        m.addSeparator()
        self.add = m.addAction(icons.icon("photo"), "Add photos from this computer\u2026", self.add_photos.emit)
        self.copy_left = m.addAction(icons.icon("phone"), "Copy photos not saved yet", lambda: ctl.copy_again())
        m.aboutToShow.connect(lambda: [a.setEnabled(ctl.sel in ctl.pages) for a in of_page])
        m.aboutToShow.connect(lambda: (self.add.setEnabled(bool(ctl.eng.prefix) and not ctl.redetecting),
                                       self.copy_left.setVisible(bool(waiting.everywhere(ctl.cfg["base_dir"]))), self._crop_state()))
        m.setToolTipsVisible(True)
        self.more.setMenu(m)
        row.addWidget(self.more)
        row.addStretch()
        self.done = btn("done", "I've finished", "<b>Before you leave</b><br>Are all photos saved, and does any page have to be taken again? You can make a PDF there too.",
                        self.finished.emit)
        self.done.setStyleSheet("QPushButton { font-weight: 700; }")           # not green: that is for what to do next

        # ---- setup, as icon toggles
        self.mode_w, self.mode_g, self.mode_b = seg([
            ("auto", MODES[0], False, "<b>Take photos automatically</b><br>A photo is taken by itself once you have turned the page and it is still."),
            ("keyboard", MODES[1], True, "<b>Take photos when I press Space</b><br>Only take a photo when you press Space or Take photo.")], height=26)
        low.addWidget(self.mode_w)
        low.addWidget(_divider())
        self.lay_w, self.lay_g, self.lay_b = seg([
            ("page_auto", PAGES[0], "auto", "<b>Let PageTurner tell</b><br>A photo that turns out to hold two pages is split once it has been read. "
             "Press another button to say it yourself."),
            ("page1", PAGES[1], None, "<b>1 page per photo</b>"),
            ("page_lr", PAGES[2], "lr", "<b>2 pages side by side</b><br>An open book: each photo is split into a left page and a right page."),
            ("page_tb", PAGES[3], "tb", "<b>2 pages stacked</b><br>Two pages one above the other: each photo is split into a top and a bottom page.")], height=26)
        low.addWidget(self.lay_w)
        self.stepper = Stepper(0, 25, "% overlap", "<b>Overlap</b><br>How much of the middle to keep on both pages when splitting, so "
                               "words at the fold are not lost.")
        self.ov = self.stepper.box
        low.addWidget(self.stepper)
        low.addStretch()

        self._load()
        self.mode_g.idClicked.connect(lambda i: self.ctl.set_option("manual_mode", self.mode_b[i][1]))
        self.lay_g.idClicked.connect(self._set_layout)
        self.ov.valueChanged.connect(lambda v: self.ctl.set_option("spread_overlap", round(v / 100, 4)))
        self.step = {"key": "no_book"}

    def _load(self):
        c = self.ctl.cfg
        self.mode_b[1 if c.get("manual_mode") else 0][0].setChecked(True)
        auto = c.get("two_pages") == "auto"
        lay = c.get("spread_axis", "lr") if c.get("split_spread") else "auto" if auto and c.get("layout_auto", True) else None
        for b, v in self.lay_b:
            b.setChecked(v == lay)
        if self.lay_b[0][0].isHidden() == auto:
            self.lay_b[0][0].setVisible(auto)
            self.needs = []                      # it takes other room now
        self.ov.blockSignals(True)
        self.ov.setValue(int(round(c.get("spread_overlap", 0.03) * 100)))
        self.ov.blockSignals(False)
        self._show_overlap(bool(c.get("split_spread")))

    def _show_overlap(self, two):
        """Only for two pages in a photo. It is last in the row, so nothing moves when it comes and goes."""
        if self.stepper.isHidden() == two:
            self.stepper.setVisible(two)
            self.needs = []                      # it takes other room now

    def fit(self, room):
        """There is so much room for it."""
        self.room = room
        self._fit()

    def showEvent(self, e):
        super().showEvent(e)
        self.needs = []                          # measured before the fonts were set
        self._fit()

    def _fit(self):
        """As many words as there is room for."""
        if not self.needs:                       # how wide the bar is with each choice of words
            for k in range(len(FITS)):
                self._word(k)
                self.needs.append(self.layout().sizeHint().width())
        self._word(next((k for k, w in enumerate(self.needs) if w <= self.room), len(FITS) - 1))

    def _word(self, k):
        texts, suffix, modes = FITS[k]
        for (b, _v), text in zip(self.lay_b + self.mode_b, (*texts, *modes)):
            b.setText(text)
        self.ov.setSuffix(suffix)
        self.ov.setFixedWidth(self.ov.fontMetrics().horizontalAdvance(f"25{suffix}") + 18)       # never cut off
        for w in (self.lay_w, self.mode_w, self.stepper):
            w.layout().invalidate()
            w.updateGeometry()                   # or the bar goes on using the size it had

    def _set_layout(self, i):
        v = self.lay_b[i][1]
        two = v in ("lr", "tb")
        if two:
            self.ctl.cfg["spread_axis"] = v
        else:
            self.ctl.cfg["layout_auto"] = v == "auto"
        self.ctl.set_option("split_spread", two)
        self._show_overlap(two)
        self._fit()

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
        self.done.setEnabled(has_pages)
        self.more.setEnabled(bool(sel or self.ctl.eng.prefix))          # photos can be added to an empty piece
        # a stray click shouldn't change how pages are split in the middle of a run: pause first
        locked = running and k == "auto"
        self.mode_w.setEnabled(not locked)
        self.lay_w.setEnabled(not locked)
        self.stepper.setEnabled(not locked)

    def _crop_state(self):
        """What the menu can do about the crop of the selected page: undo it, or put it back."""
        sel = self.ctl.page(self.ctl.sel)
        self.whole.setEnabled(bool(sel) and bool(sel["original"]) and self.ctl.crop_wanted.get(self.ctl.sel) is None)       # None: not being done now
        self.whole.setText("Use the whole photo" if not sel or sel["cropped"] else "Crop it to the page again")

    def refresh(self, *_):
        """Re-check which buttons apply, e.g. after another page is selected or a page's warning changes."""
        if self.lay_b[0][0].isHidden() == (self.ctl.cfg.get("two_pages") == "auto"):          # changed in Settings
            self._load()
            self._fit()
        if getattr(self, "step", None):
            self.apply_step(self.step)

