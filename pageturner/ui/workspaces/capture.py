"""Take photos: live camera and last page side by side (both 4:3), and the piece so far at the right. What can be done with a page is under its photo.
At the bottom the action bar, and beside it the list of what has happened. The gaps can be dragged."""
import html
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QSplitter, QStackedWidget, QVBoxLayout, QWidget

from pageturner import page_detect as pd
from pageturner.image_checks import similarity
from pageturner.ocr import READ_CONF
from pageturner.ui import icons, theme
from pageturner.ui.widgets.action_bar import ActionBar, CameraActions, PageActions
from pageturner.ui.widgets.activity_log import ActivityLog
from pageturner.ui.widgets.aspect_box import AspectBox
from pageturner.ui.widgets.checklist import Checklist
from pageturner.ui.widgets.common import OneLine, badge, icon_button, panel, set_status
from pageturner.ui.widgets.filmstrip import Filmstrip
from pageturner.ui.widgets.image_view import ImageView
from pageturner.ui.widgets.phone_chip import PhoneChip
from pageturner.ui.widgets.phone_steps import PhoneSteps
from pageturner.ui.widgets.reading_choice import ReadingChoice
from pageturner.ui.widgets.page_panel import PagePanel
from pageturner.ui.widgets.text_panel import TextPanel
from pageturner.ui.workspaces.base import Workspace

MOVE = {"left": "right", "right": "left", "top": "down", "bottom": "up"}


