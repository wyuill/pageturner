"""Capture: live camera and last page side by side (both 4:3), text + activity beside them, the action bar and
the page strip below. The three columns, and text vs activity, can be resized by dragging the gaps between them."""
import html
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QSplitter, QStackedWidget, QVBoxLayout

from pageturner import deep_read
from pageturner import page_detect as pd
from pageturner.image_checks import similarity
from pageturner.ocr import READ_CONF
from pageturner.ui import icons, theme
from pageturner.ui.widgets.action_bar import ActionBar
from pageturner.ui.widgets.activity_log import ActivityLog
from pageturner.ui.widgets.aspect_box import AspectBox
from pageturner.ui.widgets.checklist import Checklist
from pageturner.ui.widgets.common import OneLine, QueueBar, badge, eta_short, icon_button, info_icon, panel, set_status
from pageturner.ui.widgets.filmstrip import Filmstrip
from pageturner.ui.widgets.find_bar import FindPopup
from pageturner.ui.widgets.image_view import ImageView
from pageturner.ui.widgets.phone_chip import PhoneChip
from pageturner.ui.widgets.phone_steps import PhoneSteps
from pageturner.ui.widgets.switch import Switch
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
        lf.setMinimumWidth(300)
        self.split.addWidget(lf)

        # ---------------- last page (the same photo panel as Review)
        self.page = PagePanel(ctl, main, "Last page", aspect=True, interactive=False, text_checks=False)
        self.page.box.set_ratio(ratio)
        self.check = Checklist()
        self.check.fix.connect(self._fix)
        self.check.guide.connect(main.open_guide)
        self.check.lists.connect(main.open_lists)
        self.page.body.insertWidget(0, self.check)
        self.page.body.currentChanged.connect(self._card_or_page)
        self.page.setMinimumWidth(300)
        self.split.addWidget(self.page)

        # ---------------- side column: page text + activity
        self.side = QSplitter(Qt.Orientation.Vertical)
        self.side.setHandleWidth(10)
        self.side.setChildrenCollapsible(False)
        tw = QFrame()
        tw.setObjectName("panel")
        tl = QVBoxLayout(tw)
        tl.setContentsMargins(12, 8, 12, 8)
        th = QHBoxLayout()
        t = QLabel("Page text")
        t.setObjectName("panelTitle")
        t.setMinimumHeight(30)                 # level with the headings that have buttons beside them
        th.addWidget(t, 1)
        hb, mb = theme.HIT_HL, theme.MAYBE_HL
        th.addWidget(info_icon("The words read from the selected page.<br>The coloured pills are the word-list terms found, with how "
                               "many times. <b>Click a pill</b> to go to the next place it was found (it is outlined on the photo too).<br>"
                               f"<span style='background:{hb[0]}; color:{hb[1]}'>&nbsp;found&nbsp;</span> &nbsp;"
                               f"<span style='background:{mb[0]}; color:{mb[1]}'>&nbsp;maybe&nbsp;</span>"))
        tl.addLayout(th)
        self.text = TextPanel(ctl, stats=True)
        self.finder = FindPopup(ctl, lambda: (ctl.eng.prefix, ctl.sel), self)
        self.page.find = self.finder.find
        self.finder.find.go_to.connect(ctl.select)
        self.finder.find.changed.connect(self._found)
        self.find_btn = icon_button("search", "Find a word in the text of this piece (Ctrl+F)", self.open_find)
        th.addWidget(self.find_btn)
        th.addWidget(self.text.more_menu(("cite", "Copy a citation", main.copy_citation), ("tag", "Notes and tags\u2026", self._open_notes),
                                         always=(("star", "Word list\u2026", main.open_lists),)))
        self.text.set_title(t)
        self.text.hit_focused.connect(self.page.set_focus)
        self.page.join(self.text)
        self.text.edit_elsewhere = lambda reader, line: (self.page.open_dialog(), main.page_dlg and main.page_dlg.text.edit(reader, line))
        tl.addWidget(self.text, 1)
        aw = QFrame()
        aw.setObjectName("panel")
        al = QVBoxLayout(aw)
        al.setContentsMargins(12, 8, 12, 8)
        self.log = ActivityLog()
        self.log.open_piece = lambda: ctl.eng.prefix
        self.log.page_clicked.connect(ctl.select)
        self.log.other_page_clicked.connect(lambda prefix, n: main.open_page([(prefix, n)], 0))
        al.addWidget(self.log)
        self.text.stack.setMinimumHeight(40)
        for w in (tw, aw):
            w.setMinimumHeight(96)               # either can be made nearly as tall as the window
            self.side.addWidget(w)
        self.side.setMinimumWidth(240)
        self.split.addWidget(self.side)
        self.split.setStretchFactor(0, 4)
        self.split.setStretchFactor(1, 4)
        self.split.setStretchFactor(2, 3)
        cs, ss = ctl.cfg.get("capture_split") or [], ctl.cfg.get("side_split") or []
        self.split.setSizes(cs if len(cs) == 3 else [500, 500, 330])
        self.side.setSizes(ss if len(ss) == 2 else [300, 300])
        self.split.splitterMoved.connect(lambda *_: ctl.cfg.__setitem__("capture_split", self.split.sizes()))
        self.side.splitterMoved.connect(lambda *_: ctl.cfg.__setitem__("side_split", self.side.sizes()))
        root.addWidget(self.split, 1)

        # ---------------- action bar
        self.actions = ActionBar(ctl)
        self.actions.focus_book.connect(main.focus_book)
        self.actions.add_photos.connect(main._add_photos)
        self.actions.adjust_crop.connect(lambda: main.open_review(crop=True))
        root.addWidget(self.actions)

        # ---------------- page strip
        strip = QHBoxLayout()
        self.strip = Filmstrip(ctl, main.thumbs)
        self.strip.page_clicked.connect(ctl.select)
        strip.addWidget(self.strip, 1)
        right = QVBoxLayout()
        right.setSpacing(6)
        self._count_t = QTimer(self, singleShot=True, interval=60, timeout=self._counts)      # once for a batch of pages
        # how far the two readers have got (the deep read only works while the fast reader is idle)
        self.fast_bar = QueueBar("The fast reader reads each page within seconds of it being saved.\n"
                                 "The time left is a rough estimate.")
        self.deep_bar = QueueBar("The deep read (better at handwriting) re-reads the hard parts of each page in the "
                                 "background, while the fast reader is idle.\nAnything new it finds pops up. "
                                 "The time left is a rough estimate.")
        self.deep_tip = self.deep_bar.toolTip()
        # each reader has its on/off switch beside its progress bar
        self.fast_switch = Switch("<b>Text reading</b><br>On: each page is read within seconds of it being saved, for "
                                  "searching and word-list matches.<br>Off: pages are not read.")
        self.deep_switch = Switch("<b>Deep read</b><br>On: the hard parts of each page (handwriting, form entries) are "
                                  "read again, slowly, in the background.<br>Turning it on turns text reading on too.")
        self.deep_switch_tip = self.deep_switch.toolTip()
        self._deep_there()
        ctl.models_changed.connect(lambda _e: (self._deep_there(), self._bars()))
        self._deep_wanted = ctl.text_level() == "deep"      # comes back when text reading is switched on again
        self.fast_switch.clicked.connect(self._switch_fast)
        self.deep_switch.clicked.connect(self._switch_deep)
        for bar, switch in ((self.fast_bar, self.fast_switch), (self.deep_bar, self.deep_switch)):
            bar.setMinimumWidth(230)
            row = QHBoxLayout()
            row.addWidget(bar, 1)
            row.addWidget(switch)
            right.addLayout(row)
        ctl.deep_queue.connect(lambda *_: self._bars())
        chips = QHBoxLayout()
        self.red_chip = QPushButton()
        self.red_chip.setObjectName("count")
        self.red_chip.setToolTip("Pages that need to be taken again. Click to go to the next one.")
        self.red_chip.clicked.connect(lambda: ctl.next_issue("problem"))
        self.amber_chip = QPushButton()
        self.amber_chip.setObjectName("count")
        self.amber_chip.setToolTip("Pages worth a quick look (blurry, maybe a duplicate, text hard to read). "
                                   "Click to go to the next one.")
        self.amber_chip.clicked.connect(lambda: ctl.next_issue("check"))
        chips.addWidget(self.red_chip)
        chips.addWidget(self.amber_chip)
        right.addLayout(chips)
        self.export_btn = QPushButton("Export PDF")
        self.export_btn.setIcon(icons.icon("export", "white", 18))
        self.export_btn.setObjectName("good")
        self.export_btn.setToolTip("Make one PDF of this piece (with a cover summary of warnings and word-list matches).\n"
                                   "Saved in the piece's _export folder. Ctrl+E")
        self.export_btn.clicked.connect(ctl.export)
        right.addWidget(self.export_btn)
        right.addStretch()
        strip.addLayout(right)
        root.addLayout(strip)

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
        ctl.step.connect(self._step)
        ctl.selected.connect(self.actions.refresh)
        ctl.page_updated.connect(self.actions.refresh)
        ctl.phone.connect(self.phone_status.update_info)
        ctl.phone.connect(lambda _i: self._checklist())
        ctl.book_changed.connect(lambda _p: (self._checklist(), self._clear_live_text()))
        ctl.ocr_queue.connect(lambda *_: self._live_line())
        self._counts()
        self._checklist()

    # ------------------------------------------------------------ live
    def _rotate_view(self):
        self.ctl.set_option("view_rotation", (int(self.ctl.cfg.get("view_rotation", 0)) + 90) % 360)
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
        for w in (self.page.status, self.page.queue_lbl, self.page.checks):
            w.setVisible(self.page.body.currentWidget() is self.page.box)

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
            self.page.title.setText("Last page")
            self.text.show_page(0)
            return
        self.page.body.setCurrentWidget(self.page.box)
        last = n == max(self.ctl.pages)
        self.page.title.setText(f"Last page \u00b7 {n}" if last else f"Page {n}")
        self.page.show_page(n, keep_focus=True)
        self.text.show_page(n)
        self.finder.find.page_changed()
        self._found()

    def _found(self):
        self.page.redraw()
        self.text.set_search(self.finder.find.spans(self.ctl.eng.prefix, self.ctl.sel))

    def open_find(self):
        self.finder.open_under(self.find_btn)

    def _open_notes(self):
        self.page.open_dialog()
        if self.main.page_dlg:
            self.main.page_dlg.tabs.setCurrentIndex(1)

    # ------------------------------------------------------------ counts, steps, checklist
    def _deep_there(self):
        """Whether the deep reader is installed: it can be downloaded while PageTurner is running."""
        self.deep_installed = deep_read.engine_paths(self.ctl.cfg) is not None
        self.deep_switch.setEnabled(self.deep_installed)
        self.deep_switch.setToolTip(self.deep_switch_tip + ("" if self.deep_installed else "<br><br><b>Not installed.</b> Download it in Settings, Reading the text "
                                                            f"({deep_read.MODELS[deep_read.chosen_model(self.ctl.cfg)]['mb'] / 1000:.1f} GB)."))

    def _switch_fast(self, on):
        if not on:
            self._deep_wanted = self.ctl.text_level() == "deep"
        self.ctl.set_text_level(("deep" if (self._deep_wanted or self.ctl.cfg.get("deep_read")) and self.deep_installed else "light") if on else "off")
        self._bars()

    def _switch_deep(self, on):
        self._deep_wanted = on
        if on:
            self.ctl.set_text_level("deep")                  # needs the fast reader too
        else:
            self.ctl.set_deep(False)
        self._bars()

    def _bars(self):
        level = self.ctl.text_level()
        self.fast_switch.setChecked(level != "off")
        self.deep_switch.setChecked(bool(self.ctl.cfg.get("deep_read", True)) and self.deep_installed)
        b = self.ctl.backlog()
        n, read, done = b["pages"], b["read"], b["deep_done"]
        self.deep_bar.setToolTip(self.deep_tip)
        if n and not self.ctl.hub.is_loaded(self.ctl.eng.prefix):
            self.fast_bar.show_progress(0, 0, "Text read: loading\u2026", "off")
            self.deep_bar.show_progress(0, 0, "Deep read: loading\u2026", "off")
            return
        if level == "off":                                # turned off: yellow, so it is not missed
            self.fast_bar.show_progress(0, 0, "Text read: off" + (f" ({read}/{n})" if n else ""), "disabled")
        elif not n:
            self.fast_bar.show_progress(0, 0, "Text read: no pages yet", "off")
        elif b["fast_wait"] or read < n:
            self.fast_bar.show_progress(read, n, f"Text read: {read}/{n}" + (f" {eta_short(b['fast_eta'])}" if b["fast_wait"] else ""), "idle")
        else:
            self.fast_bar.show_progress(n, n, f"Text read: {n}/{n} \u2713", "ok")
        state = b["deep_state"]
        if state:
            self.deep_bar.show_progress(0, 0, f"Deep read: {state}", "disabled" if state == "off" else "off")
        elif not n:
            self.deep_bar.show_progress(0, 0, "Deep read: no pages yet", "off")
        elif b["deep_areas"] or done < read or read < n:
            areas = b["deep_areas"]
            self.deep_bar.show_progress(done, n, f"Deep read: {done}/{n}" + (f" {eta_short(b['deep_eta'])}" if areas else ""), "idle")
            self.deep_bar.setToolTip(self.deep_tip + f"\n\n{areas} hard area{'s' if areas != 1 else ''} still to read.")
        else:
            self.deep_bar.show_progress(n, n, f"Deep read: {n}/{n} \u2713", "ok")
            now = self.ctl.deep.current
            if b["deep_other"] and now:                   # done here, and carrying on elsewhere
                self.deep_bar.setToolTip(self.deep_tip + f"\n\nThis piece is done. Reading {now[0]} page {now[1]}.")

    def _counts(self):
        red, amber = self.ctl.issues()
        self._bars()
        for chip, items, level, word, icon, shadow in ((self.red_chip, red, "problem", "to retake", "cancel", "#55150b"),
                                                 (self.amber_chip, amber, "check", "to check", "warn", "#8a3d12")):
            chip.setText(f"{len(items)} {word}")
            chip.setIcon(icons.icon(icon, theme.on(level), 18))
            chip.setEnabled(bool(items))         # always shown (no shifting); grey at 0
            if items:
                chip.setStyleSheet(f"QPushButton#count {{ color: {theme.on(level)}; background: {theme.LEVELS[level][0]};"
                                   f" border: none; border-bottom: 3px solid {shadow}; }}")
            else:
                chip.setStyleSheet("")
        self.export_btn.setEnabled(bool(self.ctl.pages))
        if not self.ctl.pages:
            self._show_page(0)

    def _step(self, s):
        self.actions.apply_step(s)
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
