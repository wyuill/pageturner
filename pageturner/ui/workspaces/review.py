"""Review: look closely at any page, see why it is red / amber / green, fix its crop or rotation,
keep / retake / discard it, read its text."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QSlider,
                               QSplitter, QVBoxLayout, QWidget)

from pageturner import adjust as adj
from pageturner.ui import icons, theme
from pageturner.ui.split_dialog import split as split_by_hand
from pageturner.ui.two_pages import shown_axis
from pageturner.ui.widgets.common import more_button, small
from pageturner.ui.widgets.filmstrip import Filmstrip
from pageturner.ui.widgets.find_bar import FindBar
from pageturner.ui.widgets.notes_panel import NotesPanel, text_and_notes
from pageturner.ui.widgets.totals import Totals
from pageturner.ui.widgets.translate_bar import TranslationPanel
from pageturner.ui.widgets.maybe_bar import MaybeBar
from pageturner.ui.widgets.image_view import adjusted, load_image, upright_size
from pageturner.ui.widgets.photos import photos
from pageturner.ui.widgets.page_panel import PagePanel
from pageturner.ui.widgets.text_panel import TextPanel, small_button
from pageturner.ui.workspaces.base import Workspace


class PagesPanel(QFrame):
    """The pages of the piece. Made very low, to give the text the room, it leaves out the row of buttons."""
    row = None

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.row:
            self.row.setVisible(self.height() >= 170)


class ReviewWorkspace(Workspace):
    title, label = "Review", "Check photos"
    tooltip = "Check pages closely, see why a page is flagged, fix crops and rotation, read the text"

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.cropping, self._names_w = False, []
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 10)
        root.setSpacing(8)
        self.totals = Totals(ctl)
        self.totals.go_to.connect(self.go_to)
        root.addWidget(self.totals)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(10)
        root.addWidget(split, 1)

        # ---------------- viewer: the same photo panel as Capture, zoomable, with the % read in its checks
        self.page = PagePanel(ctl, main, "No page", aspect=False, interactive=True, text_checks=True,
                              one_line=True)
        self.view = self.page.view
        self.view.placeholder = "Pick a page on the right"
        head = self.page.head
        self.prev = QPushButton()
        self.prev.setIcon(icons.icon("back"))
        self.prev.setToolTip("Previous page (\u2190)")
        self.prev.clicked.connect(lambda: ctl.step_page(-1))
        self.next = QPushButton()
        self.next.setIcon(icons.icon("next"))
        self.next.setToolTip("Next page (\u2192)")
        self.next.clicked.connect(lambda: ctl.step_page(1))
        for b in (self.prev, self.next):
            small(b)
        head.insertWidget(0, self.prev)
        head.insertWidget(1, self.next)
        self.page.title.hide()                   # which page it is, is on the photo
        self._then = None                        # (piece, page) to show once the piece is open
        self._others_t = QTimer(self, singleShot=True, interval=1500, timeout=self._count_others)
        ctl.elsewhere.connect(self.totals.refresh)
        ctl.book_changed.connect(self._opened)
        for changed in (ctl.pages_changed, ctl.pages_reset, ctl.page_updated, ctl.page_removed):
            changed.connect(lambda *_: self.totals.soon() if self.showing() else None)
        ctl.pages_changed.connect(self._others_soon)
        ctl.text_changed.connect(lambda prefix, _n: self._others_soon() if prefix != ctl.eng.prefix else self.totals.soon() if self.showing() else None)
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
        tool("retake", "Retake", "Take this page again (R)", lambda: (ctl.retake(ctl.sel), main.show_workspace(0)))
        tool("keep", "Keep", "Clear this page's warning (K)", lambda: ctl.keep(ctl.sel))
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
        self.page.layout().insertWidget(1, self.crop_bar)
        self._build_adjust_bar()
        hint2 = QLabel("Click a line to find it in the text \u00b7 scroll or double-click to zoom \u00b7 drag to move \u00b7 right-click to discard")
        hint2.setObjectName("info")
        self.page.layout().addWidget(hint2)
        self.hint, self._usual_hint = hint2, hint2.text()
        self.view.area_mode.connect(lambda on: (self.area_btn.setChecked(on), self._say_hint()))
        split.addWidget(self.page)

        # ---------------- pages + text
        right = QSplitter(Qt.Orientation.Vertical)
        right.setHandleWidth(10)
        gw = PagesPanel()
        gw.setMinimumHeight(110)
        gw.setObjectName("panel")
        gl = QVBoxLayout(gw)
        gl.setContentsMargins(10, 8, 10, 8)
        fl = QHBoxLayout()
        t = QLabel("Pages")
        t.setObjectName("panelTitle")
        fl.addWidget(t)
        self.all_more, m = more_button("All pages of this piece: split those that look like two, read those not read yet")
        self.split_all = m.addAction("Split pages that look like two\u2026", main._split_suggested)
        self.read_all = m.addAction("Read text on unread pages", lambda: ctl.ocr_backlog())
        m.aboutToShow.connect(self._all_menu)
        fl.addWidget(self.all_more)
        fl.addStretch()
        self.fgroup = QButtonGroup(self)
        self.names = {}                        # what each filter is called: the number of pages is put after it
        for i, (label, key, tip) in enumerate((("All", None, "Every page"), ("Retake", "problem", "Pages with a red problem"),
                                               ("Check", "check", "Pages with an amber warning"),
                                               ("Matches", "hit", "Pages with word-list matches"))):
            b = QPushButton(label)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setToolTip(tip)
            b.setProperty("key", key)
            self.fgroup.addButton(b, i)
            self.names[b] = label
            fl.addWidget(b)
        self.others = QPushButton("More")      # the filters that are needed less often
        self.others.setObjectName("chip")
        self.others.setCheckable(True)
        self.others.setToolTip("Show only the pages with much text that could not be read, or those with possible matches")
        self.fgroup.addButton(self.others, len(self.names))
        om = QMenu(self.others)
        om.setToolTipsVisible(True)
        self.other = {}
        for label, key, tip in (("Unread", "unread", "Pages with much text that could not be read, and not marked as final"),
                                ("Maybe", "maybe", "Pages with possible matches still to accept or remove")):
            a = om.addAction(label, lambda key=key: self._filter(key))
            a.setToolTip(tip)
            self.other[key] = (a, label)
        om.aboutToHide.connect(lambda: QTimer.singleShot(0, self._marked))
        self.others.setMenu(om)
        fl.addWidget(self.others)
        gl.addLayout(fl)
        gw.row = QWidget()
        ll = QHBoxLayout(gw.row)
        ll.setContentsMargins(0, 0, 0, 0)
        self.look = QPushButton()              # step through what is still to be looked at
        self.look.setObjectName("primary")
        self.look.setToolTip("Go to the next page to retake or to check (N)")
        self.look.clicked.connect(lambda: ctl.next_issue())
        small(self.look, 9)
        self.look.setStyleSheet(self.look.styleSheet() + " QPushButton { border-bottom-width: 2px; }")        # as tall as the one beside it
        self.fine = QLabel()
        self.fine.setObjectName("info")
        self.pdf = QPushButton("Export PDF")
        self.pdf.setIcon(icons.icon("export"))
        self.pdf.setToolTip("Make one PDF of this piece, with text that can be searched. It is saved in the piece's _export folder. (Ctrl+E)")
        self.pdf.clicked.connect(ctl.export)
        small(self.pdf, 9)
        ll.addWidget(self.look)
        ll.addWidget(self.fine)
        ll.addStretch()
        ll.addWidget(self.pdf)
        gl.addWidget(gw.row)
        self._counts_t = QTimer(self, singleShot=True, interval=150, timeout=self._counts)
        sl = QHBoxLayout()
        self.tag_box, self.item_box = QComboBox(), QComboBox()
        self.tag_box.setToolTip("Show only pages with this tag")
        self.item_box.setToolTip("Show only the pages of one item")
        sl.addWidget(self.tag_box)
        sl.addWidget(self.item_box, 1)
        self.keep_sel, self.tag_sel = QPushButton(), QPushButton()
        for b in (self.keep_sel, self.tag_sel):
            b.setObjectName("chip")
            b.hide()
            sl.addWidget(b)
        self.keep_sel.setToolTip("Clear the warnings on all the selected pages (Ctrl or Shift + click to select)")
        gl.addLayout(sl)
        self.grid = Filmstrip(ctl, main.thumbs, several=True)
        self.grid.page_clicked.connect(ctl.select)
        self.fgroup.idClicked.connect(lambda i: self._filter(self.fgroup.button(i).property("key")) if i < len(self.names) else None)
        for changed in (ctl.pages_changed, ctl.pages_reset, ctl.page_updated, ctl.page_removed):
            changed.connect(lambda *_: self._counts_t.start() if self.showing() and not self._counts_t.isActive() else None)
        self.grid.setMinimumHeight(0)          # so that the text can have nearly all of the height
        gl.addWidget(self.grid)
        self.keep_sel.clicked.connect(self.grid.keep_selected)
        self.tag_sel.clicked.connect(self.grid.tag_selected)
        self.grid.selectionModel().selectionChanged.connect(lambda *_: self._selection())
        self.grid.model_.modelReset.connect(self._selection)
        self.tag_box.activated.connect(lambda _i: self.grid.model_.set_tag(self.tag_box.currentData()))
        self.item_box.activated.connect(lambda _i: self.grid.model_.set_item(self.item_box.currentData()))
        tw = QFrame()
        tw.setObjectName("panel")
        tl = QVBoxLayout(tw)
        tl.setContentsMargins(10, 8, 10, 8)
        t2 = QLabel("Page text")
        t2.setObjectName("panelTitle")
        t2.hide()                              # the "Page text" tab below already says so
        self.maybe = MaybeBar(ctl)                         # accept / remove possible matches
        tl.addWidget(self.maybe)
        # the % read is in the checks under the photo, and so are the match pills
        self.text = TextPanel(ctl, stats=False, pills_in=self.page.pills)
        self.text.set_title(t2)
        self.text.hit_focused.connect(self.page.set_focus)
        self.text.hit_focused.connect(self.maybe.focus_hit)
        self.maybe.go_to.connect(self.text.show_term)
        self.text.line_shown.connect(self.page.set_line)
        self.page.join(self.text)
        self.text.editing_changed.connect(lambda on: gw.setVisible(not on))       # room to type in
        # "this looks like a cover": only ever a suggestion
        self.cover_bar = QWidget()
        cv = QHBoxLayout(self.cover_bar)
        cv.setContentsMargins(0, 0, 0, 0)
        self.cover_lbl = QLabel("Looks like a cover. Start a new item here?")
        self.cover_lbl.setWordWrap(True)
        cv.addWidget(self.cover_lbl, 1)
        for text, fn, name in (("Yes\u2026", lambda: self.notes.start_item(), "primary"),
                               ("Not a cover", lambda: ctl.reject_cover(ctl.sel), "")):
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
        for text, fn, name, tip in (("Split it", lambda: ctl.split_page(ctl.sel), "primary", "Make two pages of it, cut where they meet. You can undo it."),
                                    ("Choose where\u2026", lambda: split_by_hand(ctl, ctl.sel, self), "", "Look at the photo and set the line yourself"),
                                    ("It is one page", lambda: ctl.one_page(ctl.sel), "", "Leave it as it is and don't ask again")):
            b = QPushButton(text)
            b.setObjectName(name)
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            tb.addWidget(b)
        tb.addStretch()
        tv.addLayout(tb)
        self.two_bar.hide()
        tl.addWidget(self.two_bar)
        self.find = FindBar(ctl, lambda: (ctl.eng.prefix, ctl.sel), closes=True)
        self.find.go_to.connect(ctl.select)
        self.find.changed.connect(self._found)
        self.page.find = self.find
        self.text.add_find(self.find)
        self.notes = NotesPanel(ctl, self.view)
        self.page.after_draw = self.notes._draw
        self.tabs = text_and_notes(self.text, self.notes, (self.text.edit_button(), self.text.copy_button(), small_button(
            "cite", "", "Copy a citation for this page, or the pages selected above, ready to paste (Ctrl+Shift+C)",
            main.copy_citation), small_button("findings", "", "<b>Add to findings</b><br>Write down what you found on this page, about a person, a place or anything else.<br>"
                                              "Select words in the text first to quote them.", self._add_finding)))
        self.english = TranslationPanel(ctl)
        self.tabs.addTab(self.english, "Translation")
        self.english.on_have = lambda have: self.tabs.setTabText(2, "Translation \u25cf" if have else "Translation")
        tl.addWidget(self.tabs, 1)
        self.find.asked.connect(lambda: self.tabs.setCurrentIndex(0))
        right.addWidget(gw)
        right.addWidget(tw)
        right.setSizes([420, 300])
        split.addWidget(right)
        split.setSizes([900, 420])
        split.setStretchFactor(0, 1)

        ctl.selected.connect(self._show)
        ctl.numbers_changing.connect(self._save_typed)
        ctl.notes_changed.connect(lambda _n: (self._filters(), self._cover()) if self.showing() else None)
        ctl.pages_reset.connect(lambda: self._filters() if self.showing() else self._no_filters())
        ctl.pages_changed.connect(lambda: self._show(ctl.sel) if not self.cropping else None)
        self._filters()
        ctl.page_updated.connect(lambda n: self._show(n) if n == ctl.sel and not self.cropping else None)

    @property
    def search_boxes(self):
        return self.page.extra

    @search_boxes.setter
    def search_boxes(self, v):
        self.page.extra = v

    def activated(self):
        self._filters()
        self._counts()
        self._show(self.ctl.sel)
        self._fit_tools()
        self.totals.refresh()
        self._others_soon()

    # ------------------------------------------------------------ all pieces together
    def _others_soon(self):
        if not self._others_t.isActive():
            self._others_t.start()

    def _count_others(self):
        if self.showing() and not self.ctl.count_elsewhere():
            self._others_t.start()               # still loading, or counting already

    def go_to(self, piece, n):
        """Show a page, of any piece."""
        if piece == self.ctl.eng.prefix:
            self.ctl.select(n)
        else:
            self._then = piece, n                # shown once it is open
            self.ctl.set_book(piece)

    def _opened(self, prefix):
        then, self._then = self._then, None
        if then and then[0] == prefix and self.ctl.page(then[1]):
            self.ctl.select(then[1])
        self.totals.refresh()
        self._others_soon()

    def _add_finding(self):
        if self.ctl.page(self.ctl.sel):
            self.main.add_finding((self.ctl.eng.prefix, self.ctl.sel), self.text.selected_word())

    def _save_typed(self):
        """A page is about to get another number."""
        if self.cropping:
            self.cancel_crop()
        self.text.flush()
        self.notes.flush()
        self._adj_commit()
        self._adj_n, self._adj_base = 0, None

    def deactivated(self):
        self.text.flush()
        self.notes.flush()

    # ------------------------------------------------------------ filters, selection, search
    def _filter(self, key):
        self.grid.model_.set_filter(key)
        self._marked()
        self._counts()

    def _marked(self):
        """The filter in use is the one that looks pressed."""
        key = self.grid.model_.filter
        next((b for b in self.fgroup.buttons() if b is not self.others and b.property("key") == key), self.others).setChecked(True)
        self.others.setText(self.other[key][1] if key in self.other else "More")

    def _counts(self):
        """How many pages each filter shows, and how many still need a look."""
        pages, model = list(self.ctl.pages.values()), self.grid.model_

        def many(key):
            return sum(bool(model.fits(p, key)) for p in pages)
        for b, label in self.names.items():
            if key := b.property("key"):
                k = many(key)
                b.setText(f"{label} {k}" if k else label)
                b.setEnabled(bool(k) or b.isChecked())
        for key, (a, label) in self.other.items():
            k = many(key)
            a.setText(f"{label} ({k})")
            a.setEnabled(bool(k))
        n = sum(map(len, self.ctl.issues()))
        self.look.setText(f"{n} page{'s' if n != 1 else ''} to look at: next")
        self.look.setVisible(bool(n))
        self.fine.setText("No page needs a look" if pages else "")
        self.fine.setVisible(not n)
        self.pdf.setEnabled(bool(pages))

    def _no_filters(self):
        """Another piece was opened: its tags and items are others."""
        self.grid.model_.tag = self.grid.model_.item = ""
        self.grid.model_.reset()

    def _filters(self):
        model = self.grid.model_
        tags = sorted({t for n in self.ctl.pages for t in self.ctl.entry(n)["tags"]}, key=str.lower)
        items = [(i["title"], i["start_uid"]) for i, _ns in self.ctl.item_ranges()]
        for box, every, rows, current, apply in (
                (self.tag_box, "All tags", [(t, t) for t in tags], model.tag, model.set_tag),
                (self.item_box, "All items", items, model.item, model.set_item)):
            box.blockSignals(True)
            box.clear()
            box.addItem(every, "")
            for label, key in rows:
                box.addItem(label, key)
            i = box.findData(current) if current else 0
            box.setCurrentIndex(max(i, 0))
            box.blockSignals(False)
            box.setVisible(bool(rows))
            if current and i < 0:                   # that tag or item has gone: show everything again
                apply("")

    def _selection(self):
        k = len(self.grid.selected_pages())
        for b, label in ((self.keep_sel, "Keep"), (self.tag_sel, "Tag")):
            b.setText(f"{label} {k}")
            b.setVisible(k > 1)

    def _cover(self):
        p = self.ctl.page(self.ctl.sel)
        s = p.get("suggest") if p else None
        two = p.get("two") if p and not p["approved"] else None
        self.two_bar.setVisible(bool(two))
        if two:
            self.two_lbl.setText("Looks like two pages, " + ("side by side" if shown_axis(two["axis"], p["rotation"]) == "lr" else "one above the other") + ".")
        self.cover_bar.setVisible(bool(s) and not two)
        self.cover_lbl.setToolTip(s["why"] if s and isinstance(s["why"], str) else ", ".join(s["why"]) if s else "")

    def _all_menu(self):
        """What can be done to all the pages just now."""
        ok = bool(self.ctl.eng.prefix) and not self.ctl.redetecting
        self.read_all.setEnabled(ok)
        self.split_all.setEnabled(ok and bool(self.ctl.suggested()))

    def _found(self):
        self.page.redraw()
        self.text.set_search(self.find.spans(self.ctl.eng.prefix, self.ctl.sel))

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
        if n != self._adj_n:
            self._adj_commit()                    # moving to another page saves what was set on this one
            self._adj_base = None
        p = self.ctl.page(n)
        for b in self.tools:
            b.setEnabled(bool(p))
        self.prev.setEnabled(bool(p))
        self.next.setEnabled(bool(p))
        self.maybe.show_page(n if p else 0)
        if not p:
            self.view.caption = ""
            self.page.show_page(0)
            self.text.show_page(0)
            self.notes.show_page(None, 0)
            self.english.show_page(None)
            self._cover()
            return
        ns = sorted(self.ctl.pages)
        i = ns.index(n) + 1          # short, so it is not cut off: "Page 3 / 40", or "Page 7 (3/40)" after deletions
        self.view.caption = (f"Page {n} / {len(ns)}" if i == n else f"Page {n} ({i}/{len(ns)})")
        self.crop_btn.setEnabled(bool(p.get("original")))
        self.page.show_page(n, keep_focus=True)
        self.text.show_page(n)
        self.find.page_changed()
        self._found()
        self.notes.show_page(self.ctl.eng.prefix, n)
        self.english.show_page((self.ctl.eng.prefix, n))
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
        self.page.layout().insertWidget(2, self.adj_bar)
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
            self._adj_load(self.ctl.page(self.ctl.sel))
        self._say_hint()

    def _say_hint(self):
        """The line under the photo: what to do now."""
        p = self.ctl.page(self.ctl.sel)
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
        p = self.ctl.page(self.ctl.sel)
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
        self._show(self.ctl.sel)

    def _crop_apply(self):
        p = self.ctl.page(self.ctl.sel)
        q = self.view.crop_quad()
        if p and q:
            W, H = upright_size(p["original"])
            self.ctl.recrop(p["n"], quad=[(x * W, y * H) for x, y in q])
        self.cancel_crop()

    def _crop_redetect(self):
        self.ctl.recrop(self.ctl.sel)
        self.cancel_crop()

    def _crop_whole(self):
        self.ctl.recrop(self.ctl.sel, crop=False)
        self.cancel_crop()
