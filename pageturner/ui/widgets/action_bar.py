"""The buttons of Take photos. CameraActions, under the live picture: the green button for what to do next, and whether photos are taken by themselves.
PageActions, under the photo of the page shown: what to do with it. ActionBar, at the bottom: how many pages are in a photo, how the text is read, and
"I've finished". On a narrow window the choices for two pages lose their words."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton, QSizePolicy, QSpinBox, QVBoxLayout, QWidget

from pageturner.ui import icons, theme
from pageturner.ui.split_dialog import split
from pageturner.ui.widgets.common import plain
from pageturner.ui.widgets.page_panel import DEEP_NOW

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


WAYS = ("Side by side", "Top and bottom")
# what gives way as the window narrows: the overlap's word, and the words for how two pages lie
FITS = ((WAYS, "% overlap"), (WAYS, "%"), (("", ""), "%"))
LOW, HIGH = 36, 54           # how high a row of buttons can be at the bottom: they fill the room there is
UNDER = 42                   # and under the two pictures, where they are equally high so that the pictures are too


def grows(b):
    """As high as its row."""
    b.setSizePolicy(b.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Expanding)
    b.setMinimumHeight(LOW)
    b.setMaximumHeight(HIGH)
    return b


def icon_text(ic, text, tip, cb):
    b = QPushButton(text)
    b.setIcon(icons.icon(ic, size=20))
    b.setIconSize(QSize(20, 20))
    b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(cb)
    return b


def seg(options, icon_size=22):
    """Joined toggle buttons, as high as their row. options: [(icon, text, value, tooltip)]"""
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
        b.setStyleSheet(f"QPushButton {{ border-radius: {r}; padding: {pad}; }}"
                        + ("" if i == 0 else " QPushButton { border-left: 1px solid white; }"))
        g.addButton(b, i)
        lay.addWidget(grows(b))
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
        self.box.setToolTip(tip)
        for icon, d, name in (("minus", -1, "Less"), ("plus", 1, "More")):
            b = QPushButton()
            b.setIcon(icons.icon(icon, size=16))
            b.setFixedWidth(34)
            b.setAutoRepeat(True)
            b.setToolTip(f"{name} overlap")
            b.setAccessibleName(f"{name} overlap")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)             # Space must go on taking photos
            b.clicked.connect(lambda _c=False, d=d: self.box.setValue(self.box.value() + d))
            lay.addWidget(grows(b))
            if d < 0:
                lay.addWidget(grows(self.box))


def kind(ctl, s):
    """Which of PRIMARY the step is."""
    if s["key"] == "retake":
        return "retake_shoot" if ctl.cfg.get("manual_mode") or not ctl.eng.running else "retake_wait"
    return s["key"]


class CameraActions(QWidget):
    """Under the live picture: what to do next, the one green button on the screen, and Auto."""
    focus_book = Signal()

    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.step = ctl, {"key": "no_book"}
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 0)
        row.setSpacing(6)
        self.primary = QPushButton()
        self.primary.setObjectName("primary")
        self.primary.setStyleSheet("QPushButton { font-size: 13pt; padding: 4px 10px; min-height: 26px; }")
        self.primary.setIconSize(QSize(22, 22))
        self.primary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.primary.clicked.connect(self._primary)
        self.auto = icon_text("auto", "Auto", "<b>Take photos by themselves</b><br>On: a photo is taken once you have turned the page and it is still. "
                              "Off: only when you press Space, or the green button.", lambda on: ctl.set_option("manual_mode", not on))
        self.auto.setCheckable(True)
        self.auto.setStyleSheet("QPushButton { padding: 4px 12px; min-height: 26px; }")
        for b in (self.primary, self.auto):
            b.setFixedHeight(UNDER)
        row.addWidget(self.primary, 1)
        row.addWidget(self.auto)
        self.apply_step(self.step)

    def _primary(self):
        if self.step.get("key") == "no_book":
            self.focus_book.emit()
        else:
            self.ctl.primary()

    def apply_step(self, s):
        self.step = s
        label, tip, ic = PRIMARY.get(kind(self.ctl, s), ("", "", ""))
        self.primary.setText("  " + label.format(page=s.get("page", "")))
        self.primary.setToolTip(tip.format(page=s.get("page", "")))
        self.primary.setIcon(icons.icon(ic, theme.ON_PRIMARY, 24) if ic else QIcon())
        self.auto.setChecked(not self.ctl.cfg.get("manual_mode"))


class ActionBar(QFrame):
    finished = Signal()
    add_photos = Signal()

    def __init__(self, ctl, reading, parent=None):
        super().__init__(parent)
        self.ctl, self.needs, self.room = ctl, [], 0
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        self.setObjectName("toolbar")
        self.setStyleSheet("QPushButton { padding: 4px 10px; min-height: 24px; }")   # fits 1280 px
        rows = QVBoxLayout(self)
        rows.setContentsMargins(8, 7, 8, 7)
        rows.setSpacing(6)
        pages, low = QHBoxLayout(), QHBoxLayout()
        self.top_row = pages
        for r in (pages, low):
            r.setSpacing(8)
            rows.addLayout(r, 1)
        low.addWidget(reading)
        self.add = grows(icon_text("photo", "Add photos", "<b>Add photos from this computer</b><br>They become new pages of this piece. The files themselves are not touched.", self.add_photos.emit))
        low.addWidget(self.add)
        low.addStretch()
        self.done = grows(icon_text("done", "I've finished", "<b>Before you leave</b><br>Are all photos saved, and does any page have to be taken again? You can make a PDF there too.",
                                    self.finished.emit))
        self.done.setStyleSheet("QPushButton { font-weight: 700; }")           # not green: that is for what to do next
        low.addWidget(self.done)

        self.lay_w, self.lay_g, self.lay_b = seg([
            ("", "1 or 2", "auto", "<b>Let PageTurner tell</b><br>A photo that turns out to hold two pages is split once it has been read. "      # only there if you chose it in Settings
             "Press another button to say it yourself."),
            ("", "1 page", "one", "<b>1 page in each photo</b>"),
            ("", "2 pages", "two", "<b>2 pages in each photo</b><br>Each photo is split into two pages. Say beside it how they lie.")])
        pages.addWidget(self.lay_w)
        self.way_w, self.way_g, self.way_b = seg([                               # only with two pages, as is the overlap
            ("page_lr", WAYS[0], "lr", "<b>Side by side</b><br>Like an open book: each photo is split into a left page and a right page."),
            ("page_tb", WAYS[1], "tb", "<b>Top and bottom</b><br>One above the other: each photo is split into a top page and a bottom page.")])
        pages.addWidget(self.way_w)
        self.stepper = Stepper(0, 25, "% overlap", "<b>Overlap</b><br>How much of the middle to keep on both pages when splitting, so "
                               "words at the fold are not lost.")
        self.ov = self.stepper.box
        pages.addWidget(self.stepper)
        pages.addStretch()

        self._load()
        self.lay_g.idClicked.connect(self._set_layout)
        self.way_g.idClicked.connect(lambda i: self.ctl.set_option("spread_axis", self.way_b[i][1]))
        self.ov.valueChanged.connect(lambda v: self.ctl.set_option("spread_overlap", round(v / 100, 4)))
        self.step = {"key": "no_book"}

    def _load(self):
        c = self.ctl.cfg
        auto = c.get("two_pages") == "auto"
        lay = "two" if c.get("split_spread") else "auto" if auto and c.get("layout_auto", True) else "one"
        for b, v in self.lay_b + self.way_b:
            b.setChecked(v in (lay, c.get("spread_axis", "lr")))
        if self.lay_b[0][0].isHidden() == auto:
            self.lay_b[0][0].setVisible(auto)
            self.needs = []                      # it takes other room now
        self.ov.blockSignals(True)
        self.ov.setValue(int(round(c.get("spread_overlap", 0.03) * 100)))
        self.ov.blockSignals(False)
        self._show_two(bool(c.get("split_spread")))

    def _show_two(self, two):
        """How the pages lie, and the overlap: only for two pages in a photo. They are last in the row, and there is always room for them (_fit), so
        nothing moves when they come and go."""
        self.way_w.setVisible(two)
        self.stepper.setVisible(two)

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
        if not self.needs:                       # how wide the bar is with each choice of words, and all there can be in it
            two = not self.stepper.isHidden()
            self._show_two(True)
            for k in range(len(FITS)):
                self._word(k)
                self.needs.append(self.layout().sizeHint().width())
            self._show_two(two)
        k = next((k for k, w in enumerate(self.needs) if w <= self.room), len(FITS) - 1)
        self._word(k)
        self.setFixedWidth(self.needs[k])

    def _word(self, k):
        texts, suffix = FITS[k]
        for (b, _v), text in zip(self.way_b, texts):
            b.setText(text)
        self.ov.setSuffix(suffix)
        self.ov.setFixedWidth(self.ov.fontMetrics().horizontalAdvance(f"25{suffix}") + 18)       # never cut off
        for w in (self.way_w, self.stepper):
            w.layout().invalidate()
            w.updateGeometry()                   # or the bar goes on using the size it had
        self.top_row.invalidate()
        self.layout().invalidate()

    def _set_layout(self, i):
        v = self.lay_b[i][1]
        if v != "two":
            self.ctl.cfg["layout_auto"] = v == "auto"
        self.ctl.set_option("split_spread", v == "two")
        self._show_two(v == "two")

    def apply_step(self, s):
        self.step = s
        self.add.setEnabled(bool(self.ctl.eng.prefix) and not self.ctl.redetecting)
        self.done.setEnabled(bool(self.ctl.pages))
        # a stray click shouldn't change how pages are split in the middle of a run: pause first
        locked = self.ctl.eng.running and s["key"] == "auto"
        for w in (self.lay_w, self.way_w, self.stepper):
            w.setEnabled(not locked)

    def refresh(self, *_):
        """Re-check which buttons apply."""
        if self.lay_b[0][0].isHidden() == (self.ctl.cfg.get("two_pages") == "auto"):          # changed in Settings
            self._load()
            self._fit()
        if getattr(self, "step", None):
            self.apply_step(self.step)


class PageActions(QWidget):
    """Under the photo of the page shown: take it again, keep it as it is, crop it, split it or deep read it. The rest is in Check photos, and in the menu of its small picture."""
    adjust_crop = Signal()

    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 0)
        row.setSpacing(6)
        self.retake = icon_text("retake", "Retake", "<b>Retake</b> (R)<br>Take this page again. Press again to cancel.", lambda: ctl.retake(ctl.sel))
        self.keep = icon_text("keep", "Keep", "<b>Keep as it is</b> (K)<br>The warning on this page is wrong, or good enough: clear it.", lambda: ctl.keep(ctl.sel))
        self.crop = icon_text("crop", "Crop", "<b>Crop</b><br>Set the corners of the page yourself, or use the whole photo. Opens in Check photos.", self.adjust_crop.emit)
        self.split = icon_text("page_lr", "Split", "", self._split)
        self.deep = icon_text("deep", "Deep read now", DEEP_NOW, lambda: (ctl.deep_now(ctl.sel), self.refresh()))
        ctl.deep_queue.connect(lambda *_: self.deep.setEnabled(ctl.can_deep_now(ctl.sel)))
        for b in (self.retake, self.keep, self.crop, self.split, self.deep):
            b.setStyleSheet("QPushButton { padding: 4px 8px; min-height: 26px; }")
            b.setFixedHeight(UNDER)
            row.addWidget(b)
        row.addStretch()
        self.pictures = {}                      # each button's picture, while they are left out for room

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def _fit(self):
        """Pictures on the buttons only where there is room for them as well as the names."""
        buttons = (self.retake, self.keep, self.crop, self.split, self.deep)
        for b, ic in self.pictures.items():
            b.setIcon(ic)
        self.pictures = {}
        if sum(b.sizeHint().width() for b in buttons) + self.layout().spacing() * len(buttons) > self.width():
            for b in buttons:
                self.pictures[b] = b.icon()
                b.setIcon(QIcon())

    def _split(self):
        n = self.ctl.sel
        if self.ctl.can_join(n):
            self.ctl.join_page(n)
        else:
            split(self.ctl, n, self)

    def refresh(self, *_):
        """After another page is selected, or its warning changes."""
        n = self.ctl.sel
        p, join = self.ctl.page(n), self.ctl.can_join(n)
        self.retake.setEnabled(bool(p))
        # any warning can be cleared here, including "hard to read"
        self.keep.setEnabled(bool(p) and self.ctl.tile_level(p) in ("problem", "check"))
        self.crop.setEnabled(bool(p))
        self.deep.setEnabled(self.ctl.can_deep_now(n))
        self.split.setEnabled(bool(p) and (join or self.ctl.can_split(n)))
        self.split.setText("Join" if join else "Split")
        self.split.setIcon(icons.icon("page1" if join else "page_lr", size=20))
        self.pictures.pop(self.split, None)     # it has just been given its own again
        self.split.setToolTip("<b>Join</b><br>Make it one page again." if join else "<b>Split</b><br>This photo shows two pages: make two of it.")
        self._fit()
