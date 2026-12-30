"""Review: look closely at any page, see why it is red / amber / green, fix its crop or rotation,
keep / retake / discard it, read its text. The photo and the text are in page_reader.py; here are the pages, and which of them to show."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSplitter, QVBoxLayout

from pageturner.ui import icons
from pageturner.ui.widgets.common import more_button, small
from pageturner.ui.widgets.filmstrip import Filmstrip
from pageturner.ui.widgets.totals import Totals
from pageturner.ui.workspaces.page_reader import PageReader


# the pages to show: (what the list of pages knows it as, words, tooltip)
SHOW = ((None, "All pages", "Every page of this piece"), ("problem", "To retake", "Pages with a red problem"), ("check", "To check", "Pages with an amber warning"),
        ("hit", "Matches", "Pages with a word you are looking for"), ("maybe", "Maybe", "Pages with possible matches still to accept or remove"),
        ("unread", "Hard to read", "Pages with much text that could not be read, and not marked as final"))


class ReviewWorkspace(PageReader):
    title, label = "Review", "Check photos"
    tooltip = "Check pages closely, see why a page is flagged, fix crops and rotation, read the text"

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 8, 12, 10)
        root.setSpacing(8)
        self.totals = Totals(ctl)
        self.totals.go_to.connect(self.go_to)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(10)
        root.addWidget(split, 1)
        root.addWidget(self.totals)

        self._then = None                        # (piece, page) to show once the piece is open
        self._others_t = QTimer(self, singleShot=True, interval=1500, timeout=self._count_others)
        ctl.elsewhere.connect(self.totals.refresh)
        ctl.book_changed.connect(self._opened)
        for changed in (ctl.pages_changed, ctl.pages_reset, ctl.page_updated, ctl.page_removed):
            changed.connect(lambda *_: self.totals.soon() if self.showing() else None)
        ctl.pages_changed.connect(self._others_soon)
        ctl.text_changed.connect(lambda prefix, _n: self._others_soon() if prefix != ctl.eng.prefix else self.totals.soon() if self.showing() else None)
        self._build_photo()
        split.addWidget(self.page)

        # ---------------- pages + text
        right = QSplitter(Qt.Orientation.Vertical)
        right.setHandleWidth(10)
        gw = QFrame()
        gw.setObjectName("panel")
        gl = QVBoxLayout(gw)
        gl.setContentsMargins(10, 8, 10, 8)
        fl = QHBoxLayout()
        t = QLabel("Pages")
        t.setObjectName("panelTitle")
        fl.addWidget(t)
        self.all_more, m = more_button("All pages of this piece: make a PDF, split those that look like two, read those not read yet")
        self.split_all = m.addAction("Split pages that look like two\u2026", main._split_suggested)
        self.read_all = m.addAction("Read text on unread pages", lambda: ctl.ocr_backlog())
        m.addSeparator()
        self.pdf = m.addAction(icons.icon("export"), "Export PDF", ctl.export)
        self.pdf.setToolTip("Make one PDF of this piece, with text that can be searched. It is saved in the piece's _export folder. (Ctrl+E)")
        m.aboutToShow.connect(self._all_menu)
        self.show_box = QComboBox()             # which pages: with how many there are of each
        self.show_box.setAccessibleName("Which pages to show")
        self.show_box.setMaxVisibleItems(len(SHOW))
        for key, words, tip in SHOW:
            self.show_box.addItem(words, key)
            self.show_box.setItemData(self.show_box.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
        self.show_box.setToolTip("Show all the pages, or only some of them")
        self.show_box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.look = QPushButton()              # step through what is still to be looked at
        self.look.setObjectName("primary")
        self.look.setToolTip("Go to the next page to retake or to check (N)")
        self.look.clicked.connect(lambda: ctl.next_issue())
        small(self.look, 9)
        self.look.setStyleSheet(self.look.styleSheet().replace("22px", "21px"))       # it has a thicker edge: as tall as the one beside it
        fl.addWidget(self.show_box)
        fl.addStretch()
        fl.addWidget(self.look)
        fl.addWidget(self.all_more)
        gl.addLayout(fl)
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
        self.keep_sel.setToolTip("Clear the warnings on all the selected pages. To select just one again, click it.")
        self.tag_sel.setToolTip("Give all the selected pages a tag. To select just one again, click it.")
        gl.addLayout(sl)
        self.grid = Filmstrip(ctl, main.thumbs, several=True)
        self.grid.page_clicked.connect(ctl.select)
        self.show_box.activated.connect(lambda _i: self._filter(self.show_box.currentData()))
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
        tw = self._build_text()
        self.text.editing_changed.connect(lambda on: gw.setVisible(not on))       # room to type in
        right.addWidget(gw)
        right.addWidget(tw)
        right.setSizes([420, 300])
        split.addWidget(right)
        split.setSizes([900, 420])
        split.setStretchFactor(0, 1)

        ctl.selected.connect(self._show)
        ctl.notes_changed.connect(lambda _n: (self._filters(), self._cover()) if self.showing() else None)
        ctl.pages_reset.connect(lambda: self._filters() if self.showing() else self._no_filters())
        self._follow()
        self._filters()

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
        """Show a page, of any piece. None: just open the piece."""
        if n is None:
            self.ctl.set_book(piece)
        elif piece == self.ctl.eng.prefix:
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

    def deactivated(self):
        self.text.flush()
        self.notes.flush()

    # ------------------------------------------------------------ filters, selection, search
    def _filter(self, key):
        self.grid.model_.set_filter(key)
        self.show_box.setCurrentIndex(self.show_box.findData(key))
        self._counts()

    def _counts(self):
        """How many pages there are of each kind, and how many still need a look."""
        pages, model = list(self.ctl.pages.values()), self.grid.model_
        for i, (key, words, _tip) in enumerate(SHOW):
            k = sum(bool(model.fits(p, key)) for p in pages) if key else len(pages)
            self.show_box.setItemText(i, f"{words} ({k})")
            self.show_box.model().item(i).setEnabled(bool(k) or not key)
        n = sum(map(len, self.ctl.issues()))
        self.look.setText(f"{n} to review \u2192")
        self.look.setVisible(bool(n))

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
            b.setText(f"{label} {k} selected")
            b.setVisible(k > 1)

    def _all_menu(self):
        """What can be done to all the pages just now."""
        ok = bool(self.ctl.eng.prefix) and not self.ctl.redetecting
        self.pdf.setEnabled(bool(self.ctl.pages))
        self.read_all.setEnabled(ok)
        self.split_all.setEnabled(ok and bool(self.ctl.suggested()))
