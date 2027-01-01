"""One page, big: the photo with what can be done to it, and beside it the text, notes and translation, with the possible
matches to accept or remove. Check photos is this with the pages above the text; the pop-up (page_dialog.py) is this alone."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget

from pageturner import adjust as adj
from pageturner.ui import icons, theme
from pageturner.ui.split_dialog import split as split_by_hand
from pageturner.ui.two_pages import shown_axis
from pageturner.ui.widgets.common import more_button, small
from pageturner.ui.widgets.find_bar import FindBar
from pageturner.ui.widgets.notes_panel import NotesPanel, text_and_notes
from pageturner.ui.widgets.translate_bar import TranslationPanel
from pageturner.ui.widgets.maybe_bar import MaybeBar
from pageturner.ui.widgets.image_view import adjusted, load_image, rot_box, upright_size
from pageturner.ui.widgets.photos import photos
from pageturner.ui.widgets.page_menu import add_discard, add_rare
from pageturner.ui.widgets.page_panel import PagePanel
from pageturner.ui.widgets.text_panel import TextPanel, small_button
from pageturner.ui.workspaces.base import Workspace


class PageReader(Workspace):
    """The page shown is the one chosen in the open piece. The pop-up has a page of its own instead, of any piece."""

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.cropping, self._names_w = False, []

    # ------------------------------------------------------------ which page
    @property
    def prefix(self):
        return self.ctl.eng.prefix

    @property
    def n(self):
        return self.ctl.sel

    def here(self):
        """The page shown, if it is one of the open piece."""
        return self.ctl.page(self.n) if self.prefix == self.ctl.eng.prefix else None

    def select(self, n):
        self.ctl.select(n)

    def step(self, d):
        self.ctl.step_page(d)

    def _arrows(self, there):
        self.prev.setEnabled(there)
        self.next.setEnabled(there)

    def _caption(self, n):
        ns = sorted(self.ctl.pages)
        i = ns.index(n) + 1          # short, so it is not cut off: "Page 3 / 40", or "Page 7 (3/40)" after deletions
        return f"Page {n} / {len(ns)}" if i == n else f"Page {n} ({i}/{len(ns)})"

    # ------------------------------------------------------------ what is done to it
    def retake(self):
        self.ctl.retake(self.n)
        self.main.show_workspace(0)

    def keep(self):
        self.ctl.keep(self.n)

    def discard(self):
        self.ctl.discard(self.n)

    def cite(self):
        self.main.copy_citation()

    def _fill_more(self):
        """What the "..." has for the page shown."""
        m = self.more.menu()
        m.clear()
        if self.here():
            add_rare(m, self.ctl, self.n, self)
            m.addSeparator()
            add_discard(m, self.discard)

    def _build_photo(self):
        ctl, main = self.ctl, self.main
        # ---------------- viewer: the same photo panel as Capture, zoomable, with the % read in its checks
        self.page = PagePanel(ctl, main, "No page", aspect=False, interactive=True, text_checks=True,
                              one_line=True, buttons_below=True)
        self.view = self.page.view
        self.view.placeholder = "Pick a page on the right"
        head = self.page.head
        self.prev = QPushButton()
        self.prev.setIcon(icons.icon("back"))
        self.prev.setToolTip("Previous page (\u2190)")
        self.prev.clicked.connect(lambda: self.step(-1))
        self.next = QPushButton()
        self.next.setIcon(icons.icon("next"))
        self.next.setToolTip("Next page (\u2192)")
        self.next.clicked.connect(lambda: self.step(1))
        for b in (self.prev, self.next):
            small(b)
        head.insertWidget(0, self.prev)
        head.insertWidget(1, self.next)
        self.page.title.hide()                   # which page it is, is on the photo
        self.tools, self._tool_text = [], []

        def tool(ic, text, tip, cb):
            b = QPushButton(text)
            b.setIcon(icons.icon(ic))
            b.setToolTip(tip)
            b.setAccessibleName(text)
            small(b, 9)
            b.clicked.connect(cb)
            head.addWidget(b)
            self.tools.append(b)
            self._tool_text.append(text)
            return b
        self.adj_btn = tool("brightness", "Image", "Brightness, contrast and clean background: makes faint or "
                            "stained pages easier to read, on screen, for the text reader and in the PDF. The photo "
                            "file itself is not changed, so you can always put it back.", self.toggle_adjust)
        self.adj_btn.setCheckable(True)
        self.crop_btn = tool("crop", "Crop", "Drag the four corners onto the page's corners, then press Apply", self.start_crop)
        self.area_btn = tool("area", "Read area", PagePanel.AREA_TIP, lambda on: self.page.start_area(on))
        self.area_btn.setCheckable(True)
        tool("retake", "Retake", "Take this page again (R)", self.retake)
        tool("keep", "Keep", "Clear this page's warning (K)", self.keep)
        self.more, menu = more_button("More for this page: split it, read its text again, or discard it")
        menu.aboutToShow.connect(self._fill_more)
        head.addWidget(self.more)
        # crop editing bar
        self.crop_bar = QWidget()
        cb = QHBoxLayout(self.crop_bar)
        cb.setContentsMargins(0, 0, 0, 0)
        hint = QLabel("Drag the four round handles onto the corners of the page.")
        hint.setWordWrap(True)
        hint.setStyleSheet(f"color: {theme.GOLD_HI}; font-weight: 600;")
        self.crop_says = hint
        cb.addWidget(hint, 1)
        for text, tip, fn, name in (("Find edges again", "Let the app find the page edges again", self._crop_redetect, ""),
                                    ("Whole photo", "Use the whole photo without cropping", self._crop_whole, ""),
                                    ("Cancel", "", self.cancel_crop, ""),
                                    ("Apply", "Flatten the page using these corners", self._crop_apply, "primary")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setObjectName(name)
            b.clicked.connect(fn)
            cb.addWidget(b)
        self.crop_bar.hide()
        self.page.layout().insertWidget(self.page.layout().indexOf(self.page.body) + 1, self.crop_bar)
        self._build_adjust_bar()
        hint2 = QLabel("Click a line to find it in the text \u00b7 scroll or double-click to zoom \u00b7 drag to move \u00b7 Delete to discard")
        hint2.setObjectName("info")
        self.page.layout().addWidget(hint2)
        self.hint, self._usual_hint = hint2, hint2.text()
        self.view.area_mode.connect(lambda on: (self.area_btn.setChecked(on), self._say_hint()))

    def _build_text(self):
        """The column beside the photo. Returns it."""
        ctl = self.ctl
        tw = QFrame()
        tw.setObjectName("panel")
        tl = QVBoxLayout(tw)
        tl.setContentsMargins(10, 8, 10, 8)
        self.maybe = MaybeBar(ctl, self.select)                         # accept / remove possible matches
        tl.addWidget(self.maybe)
        # the % read is in the checks under the photo, and so are the match pills
        self.text = TextPanel(ctl, pills_in=self.page.pills)
        self.text.hit_focused.connect(self.page.set_focus)
        self.text.hit_focused.connect(self.maybe.focus_hit)
        self.text.hit_focused.connect(self._go_to_hit)
        self.maybe.go_to.connect(self.text.show_term)
        self.text.line_shown.connect(self.page.set_line)
        self.page.join(self.text)
        # "this looks like a cover": only ever a suggestion
        self.cover_bar = QWidget()
        cv = QHBoxLayout(self.cover_bar)
        cv.setContentsMargins(0, 0, 0, 0)
        self.cover_lbl = QLabel("Looks like a cover. Start a new item here?")
        self.cover_lbl.setWordWrap(True)
        cv.addWidget(self.cover_lbl, 1)
        for text, fn, name in (("Yes\u2026", lambda: self.notes.start_item(), "primary"),
                               ("Not a cover", lambda: ctl.reject_cover(self.n), "")):
            b = QPushButton(text)
            b.setObjectName(name)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            cv.addWidget(b)
        self.cover_bar.hide()
        tl.addWidget(self.cover_bar)
        # "this looks like two pages": split it as it was found, set the line by hand, or say that it is one page
        self.two_bar = QWidget()
        tv = QVBoxLayout(self.two_bar)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.setSpacing(4)
        self.two_lbl = QLabel()
        self.two_lbl.setWordWrap(True)
        tv.addWidget(self.two_lbl)
        tb = QHBoxLayout()
        for text, fn, name, tip in (("Split it", lambda: ctl.split_page(self.n), "primary", "Make two pages of it, cut where they meet. You can undo it."),
                                    ("Choose where\u2026", lambda: split_by_hand(ctl, self.n, self), "", "Look at the photo and set the line yourself"),
                                    ("It is one page", lambda: ctl.one_page(self.n), "", "Leave it as it is and don't ask again")):
            b = QPushButton(text)
            b.setObjectName(name)
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            tb.addWidget(b)
        tb.addStretch()
        tv.addLayout(tb)
        self.two_bar.hide()
        tl.addWidget(self.two_bar)
        self.find = FindBar(ctl, lambda: (self.prefix, self.n), closes=True)
        self.find.go_to.connect(self.select)
        self.find.changed.connect(self._found)
        self.page.find = self.find
        self.text.add_find(self.find)
        self.notes = NotesPanel(ctl, self.view)
        self.page.after_draw = self.notes._draw
        self.tabs = text_and_notes(self.text, self.notes, (self.text.edit_button(), self.text.copy_button(), small_button(
            "cite", "", "Copy a citation for this page, or the pages selected above, ready to paste (Ctrl+Shift+C)",
            self.cite), small_button("findings", "", "<b>Add to findings</b><br>Write down what you found on this page, about a person, a place or anything else.<br>"
                                              "Select words in the text first to quote them.", self._add_finding)))
        self.english = TranslationPanel(ctl)
        self.tabs.addTab(self.english, "Translation")
        self.english.on_have = lambda have: self.tabs.setTabText(2, "Translation \u25cf" if have else "Translation")
        tl.addWidget(self.tabs, 1)
        self.find.asked.connect(lambda: self.tabs.setCurrentIndex(0))
        return tw

    def _go_to_hit(self, i):
        """A tag, or a highlighted word, was pressed: the photo goes to it, and its place in the text is in view."""
        if i < 0 or i >= len(self.text.hits) or self.cropping or not self.page.there():
            return
        self.tabs.setCurrentIndex(0)
        self.page.orig_btn.setChecked(False)
        self.view.show_box(rot_box(self.text.hits[i]["box"], self.page._ref()["rotation"]))

    def _follow(self):
        """Keep up with changes to the page shown."""
        ctl = self.ctl
        ctl.numbers_changing.connect(self._save_typed)
        ctl.pages_changed.connect(lambda: self._show(self.n) if not self.cropping else None)
        ctl.page_updated.connect(lambda n: self._show(n) if (self.prefix, self.n) == (ctl.eng.prefix, n) and not self.cropping else None)

    def _add_finding(self):
        if self.here():
            self.main.add_finding((self.prefix, self.n), self.text.selected_word())

    def _save_typed(self):
        """A page is about to get another number."""
        if self.cropping:
            self.cancel_crop()
        self.text.flush()
        self.notes.flush()
        self._adj_commit()
        self._adj_n, self._adj_base = 0, None

    def _cover(self):
        p = self.here()
        s = p.get("suggest") if p else None
        two = p.get("two") if p and not p["approved"] else None
        self.two_bar.setVisible(bool(two))
        if two:
            self.two_lbl.setText("Looks like two pages, " + ("side by side" if shown_axis(two["axis"], p["rotation"]) == "lr" else "one above the other") + ".")
        self.cover_bar.setVisible(bool(s) and not two)
        self.cover_lbl.setToolTip(s["why"] if s and isinstance(s["why"], str) else ", ".join(s["why"]) if s else "")

    def _found(self):
        self.page.redraw()
        self.text.set_search(self.find.spans(self.prefix, self.n))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._fit_tools)

    def _fit_tools(self):
        """As many of the buttons over the photo have their names as there is room for: Retake and Keep lose theirs last."""
        head = self.page.head
        if not self._names_w:                    # how much room each name takes: measured once, so they never flash off and on
            self._names_w = []
            for b, text in zip(self.tools, self._tool_text):
                b.setText(text)
                full = b.sizeHint().width()
                b.setText("")
                self._names_w.append(full - b.sizeHint().width())
        head.invalidate()
        spare = self.page.width() - 24 - head.sizeHint().width() + sum(w for b, w in zip(self.tools, self._names_w) if b.text())
        for b, text, w in reversed(list(zip(self.tools, self._tool_text, self._names_w))):
            fits = w <= spare
            spare = spare - w if fits else -1    # the ones before it lose theirs too: no gaps
            if bool(b.text()) != fits:
                b.setText(text if fits else "")

    def _show(self, n):
        if not self.showing():                   # shown when the tab is (see activated)
            return
        if self.cropping:
            self.cancel_crop()
        prefix, open_piece = self.prefix, self.prefix == self.ctl.eng.prefix
        if n != self._adj_n or not open_piece:
            self._adj_commit()                    # moving to another page saves what was set on this one
            self._adj_base = None
        p = self.ctl.page(n) if open_piece else None            # only pages of the open piece can be changed
        there = bool(p) or not open_piece and bool(n)
        if not p and self.adj_bar.isVisible():
            self.toggle_adjust(False)
        for b in self.tools:
            b.setEnabled(bool(p))
        self.more.setEnabled(bool(p))
        self.area_btn.setEnabled(there)
        self._arrows(there)
        self.page.piece = None if open_piece else prefix
        self.maybe.show_page(n if there else 0, prefix)
        if not there:
            self.view.caption = ""
            self.page.show_page(0)
            self.text.show_page(0)
            self.notes.show_page(None, 0)
            self.english.show_page(None)
            self._cover()
            return
        self.view.caption = self._caption(n)
        self.crop_btn.setEnabled(bool(p and p.get("original")))
        self.page.show_page(n, keep_focus=True)
        self.text.show(prefix, n)
        self.find.page_changed()
        self._found()
        self.notes.show_page(prefix, n)
        self.english.show_page((prefix, n))
        self._cover()
        QTimer.singleShot(0, self._fit_tools)
        if self.adj_bar.isVisible():
            self._adj_load(p)

    # ------------------------------------------------------------ brightness / contrast
    def _build_adjust_bar(self):
        self._adj_n, self._adj_base = 0, None
        self.adj_bar = QWidget()
        lay = QHBoxLayout(self.adj_bar)
        lay.setContentsMargins(0, 0, 0, 0)
        self.sliders = {}
        for key, label, tip in (("brightness", "Brightness", "Lighter or darker. White paper stays white."),
                                ("contrast", "Contrast", "More contrast makes faint writing darker against the paper.")):
            t = QLabel(label)
            t.setToolTip(tip)
            s = QSlider(Qt.Orientation.Horizontal)
            s.setRange(-100, 100)
            s.setSingleStep(5)
            s.setPageStep(20)
            s.setMinimumWidth(110)
            s.setToolTip(tip + "<br>Double-click the name to put it back to normal.")
            s.valueChanged.connect(self._adj_changed)
            t.mouseDoubleClickEvent = lambda _e, s=s: s.setValue(0)
            lay.addWidget(t)
            lay.addWidget(s, 1)
            self.sliders[key] = s
        self.clean = QCheckBox("Clean background")
        self.clean.setToolTip("Evens out yellowed, stained or shadowed paper so it looks white and the writing "
                              "stands out. Often helps the text reader with old documents.")
        self.clean.toggled.connect(self._adj_changed)
        lay.addWidget(self.clean)
        reset = QPushButton("Normal")
        reset.setToolTip("Put this page back as it was photographed")
        reset.clicked.connect(lambda: self._adj_set(adj.DEFAULT))
        lay.addWidget(reset)
        done = QPushButton("Done")
        done.setObjectName("primary")
        done.setToolTip("Save these settings for this page and read its text again with them")
        done.clicked.connect(lambda: self.toggle_adjust(False))
        lay.addWidget(done)
        self.adj_bar.hide()
        self.page.layout().insertWidget(self.page.layout().indexOf(self.page.body) + 1, self.adj_bar)
        self._preview_t = QTimer(self, singleShot=True, interval=40, timeout=self._adj_preview)
        # the text is read again a moment after the last change, not on every step of a slider
        self._commit_t = QTimer(self, singleShot=True, interval=1500, timeout=self._adj_commit)

    def _adj_values(self):
        return {"brightness": self.sliders["brightness"].value(), "contrast": self.sliders["contrast"].value(),
                "clean": self.clean.isChecked()}

    def _adj_set(self, a):
        a = adj.normalise(a)
        for w in (*self.sliders.values(), self.clean):
            w.blockSignals(True)
        self.sliders["brightness"].setValue(a["brightness"])
        self.sliders["contrast"].setValue(a["contrast"])
        self.clean.setChecked(a["clean"])
        for w in (*self.sliders.values(), self.clean):
            w.blockSignals(False)
        self._adj_changed()

    def _adj_load(self, p):
        """Show the selected page's settings on the controls."""
        self._adj_n = p["n"] if p else 0
        self._adj_base = None
        for w in (*self.sliders.values(), self.clean):
            w.blockSignals(True)
        a = adj.normalise(p.get("adjust") if p else None)
        self.sliders["brightness"].setValue(a["brightness"])
        self.sliders["contrast"].setValue(a["contrast"])
        self.clean.setChecked(a["clean"])
        for w in (*self.sliders.values(), self.clean):
            w.blockSignals(False)
            w.setEnabled(bool(p))

    def toggle_adjust(self, on=None):
        on = (not self.adj_bar.isVisible()) if on is None else bool(on)
        if not on:
            self._adj_commit()
            self._adj_n, self._adj_base = 0, None
        self.adj_btn.setChecked(on)
        self.adj_bar.setVisible(on)
        if on:
            self._adj_load(self.here())
        self._say_hint()

    def _say_hint(self):
        """The line under the photo: what to do now."""
        p = self.here()
        self.hint.setText(PagePanel.AREA_HINT if self.area_btn.isChecked() else
                          f"The page's text is {self._read_too(p)} with these settings, a moment after your last change." if self.adj_bar.isVisible() and p else
                          self._usual_hint)

    def _adj_changed(self, *_):
        self._preview_t.start()
        self._commit_t.start()

    def _adj_preview(self):
        """Redraw the page with the slider values straight away (from a copy in memory, so dragging stays smooth)."""
        p = self.ctl.page(self._adj_n)
        if not p or self.cropping:
            return
        if self._adj_base is None:
            self._adj_base = load_image(p["path"], p["rotation"], max_side=1600)
        self.view.set_image(adjusted(self._adj_base, self._adj_values()), keep_zoom=True)
        self.page.redraw()

    def _adj_commit(self):
        self._commit_t.stop()
        p = self.ctl.pages.get(self._adj_n)
        if p and self._adj_values() != adj.normalise(p.get("adjust")):
            self.ctl.set_adjust(p["n"], self._adj_values())

    # ------------------------------------------------------------ crop editing
    def start_crop(self):
        p = self.here()
        if not p or not p.get("original"):
            self.main.toast.show_message("This page has no original photo to re-crop.")
            return
        self.toggle_adjust(False)
        self.view.draw_area(False)
        self.cropping = True
        self.notes.add_btn.setChecked(False)
        self.view.set_pins([])
        self.view.set_image(photos().get(p["original"]))
        self.view.set_overlay()
        quad = None
        if p.get("quad"):
            W, H = upright_size(p["original"])
            quad = [(x / W, y / H) for x, y in p["quad"]]
        self.view.start_crop(quad)
        self.crop_says.setText("Drag the four round handles onto the corners of the page." + (f" Its text is then {self._read_too(p)}." if self._will_read(p) else ""))
        self.crop_bar.show()
        for b in self.tools:
            b.setEnabled(False)
        self.more.setEnabled(False)
        self.page.set_buttons_enabled(False)

    def _will_read(self, p):
        """Whether the text of the page is read again when its crop changes."""
        return self.ctl.cfg.get("auto_ocr", True) or self.ctl.ocr_page(p["n"]) is not None

    def _read_too(self, p):
        return "read and deep read again" if self.ctl.then_deep(p["n"]) else "read again"

    def cancel_crop(self):
        self.cropping = False
        self.view.cancel_crop()
        self.crop_bar.hide()
        for b in self.tools:
            b.setEnabled(True)
        self.page.set_buttons_enabled(True)
        self._show(self.n)

    def _crop_apply(self):
        p = self.here()
        q = self.view.crop_quad()
        if p and q:
            W, H = upright_size(p["original"])
            self.ctl.recrop(p["n"], quad=[(x * W, y * H) for x, y in q])
        self.cancel_crop()

    def _crop_redetect(self):
        self.ctl.recrop(self.n)
        self.cancel_crop()

    def _crop_whole(self):
        self.ctl.recrop(self.n, crop=False)
        self.cancel_crop()