class ViewDialog(QDialog):
    """A big pop-out picture (live camera or a saved page)."""

    def __init__(self, parent, title, interactive):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.view = ImageView("Waiting for the camera...", interactive=interactive)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        self.box = AspectBox(self.view)
        lay.addWidget(self.box, 1)
        self.note = QLabel()
        self.note.setObjectName("muted")
        lay.addWidget(self.note)
        if not interactive:
            self.view.clicked.connect(self.close)
        self.on_key = None
        # shortcuts, not keyPressEvent: the picture would otherwise take the arrow keys for scrolling
        for seq, d in (("Left", -1), ("Right", 1)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(lambda d=d: self.on_key and self.on_key(d))
        self.resize(1100, 860)


class CaptureWorkspace(Workspace):
    title, label = "Capture", "Take photos"
    tooltip = "Take photos of the pages"

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.motion_state = ""
        self.live_dlg = None
        self.live_boxes = []
        self.live_img = None
        self.live_info = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 8)
        root.setSpacing(8)

        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(10)
        self.split.setChildrenCollapsible(False)

        # ---------------- live camera
        lf, ll, lh, _ = panel("Camera", f"<b>What the phone camera sees right now.</b><br>A <b style='color:{theme.LEVELS['ok'][0]}'>green outline</b> "
                              f"means the whole page is in view. <b style='color:{theme.LEVELS['problem'][0]}'>Red</b> means part of it is cut off "
                              "\u2014 follow the arrow.<br>The line underneath is about this picture only: is it still, is the light good, "
                              "and a quick test of whether the text reads (and any word-list words in view).<br>"
                              "Click the picture to make it bigger.")
        self.rot_btn = icon_button("rotate", "Turn the live picture a quarter turn, so it matches how you see the page on the desk.\n"
                                   "Directions like 'move the page right' follow this.", self._rotate_view)
        # the phone itself, in line with the title: battery, free space and a very short status (click to check again)
        self.phone_status = PhoneChip()
        self.phone_status.update_info(dict(ctl.phone_info))
        self.phone_status.clicked.connect(main._phone_clicked)
        lh.insertWidget(lh.count() - 1, self.phone_status)          # before the stretch; its status word may give way
        lh.addWidget(icon_button("rotate_back", "Turn the live picture a quarter turn the other way.", lambda: self._rotate_view(-90)))
        lh.addWidget(self.rot_btn)
        lh.addWidget(icon_button("expand", "Show the live picture bigger", self._pop_out))
        self.live = ImageView("Waiting for the camera\u2026", interactive=False)
        self.live.setCursor(Qt.CursorShape.PointingHandCursor)
        self.live.clicked.connect(self._pop_out)
        # the shape of the camera's picture last time, so nothing changes size when the camera is found
        ratio = float(ctl.cfg.get("live_ratio") or 4 / 3)
        self.live_box = AspectBox(self.live, ratio)
        self.steps = PhoneSteps()                # until there is a picture
        self.steps.asked.connect(self._phone_step)
        self.live_or_steps = QStackedWidget()
        self.live_or_steps.addWidget(self.live_box)
        self.live_or_steps.addWidget(self.steps)
        ll.addWidget(self.live_or_steps, 1)
        self.live_status = OneLine(26)           # these change all the time: they must not move the picture
        ll.addWidget(self.live_status)
        self.live_line = OneLine(24)
        self.live_line.setTextFormat(Qt.TextFormat.RichText)
        self.live_line.setStyleSheet(f"color: {theme.MUTED}; font-size: 11.5pt;")
        ll.addWidget(self.live_line)
        self.of_camera = CameraActions(ctl)
        self.of_camera.focus_book.connect(main.focus_book)
        ll.addWidget(self.of_camera)
        lf.setMinimumWidth(300)
        self.split.addWidget(lf)

        # ---------------- last page (the same photo panel as Review)
        self.page = PagePanel(ctl, main, "Last page", aspect=True, interactive=False, text_checks=True, one_line=True, queue=False)
        self.page.banner = True
        self.page.status.setMinimumHeight(54)        # as high as the two lines under the live picture, so that the photos are equally big
        self.page.box.set_ratio(ratio)
        self.check = Checklist()
        self.check.fix.connect(self._fix)
        self.check.guide.connect(main.open_guide)
        self.check.lists.connect(main.open_lists)
        self.page.body.insertWidget(0, self.check)
        self.page.body.currentChanged.connect(self._card_or_page)
        # the page's matches as tags, on a row of their own so that a warning does not hide them. Only the tags of this are shown
        self.tags = TextPanel(ctl, pills_in=self.page.pills, parent=self)
        self.tags.hide()
        self.tags.hit_focused.connect(self._open_match)
        self.of_page = PageActions(ctl)
        self.of_page.adjust_crop.connect(lambda: main.open_review(crop=True))
        self.page.layout().addWidget(self.of_page)
        self.page.setMinimumWidth(300)
        self.split.addWidget(self.page)

        # ---------------- the pages so far, the newest at the bottom
        # how many have a match or a maybe match is beside the title (a sign and a number); what there is to do has a row of its own, half for each
        col, cl, found, _ = panel("This piece so far", "")
        cl.setContentsMargins(8, 8, 8, 8)
        chips = QHBoxLayout()
        chips.setSpacing(4)
        self.chips = {}
        for kind, tip in (("problem", "Pages that need to be taken again."), ("check", "Pages worth a quick look (blurry, maybe a duplicate, text hard to read)."),
                          ("hit", "Pages with a word from your word list."), ("maybe", "Pages with a word that looks like one on your word list.")):
            chip = QPushButton()
            chip.setObjectName("quiet")
            chip.tip = f"{tip} Press to go to the next one."
            chip.clicked.connect(lambda _c=False, kind=kind: ctl.next_issue(kind))
            if kind in ("problem", "check"):
                chips.addWidget(chip, 1)
            else:
                found.addWidget(chip)
            self.chips[kind] = chip
        cl.addLayout(chips)
        self.strip = Filmstrip(ctl, main.thumbs, size=145)
        self.strip.page_clicked.connect(ctl.select)
        cl.addWidget(self.strip, 1)
        col.setMinimumWidth(336)                     # two pages beside each other
        self.split.addWidget(col)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)            # what room there is, is for the photos
        sizes = ctl.cfg.get("capture_split") or []
        self.split.setSizes(sizes if len(sizes) == 3 else [500, 500, 336])
        self.split.splitterMoved.connect(lambda *_: ctl.cfg.__setitem__("capture_split", self.split.sizes()))
        # ---------------- action bar
        self.reading = ReadingChoice(ctl)
        self.reading.get_deep.connect(lambda: main.open_settings("Reading the text"))
        ctl.models_changed.connect(lambda _e: self.reading.look())
        self.actions = ActionBar(ctl, self.reading)
        self.actions.finished.connect(main.finished)
        self.actions.add_photos.connect(main._add_photos)

        # ---------------- the buttons, and beside them what has happened: as high as the two rows of buttons, or higher if you drag it
        self.log = ActivityLog()
        self.log.open_piece = lambda: ctl.eng.prefix
        self.log.page_clicked.connect(ctl.select)
        self.log.other_page_clicked.connect(lambda prefix, n: main.open_page([(prefix, n)], 0))
        self.low = QWidget()
        low = QHBoxLayout(self.low)
        low.setContentsMargins(0, 0, 0, 0)
        low.setSpacing(8)
        low.addWidget(self.actions)
        low.addWidget(self.log, 1)
        self.halves = QSplitter(Qt.Orientation.Vertical)
        self.halves.setHandleWidth(10)
        self.halves.setChildrenCollapsible(False)
        self.halves.addWidget(self.split)
        self.halves.addWidget(self.low)
        self.halves.setStretchFactor(0, 1)
        self.halves.setStretchFactor(1, 0)
        sizes = ctl.cfg.get("capture_low") or []
        self.halves.setSizes(sizes if len(sizes) == 2 else [10000, 1])                 # the photos have the room to begin with
        self.halves.splitterMoved.connect(lambda *_: ctl.cfg.__setitem__("capture_low", self.halves.sizes()))
        root.addWidget(self.halves, 1)

        self._count_t = QTimer(self, singleShot=True, interval=60, timeout=self._counts)      # once for a batch of pages

        # ---------------- signals
        ctl.live.connect(self._live)
        ctl.live_text.connect(self._live_text)
        ctl.motion.connect(self._motion)
        ctl.selected.connect(self._show_page)
        ctl.page_updated.connect(self._page_updated)
        ctl.pages_reset.connect(self._counts)
        ctl.page_removed.connect(lambda _n: self._counts())
        ctl.pages_changed.connect(lambda: (self._counts(), self._show_page(ctl.sel)))
        ctl.log.connect(self.log.add)
        ctl.notice.connect(self.log.pinned.stay)
        ctl.step.connect(self._step)
        ctl.selected.connect(self.actions.refresh)
        ctl.page_updated.connect(self.actions.refresh)
        ctl.selected.connect(self.of_page.refresh)
        ctl.page_updated.connect(self.of_page.refresh)
        ctl.phone.connect(self.phone_status.update_info)
        ctl.phone.connect(lambda _i: self._checklist())
        ctl.book_changed.connect(lambda _p: (self._checklist(), self._clear_live_text()))
        ctl.ocr_queue.connect(lambda *_: self._live_line())
        self._counts()
        self._checklist()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.actions.fit(self.width() - 24 - 8 - self.log.minimumWidth())

    # ------------------------------------------------------------ live
    def _rotate_view(self, by=90):
        self.ctl.set_option("view_rotation", (int(self.ctl.cfg.get("view_rotation", 0)) + by) % 360)
        self._clear_live_text()

    def _pop_out(self):
        if self.live_dlg and self.live_dlg.isVisible():
            self.live_dlg.raise_()
            return
        self.ctl.eng.live_big = True
        self.live_dlg = ViewDialog(self, "Live camera - click or press Esc to close", interactive=False)
        self.live_dlg.box.set_ratio(self.live_box.ratio)
        self.live_dlg.finished.connect(lambda _r: setattr(self.ctl.eng, "live_big", False))
        self.live_dlg.show()

    def _live(self, img, info):
        self.live_info = info
        cut = info.get("cut") or []
        covered = info.get("covered")
        quad = info.get("quad")
        # did the page turn? the page in view compared with the last one photographed
        same, ref_n = info.get("same"), info.get("same_page") or 0
        limit = int(self.ctl.cfg.get("live_same_percent", 60))      # the live picture is small and soft: its own limit
        dup = same is not None and similarity(same) >= limit
        if quad is None:
            col, arrow = None, ""
        elif cut or covered:
            col = theme.LEVELS["problem"][0]
            arrow = MOVE[cut[0]] if len(cut) == 1 else ""
        elif dup:
            col, arrow = theme.LEVELS["check"][0], ""
        else:
            col, arrow = theme.LEVELS["ok"][0], ""
        band = (self.ctl.cfg.get("spread_axis", "lr"), float(self.ctl.cfg.get("spread_overlap", 0.03))) if self.ctl.cfg.get("split_spread") else None
        ratio = 4 / 3 if img.width() >= img.height() else 3 / 4   # follow the camera: landscape 4:3 or portrait 3:4
        if abs(self.live_box.ratio - ratio) > 0.01:
            self.ctl.cfg["live_ratio"] = round(ratio, 4)              # saved with the other settings on closing
            self.live_box.set_ratio(ratio)
            self.page.box.set_ratio(ratio)
            if self.live_dlg:
                self.live_dlg.box.set_ratio(ratio)
        state = self.ctl.highlight()
        boxes = [b for b in self.live_boxes if state == "all" or (state == "matches" and b[2] == "hit")]
        for v in [self.live] + ([self.live_dlg.view] if self.live_dlg and self.live_dlg.isVisible() else []):
            v.set_image(img)
            v.set_overlay(boxes=boxes, quad=quad, quad_color=col, arrow=arrow, band=band)
        if quad is None:
            set_status(self.live_status, "idle", "Looking for the page...")
        elif covered:
            set_status(self.live_status, "problem", "Something is covering the page")
        elif cut:
            set_status(self.live_status, "problem", pd.advice(cut))
        elif dup:
            sim = similarity(same)
            set_status(self.live_status, "check",
                       f"Still page {ref_n} ({sim}% alike) \u2014 turn the page" if not info.get("armed") else
                       f"Page {ref_n} again? ({sim}% alike) \u2014 turn the page")
        elif same is not None:
            set_status(self.live_status, "ok", f"Whole page in view \u00b7 {similarity(same)}% like page {ref_n}")
        else:
            set_status(self.live_status, "ok", "Whole page in view")
        self.live_status.setToolTip(
            "How alike the page in view is to the last page photographed (100% = the same picture). At "
            f"{limit}% or more it counts as the same page (Settings \u2192 Automatic photos) and "
            "the outline turns amber: turn the page." if same is not None else "")
        self.check.set_state("page", quad is not None and not cut and not covered if quad is not None else None)
        self._live_line()

    def _motion(self, v):
        c = self.ctl.cfg
        state = "Still" if v < c["still_threshold"] else "Moving" if v > c["motion_threshold"] else "Settling"
        if state == "Moving" and self.live_boxes:        # the text outlines no longer line up with the picture
            self.live_boxes = []
        self.motion_state = state

    def _clear_live_text(self):
        self.live_boxes = []
        self.ctl.live_ocr = None
        self._live_line()

    def _live_text(self, e):
        """A text test on the live picture came back: outline what was read / not read, and any word-list words."""
        res, m = e.get("res"), e.get("match")
        self.live_boxes = []
        if res:
            self.live_boxes += [(l["box"], theme.READ_C, "read") for l in res["lines"] if l["conf"] >= READ_CONF]
            self.live_boxes += [(b, theme.UNREAD_C, "unread") for b in res.get("unread", [])]
            for h in (m or {}).get("hits", []):
                self.live_boxes.append((h["box"], theme.LEVELS["hit"][0] if h["strength"] == "HIT" else theme.LEVELS["check"][0], "hit"))
        self._live_line()

    def _live_line(self):
        """Under the live picture, about the live picture only: movement, light, and the latest text test."""
        ctl, info = self.ctl, self.live_info
        if not info or ctl.phone_info.get("connected") is False:
            self.live_line.setText("")
            return
        parts, tips = [], []
        if self.motion_state and info.get("quad"):
            parts.append(badge("ok" if self.motion_state == "Still" else "idle", self.motion_state.upper()))
        light, glare = info.get("light"), info.get("glare")
        if light is not None:
            if light < 70:
                parts.append(badge("check", "TOO DARK") + " more light")
            elif glare is not None and glare > 0.02:
                parts.append(badge("check", "GLARE") + " shine on the page \u2014 move the lamp")
            else:
                parts.append(badge("ok", "LIGHT OK"))
            tips.append(f"Light: brightness {light:.0f} of 255, glare on {glare * 100:.1f}% of the page.")
        if ctl.cfg.get("live_ocr", True):
            e = ctl.live_ocr
            fresh = e is not None and time.time() - ctl.live_ocr_last < 90
            if fresh and e.get("res"):
                r = e["res"].get("readable")
                words = sum(len(l["text"].split()) for l in e["res"]["lines"])
                if r is None:
                    parts.append(badge("idle", "NO TEXT SEEN"))
                elif r >= float(ctl.cfg.get("min_readable", 0.5)):
                    parts.append(badge("ok", f"TEXT READS {int(r * 100)}%") + f" ({words})")
                    tips.append(f"The text test read {words} words.")
                else:
                    # grey, not amber: the test reads the phone's small screen picture, so low figures are common
                    parts.append(badge("idle", f"TEXT TEST {int(r * 100)}%") + " (from the screen picture)")
                m = e.get("match")
                if m and m["status"] == "HIT":
                    parts.append(badge("hit", "FOUND") + " " + html.escape(m["summary"][:40]))
                elif m and m["status"] == "MAYBE":
                    parts.append(badge("maybe", "MAYBE") + " " + html.escape(m["summary"][:40]))
            elif ctl.live_ocr_busy:
                parts.append(badge("info", "TESTING TEXT\u2026"))
            tips.append("Text test: every few seconds, when the reader is not busy with pages, the live picture is read to check "
                        "the text will come out, and to spot word-list words before you take the photo. It is a quick test at "
                        "screen resolution \u2014 the real photo is much sharper. <span style='color:%s'>Blue</span> = read, "
                        "<span style='color:%s'>red</span> = not read." % (theme.READ_C, theme.UNREAD_C))
        self.live_line.setText(" ".join(parts))
        self.live_line.setToolTip("<br>".join(tips))

    # ------------------------------------------------------------ last page
    def activated(self):
        self._counts()
        self._show_page(self.ctl.sel)

    def _card_or_page(self, _i):
        """The lines under the photo are about a page: "Ready to start?" has their room too."""
        for w in (self.page.status, self.page.checks, self.of_page):
            w.setVisible(self.page.body.currentWidget() is self.page.box)
        if self.page.body.currentWidget() is not self.page.box:
            self.tags.pill_area.hide()

    def _page_updated(self, n):
        self._count_t.start()
        if n == self.ctl.sel:
            self._show_page(n)

    def _show_page(self, n):
        if not self.showing():
            return
        p = self.ctl.page(n)
        if not p:
            self.page.body.setCurrentWidget(self.check if not self.ctl.pages else self.page.box)
            self.page.show_page(0)
            self.tags.pill_area.hide()
            self.page.title.setText("Last page")
            return
        self.page.body.setCurrentWidget(self.page.box)
        last = n == max(self.ctl.pages)
        self.page.title.setText(f"Last page \u00b7 {n}" if last else f"Page {n}")
        self.page.show_page(n, keep_focus=True)
        self.tags.show(self.ctl.eng.prefix, n)

    def _open_match(self, i):
        """A tag was pressed: the page is opened big, at that word."""
        if i >= 0 and self.ctl.page(self.page.n):
            keys = [(self.ctl.eng.prefix, k) for k in sorted(self.ctl.pages)]
            self.main.open_page(keys, keys.index((self.ctl.eng.prefix, self.page.n)), focus=i, follow=True)

    # ------------------------------------------------------------ counts, steps, checklist
    def _counts(self):
        red, amber = self.ctl.issues()
        hits = [n for n, p in self.ctl.pages.items() if p["ocr_status"] == "HIT"]
        maybe = [n for n, p in self.ctl.pages.items() if self.ctl.tile_level(p) == "maybe"]
        self.reading.refresh()
        for level, items, word, icon in (("problem", red, "to retake", "cancel"), ("check", amber, "to check", "warn"),
                                         ("hit", hits, "match" if len(hits) == 1 else "matches", "star"), ("maybe", maybe, "maybe match" if len(maybe) == 1 else "maybe matches", "maybe")):
            chip = self.chips[level]
            words = f"{len(items)} {word}"
            chip.setText(words if level in ("problem", "check") else str(len(items)))
            chip.setAccessibleName(words)
            chip.setToolTip(f"<b>{words}</b><br>{chip.tip}")
            loud = level if items and level in ("problem", "check") else ""                     # there is something to do
            chip.setIcon(icons.icon(icon, theme.on(level) if loud else theme.level_color(level) if items else theme.MUTED, 16))
            chip.setStyleSheet(f"QPushButton {{ background: {theme.level_color(level)}; color: {theme.on(level)}; font-weight: 700; }}" if loud else "")
            chip.setEnabled(bool(items))         # always shown (no shifting); grey at 0
        if not self.ctl.pages:
            self._show_page(0)

    def _step(self, s):
        self.of_camera.apply_step(s)
        self.actions.apply_step(s)
        self.of_page.refresh()
        self._checklist()

    def _checklist(self):
        i = self.ctl.phone_info
        self.check.set_state("book", bool(self.ctl.eng.prefix))
        there = i.get("connected")
        # a photo is not held up because the camera app is not known: only before starting is that said
        step = ("tool" if getattr(self.ctl.eng.phone, "no_adb", False) else "looking" if there is None else (i.get("seen") or "none") if not there
                else "camera" if i.get("camera") is False and not self.ctl.eng.running else "")
        if step:
            self.steps.show_step("none" if step == "ready" else step)             # "ready", but it stopped answering just after
        self.live_or_steps.setCurrentIndex(bool(step))
        for w in (self.live_status, self.live_line):
            w.setVisible(not step)

    def _phone_step(self, what):
        {"tool": self.ctl.install_phone_tool, "camera": self.ctl.launch_camera, "settings": lambda: self.main.open_settings("Phone and camera")}[what]()

    def _fix(self, key):
        if key == "book":
            self.main.focus_book()
        elif key == "page":
            self._pop_out()
