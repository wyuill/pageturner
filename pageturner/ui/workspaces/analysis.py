"""Analysis: tools that work on the text of the pages that have been read.

Tabs: Search (and every date, in order) · Matches (every word-list match in its sentence) · Full text · Entities and Network
(names_tabs.py) · Translation (translation_tab.py) · Findings (findings_tab.py) · Timeline and map (timeline_tab.py). Every list shows a thumbnail beside each page; click it (or the page name) to open the
page big with its text, and move to the pages before and after. Under each row: copy its text, tag its page, cite it.

To add a tool: write a QWidget with an optional refresh() and add it in AnalysisWorkspace.__init__."""
import html
from collections import Counter
from functools import partial
from pathlib import Path

from PySide6.QtCore import QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QCursor, QPainter, QPixmap, QTextCursor, QTextDocument
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMenu, QPushButton, QSizePolicy, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from pageturner import dates
from pageturner import entities
from pageturner.deep_read import in_place
from pageturner.results import all_hits, only_fast
from pageturner.search import page_text, search_pages, sentence_context, span_box
from pageturner.ui import icons, theme
from pageturner.ui.widgets.common import small
from pageturner.ui.widgets.filmstrip import ThumbCache
from pageturner.ui.widgets.granularity import Granularity
from pageturner.ui.widgets.notes_panel import split_tags
from pageturner.ui.widgets.term_picker import TermPicker
from pageturner.ui.widgets.text_panel import plain_text
from pageturner.ui.workspaces.base import Workspace

THUMB_W, THUMB_H = 78, 105
# what you added to a page yourself: (shown where a search finds it, the same when the page's own text is shown)
ADDED = {"note": ("In your note", "also in your note"), "tag": ("Your tag", "also your tag"), "pin": ("In your pin note", "also in your pin note"),
         "item": ("Item title", "also the item's title")}
SEARCHES = "Type a word to look for it in the text, and in your notes, tags and titles. The dates on the pages are listed here too, once some have been read."
DEEP = "\u25c6"                  # the sign for text the deep read found
DRAW = 40                   # rows drawn at first, and again each time the end of them is reached


def piece_label(ctl, prefix):
    return "" if prefix == ctl.eng.prefix else f"{html.escape(prefix)} \u00b7 "


def mark(text, a, b, level="HIT"):
    bg, fg = theme.HIT_HL if level == "HIT" else theme.MAYBE_HL
    return (html.escape(text[:a]) + f"<span style='background:{bg}; color:{fg}; font-weight:700'>&nbsp;{html.escape(text[a:b])}&nbsp;</span>"
            + html.escape(text[b:]))


class ThumbBrowser(QTextBrowser):
    """Rich text rows with page thumbnails that load in the background. Links starting 'open:' are emitted."""
    open_link = Signal(str)

    def __init__(self, ctl, thumbs, parent=None):
        super().__init__(parent)
        self.ctl, self.thumbs = ctl, thumbs
        self.setOpenLinks(False)
        self.anchorClicked.connect(lambda u: self.open_link.emit(u.toString()))
        self.waiting = {}                    # thumb cache key -> resource url
        self.refs = {}                       # resource url -> page ref
        self.filling = False                 # the html is being replaced, so the scroll bar's jumps mean nothing
        self.rows, self.drawn = [], 0        # functions that give each row's html, and how many have been drawn
        self.placeholder = self._framed(None)
        thumbs.ready.connect(self._ready)
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    @staticmethod
    def _framed(pm):
        """A thumbnail on a sheet of a fixed size, so the rows do not move as the pictures arrive."""
        out = QPixmap(THUMB_W * 2, THUMB_H * 2)
        out.fill(QColor(theme.VIEW_BG))
        if pm is not None:
            s = pm.scaled(out.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            p = QPainter(out)
            p.drawPixmap((out.width() - s.width()) // 2, (out.height() - s.height()) // 2, s)
            p.end()
        else:                                # a loading bar
            p = QPainter(out)
            p.fillRect(QRect(28, THUMB_H - 5, THUMB_W * 2 - 56, 10), QColor(theme.BTN_HI))
            p.fillRect(QRect(28, THUMB_H - 5, (THUMB_W * 2 - 56) // 3, 10), QColor(theme.GOLD_DK))
            p.end()
        return out

    def thumb(self, ref, link):
        url = f"thumb:{ref['prefix']}/{ref['n']}"
        self.refs[url] = ref
        return f"<a href='{link}'><img src='{url}' width={THUMB_W} height={THUMB_H}></a>"

    def set_rows(self, body):
        """All the html at once."""
        self.show_rows([lambda: body] if body else [])

    def show_rows(self, rows, keep=False):
        """Rows as functions giving html: only the first are drawn, and more as you scroll to them. keep: the same list as before
        with small changes, so stay at the same place in it."""
        self.waiting, sb = {}, self.verticalScrollBar()
        was, at = (self.drawn, sb.value()) if keep else (0, 0)
        self.rows, self.drawn = rows, min(max(DRAW, was), len(rows))
        self.filling = True
        self.setHtml("".join(r() for r in rows[:self.drawn]))
        self.document().documentLayout().documentSize()      # lay it all out now, so the bar knows its length
        sb.setValue(at)
        self.filling = False

    def _scrolled(self, at):
        sb = self.verticalScrollBar()
        if not self.filling and self.drawn < len(self.rows) and at >= sb.maximum() - self.viewport().height():
            more, self.drawn = self.rows[self.drawn:self.drawn + DRAW], min(self.drawn + DRAW, len(self.rows))
            cur = QTextCursor(self.document())
            cur.movePosition(QTextCursor.MoveOperation.End)
            cur.insertHtml("".join(r() for r in more))

    def loadResource(self, kind, url):
        if kind == QTextDocument.ResourceType.ImageResource and url.scheme() == "thumb":
            ref = self.refs.get(url.toString())
            if ref:
                pm = self.thumbs.get(ref)
                if pm is not None and not pm.isNull():
                    return self._framed(pm)
                self.waiting[ThumbCache.key(ref)] = url.toString()
            return self.placeholder
        return super().loadResource(kind, url)

    def _ready(self, key):
        url = self.waiting.pop(key, None)
        if url:
            pm = self.thumbs.cache.get(key)
            if pm is not None and not pm.isNull():
                self.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(url), self._framed(pm))
                self.viewport().update()


def row(thumb_html, content):
    return (f"<table width='100%' cellspacing=0 cellpadding=5><tr><td width={THUMB_W + 8} valign=top>{thumb_html}</td>"
            f"<td valign=top>{content}</td></tr></table><hr>")


class _Tab(QWidget):
    """Shared bits: a header row, an info line, the thumbnail list, and opening pages in the pop-up."""

    def __init__(self, ctl, main):
        super().__init__()
        self.ctl, self.main = ctl, main
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(14, 12, 14, 12)
        self.lay.setSpacing(8)
        self.top = QHBoxLayout()
        self.lay.addLayout(self.top)
        self.info = QLabel()
        self.info.setObjectName("muted")
        self.info.setWordWrap(True)
        self.lay.addWidget(self.info)
        self.list = ThumbBrowser(ctl, main.thumbs)
        self.list.open_link.connect(self._open)
        self.lay.addWidget(self.list, 1)
        self.keys, self.links, self.extra = [], [], {}
        self.info.hide()                     # there when it has something to say
        self.texts, self.quotes = {}, {}     # link number -> a function giving the text to copy, and the words to quote
        self.dirty, self.again = True, False

    def say(self, text, tip=""):
        """What the list shows, in a few words, and more about it in the tooltip."""
        self.info.setText(text)
        self.info.setToolTip(tip)
        self.info.setVisible(bool(text))

    def say_beside(self):
        """Say it in the row of choices, rather than in a line of its own."""
        self.lay.removeWidget(self.info)
        self.info.setWordWrap(False)
        self.info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.top.addWidget(self.info, 1)

    def mark_dirty(self):
        """Something has changed in the background: list it again, at the same place."""
        self.dirty = True
        if self.isVisible():
            self._refresh_again()

    def _refresh_again(self):
        self.again = True
        try:
            self.refresh()
        finally:
            self.again = False

    def showEvent(self, e):
        super().showEvent(e)
        if self.dirty:
            self._refresh_again()

    def refresh(self):
        self.dirty = False

    # ------------------------------------------------------------ rows
    def start_rows(self):
        self.keys, self.links, self.extra, self.texts, self.quotes = [], [], {}, {}, {}

    def add_link(self, key, focus=-1, text=None, quote=None):
        """A new row for a page: its link number. text() gives what "Copy text" copies. quote() gives the words of the page itself that a
        finding could quote: nothing for a row that is about a tag, a note of yours or a whole page."""
        i = len(self.links)
        self.links.append((key, focus))
        self.quotes[i] = quote or (lambda: "")
        self.texts[i] = text or (lambda: plain_text(pg) if (pg := self.ctl.hub.get(*key)) else "")
        return i

    def page_row(self, i, content):
        """The html of row i: the page's picture, the content, and what can be done with it."""
        key = self.links[i][0]
        tags = "".join(f" <span style='background:{theme.PANEL2}'>&nbsp;{html.escape(t)}&nbsp;</span>" for t in self.ctl.tags_of(*key))
        style = f"style='text-decoration:none; color:{theme.GOLD}'"
        acts = " &nbsp;&nbsp; ".join(f"<a href='{k}:{i}' {style}>{label}</a>" for k, label in
                                     (("copy", "Copy text"), ("tag", "Tag\u2026"), ("cite", "Cite"), ("find", "Add to findings\u2026"), *self.row_links()))
        return row(self.list.thumb(self.ctl.page_ref(*key), f"open:{i}"),
                   f"{content}<div style='font-size:11pt; margin-top:5px'>{acts}{' &nbsp;&nbsp; ' + tags if tags else ''}</div>")

    def row_links(self):
        """More to do with a page than every list has: [(what _open is given, words)]."""
        return ()

    def _open(self, link):
        what, _, i = link.partition(":")
        if not i.isdigit() or int(i) >= len(self.links):
            return
        key, focus = self.links[int(i)]
        if what == "open":
            self.main.open_page(self.keys, self.keys.index(key), focus=focus, extra=self.extra)
        elif what == "copy":
            self._copy(self.texts[int(i)](), "Copied the text")
        elif what == "cite":
            text = self.ctl.citation_for([key[1]], key[0])
            self._copy(text, f"Copied: {text}")
        elif what == "find":
            self.main.add_finding(key, self.quotes[int(i)](), getattr(self, "sid", None))
        elif what == "tag":
            self.tag_menu(key).exec(QCursor.pos())

    def _copy(self, text, said):
        QApplication.clipboard().setText(text)
        self.main.toast.show_message(said)

    def tag_menu(self, key):
        """The tags used so far, ticked if the page has them, and a new one."""
        have = self.ctl.tags_of(*key)
        m = QMenu(self)
        m.addAction("New tag\u2026", lambda: self._new_tag(key))
        m.addSeparator()
        for t in self.ctl.all_tags():
            a = m.addAction(t)
            a.setCheckable(True)
            on = t.lower() in (x.lower() for x in have)
            a.setChecked(on)
            a.triggered.connect(lambda _c=False, t=t, on=on: self._tag(
                key, [x for x in have if x.lower() != t.lower()] if on else have + [t], f"{t} {'taken off' if on else 'added to'} page {key[1]}"))
        return m

    def _new_tag(self, key):
        text, ok = QInputDialog.getText(self, "Tag the page", f"New tag for {key[0]} page {key[1]} (commas between several):")
        if ok and split_tags(text):
            self._tag(key, self.ctl.tags_of(*key) + split_tags(text), f"{', '.join(split_tags(text))} added to page {key[1]}")

    def _tag(self, key, tags, said):
        self.ctl.set_tags(*key, tags)
        self.main.toast.show_message(said)


class SearchTab(_Tab):
    """Words, dates, or both. With words, the pages that have them; with a time chosen too, only those with a date in it. With no
    words, every date written on the pages, in date order."""

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.found, self.lines_of, self.dates_old = [], {}, True          # the dates on the pages, looked for only when needed
        self.timer = QTimer(self, singleShot=True, interval=250, timeout=self._show)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Type a name, number or word\u2026")
        self.q.setStyleSheet("font-size: 15pt; padding: 8px;")
        self.q.setClearButtonEnabled(True)
        self.q.setMinimumWidth(260)
        self.top.addWidget(self.q, 1)
        self.fuzzy = QCheckBox("Similar spellings")
        self.fuzzy.setChecked(True)
        self.fuzzy.setToolTip("Also find words spelled slightly differently or that sound alike (Smith / Smyth).\n"
                              "Old handwriting is often read with small mistakes.")
        self.all = QCheckBox("All pieces")
        self.all.setToolTip("Search every piece in the save folder, not just the current one")
        self.meaning = QCheckBox("Also search by meaning")
        self.meaning.setChecked(True)
        self.meaning.setToolTip("Uses the names and dates found on the pages:<br><b>Apulia</b> also finds Bari; <b>March 1945</b> also finds 12.3.45; "
                                "<b>XIII Corps</b> also finds 13 Corps.<br>The sliders widen it: with Places at Region, <b>Bari</b> finds "
                                "everywhere in Apulia.")
        self.top.setSpacing(12)
        for w in (self.fuzzy, self.all):
            self.top.addWidget(w)
        self._add_dates()
        self.more = QPushButton()                          # searching by meaning, and how widely
        self.more.setCheckable(True)
        self.more.setToolTip("Search by meaning: Apulia also finds Bari, and March 1945 also finds 12.3.45. Choose how widely.")
        small(self.more, 9)
        self.top.addWidget(self.more)
        self.lay.insertWidget(1, self.when)
        self.meanings = QWidget()
        by = QHBoxLayout(self.meanings)
        by.setContentsMargins(0, 0, 0, 0)
        by.setSpacing(18)
        by.addWidget(self.meaning)
        self.place, self.date = Granularity("place", "town"), Granularity("date", "day")
        self.usual = {self.place: self.place.value(), self.date: self.date.value()}
        for w in (self.place, self.date):
            by.addWidget(w)
            w.changed.connect(lambda _v: (self._more_says(), self.timer.start()))
            self.meaning.toggled.connect(w.setEnabled)
        by.addStretch()
        self.meaning.toggled.connect(lambda _b: self._more_says())
        self.more.toggled.connect(lambda _b: self._more_says())
        self.lay.insertWidget(2, self.meanings)
        self._more_says()
        self.wider = QPushButton("Search all pieces")      # offered when this piece has nothing
        self.wider.setIcon(icons.icon("search"))
        self.wider.clicked.connect(lambda: self.all.setChecked(True))
        self.wider.hide()
        self.lay.insertWidget(self.lay.indexOf(self.info) + 1, self.wider, 0, Qt.AlignmentFlag.AlignLeft)
        self.list.setPlaceholderText(SEARCHES)
        self.q.textChanged.connect(lambda _t: self.timer.start())
        self.q.returnPressed.connect(self._show)
        self.fuzzy.toggled.connect(lambda _b: self._show())
        self.meaning.toggled.connect(lambda _b: self._show())
        self.all.toggled.connect(lambda _b: self.refresh())

    def _more_says(self):
        """What is under "More options" is shown or not; if it is not as usual, the button says so."""
        n = (not self.meaning.isChecked()) + sum(w.value() != v for w, v in self.usual.items())
        self.meanings.setVisible(self.more.isChecked())
        self.more.setIcon(icons.icon("up" if self.more.isChecked() else "down"))
        self.more.setText(f"More ({n} changed)" if n and not self.more.isChecked() else "More")

    def _add_dates(self):
        """The choice of dates, beside the search box, and a row under it for what the choice needs."""
        self.how = QComboBox()
        for key, words in dates.FILTERS:
            self.how.addItem(words, key)
        self.how.setMaxVisibleItems(len(dates.FILTERS))
        self.how.setAccessibleName("Dates on the page")
        self.how.setToolTip("Only pages with a date in this time. With no word typed, the dates themselves are listed, in order.<br>"
                            "<b>Before</b> and <b>After</b> leave out the date you type; <b>Between</b> includes both ends, and can be left open "
                            "at either.<br>A month or a year is all of it: before June 1944 is up to 31 May 1944.")
        self.year = QComboBox()
        self.year.setAccessibleName("Year")
        self.one, self.two = QLineEdit(), QLineEdit()
        for box, name in ((self.one, "Date"), (self.two, "Second date")):
            box.setAccessibleName(name)
            box.setPlaceholderText("e.g. 6 June 1944")
            box.setToolTip("A day, a month or a year: 6 June 1944, 6/6/44, June 1944 or 1944")
            box.setClearButtonEnabled(True)
            box.setFixedWidth(165)
            box.textChanged.connect(lambda _t: self.timer.start())
            box.returnPressed.connect(self._show)
        self.joined = QLabel("and")
        self.give = QComboBox()
        for days, words in ((3, "give or take 3 days"), (7, "give or take a week"), (14, "give or take 2 weeks"), (31, "give or take a month"),
                            (92, "give or take 3 months")):
            self.give.addItem(words, days)
        self.give.setCurrentIndex(1)
        self.give.setAccessibleName("How far either side")
        self.maybe = QCheckBox("Include uncertain")
        self.maybe.setToolTip("Also count dates that give only a month, when just part of that month is in the time you chose")
        self.top.addWidget(self.how)
        self.when = QWidget()
        row = QHBoxLayout(self.when)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        row.addStretch()                                   # under the choice it belongs to
        for w in (self.year, self.one, self.joined, self.two, self.give, self.maybe):
            row.addWidget(w)
        self.how.currentIndexChanged.connect(lambda _i: self._chosen())
        self.year.currentIndexChanged.connect(lambda _i: self._show())
        self.give.currentIndexChanged.connect(lambda _i: self._show())
        self.maybe.toggled.connect(lambda _b: self._show())
        self._boxes()

    def focus_box(self):
        self.q.setFocus()
        self.q.selectAll()

    def _boxes(self):
        """Only the boxes the chosen way needs."""
        how = self.how.currentData()
        self.when.setVisible(how != "all")
        self.year.setVisible(how == "year")
        self.one.setVisible(how not in ("all", "year"))
        self.joined.setVisible(how == "between")
        self.two.setVisible(how == "between")
        self.give.setVisible(how == "around")
        self.maybe.setVisible(how not in ("all", "year"))

    def _chosen(self):
        self._boxes()
        if self.one.isVisible() and not self.one.text().strip():
            self.one.setFocus()
        self._show()

    def refresh(self):
        super().refresh()
        self.dates_old = True
        self._show()

    def _show(self):
        """Search with what is chosen now. The dates on the pages are not looked for again unless the pages have changed."""
        self.timer.stop()
        self.start_rows()
        self.wider.hide()
        q = self.q.text().strip()
        if self.dates_old and (not q or self.how.currentData() != "all"):
            self._find_dates()
        span, wrong = self._wanted()
        if wrong:
            self.say(" and ".join(f"\u201c{t}\u201d" for t in wrong) + (" is not a date" if len(wrong) == 1 else " are not dates")
                     + " PageTurner knows. Type one like 6 June 1944, 6/6/44, June 1944 or 1944.")
            self.list.set_rows("")
        elif q:
            self._show_pages(q, span)
        else:
            self._show_dates(span)

    # ------------------------------------------------------------ dates
    def _find_dates(self):
        ctl, self.dates_old = self.ctl, False
        with ctl.hub.lock:
            pages = [(pfx, n, pg["ocr"]["lines"] + [l if l.get("edited") else {**l, "source": "deep"} for l in (pg.get("deep") or {}).get("lines", [])])
                     for (pfx, n), pg in ctl.hub.pages.items() if self.all.isChecked() or pfx == ctl.eng.prefix]
        self.found = dates.index(pages)
        self.lines_of = {(pfx, n): lines for pfx, n, lines in pages}
        years, was = sorted({d[0] for d, *_ in self.found}), self.year.currentData()
        self.year.blockSignals(True)
        self.year.clear()
        for y in years:
            self.year.addItem(str(y), y)
        self.year.setCurrentIndex(max(0, self.year.findData(was)))
        self.year.blockSignals(False)

    def _wanted(self):
        """(first day, last day) to show, and what was typed that is not a date."""
        how = self.how.currentData()
        if how == "year":
            y = self.year.currentData()
            return dates.window("on", dates.parse(str(y))) if y else dates.EVER, []
        used = [self.one, self.two][:0 if how == "all" else 2 if how == "between" else 1]
        got, wrong = [], []
        for box in (self.one, self.two):
            text = box.text().strip() if box in used else ""
            got.append(dates.parse(text) if text else None)
            bad = bool(text) and got[-1] is None
            if bad:
                wrong.append(text)
            if (box.objectName() == "wrong") != bad:
                box.setObjectName("wrong" if bad else "")
                box.style().unpolish(box)
                box.style().polish(box)
        return dates.window(how, *got, give=self.give.currentData()), wrong

    def _in_time(self, span):
        """(dates found that are wanted, dates that might be but are left out)."""
        sure = [f for f in self.found if dates.near(f[0], *span)]
        might = [f for f in self.found if dates.might(f[0], *span)]
        return (sorted(sure + might), []) if self.maybe.isChecked() else (sure, might)

    def _show_dates(self, span):
        found, left = self._in_time(span)
        out = []
        for d, prefix, n, line, a, b, assumed in found:
            key = (prefix, n)
            if key not in self.extra:
                self.keys.append(key)
                self.extra[key] = []
            lines = self.lines_of[key]
            self.extra[key].append({"box": span_box(lines[line], a, b), "strength": "SEARCH"})
            says = partial(self._said, lines, line, a, b)
            i = self.add_link(key, text=says, quote=says)
            out.append(partial(self._date_row, i, d, lines, line, a, b, assumed))
        if not self.found:
            said = ""                                           # the empty list says what can be done here
        else:
            of = "" if len(found) == len(self.found) else f" of {len(self.found)}"
            said = f"{len(found)}{of} date{'s' if len(self.found) != 1 else ''} on the pages, in order." + (
                f" {len(left)} more give only a month that is partly in this time: tick \u201cInclude uncertain\u201d to see them." if left else "")
        self.say(said, "A date without a year is listed only if its page gives just one year. Check dates against the photo.")
        self.list.show_rows(out, keep=self.again)

    @staticmethod
    def _said(lines, line, a, b):
        return "".join(sentence_context(lines, line, a, b))

    def _date_row(self, i, d, lines, line, a, b, assumed):
        prefix, n = self.links[i][0]
        before, match, after = sentence_context(lines, line, a, b)
        deep = f" <span style='color:{theme.MUTED}'>{DEEP}</span>" if lines[line].get("source") == "deep" else ""
        return self.page_row(i, f"<a href='open:{i}' style='text-decoration:none'><b>{dates.label(d)}</b> &nbsp;\u00b7 "
                             f"{piece_label(self.ctl, prefix)}Page {n}</a>{' (year assumed from the page)' if assumed else ''}{deep}<br>"
                             f"{html.escape(before)}<b>{html.escape(match)}</b>{html.escape(after)}")

    # ------------------------------------------------------------ words
    def _show_pages(self, q, span):
        with self.ctl.hub.lock:
            # the deep read's text is searched too (it reads handwriting the fast reader could not)
            pages = [(pfx, n, {"lines": pg["ocr"]["lines"] + [{**l, "source": "deep"} for l in (pg.get("deep") or {}).get("lines", [])
                                                             if not l.get("edited")]
                               + [l for l in (pg.get("deep") or {}).get("lines", []) if l.get("edited")]})
                     for (pfx, n), pg in self.ctl.hub.pages.items() if self.all.isChecked() or pfx == self.ctl.eng.prefix]
        found = {(pfx, n): o for pfx, n, o in pages}
        for pfx in ({self.ctl.eng.prefix} | set(self.ctl.notes.pieces() if self.all.isChecked() else ())) - {""}:
            for n, texts in self.ctl.added_texts(pfx).items():
                o = found.setdefault((pfx, n), {"lines": []})
                o["lines"] = o["lines"] + [{"text": t, "box": [0, 0, 0, 0], "source": where} for where, t in texts]
        pages = [(pfx, n, o) for (pfx, n), o in found.items()]
        timed, note, dated = span != dates.EVER, "", {}
        if timed:                                             # only pages with a date in the time chosen
            wanted, left = self._in_time(span)
            for d, pfx, n, *_ in wanted:
                dated.setdefault((pfx, n), []).append(dates.label(d))
            pages = [p for p in pages if p[:2] in dated]
            if more := len({f[1:3] for f in left} - set(dated)):
                note = f" {more} more page{'s give' if more != 1 else ' gives'} only a month that is partly in this time: tick " \
                    "\u201cInclude uncertain\u201d to include them."
        res = search_pages(q, pages, self.fuzzy.isChecked())
        meant, more_pages = self._by_meaning(q, res, {(p, n) for p, n, _o in pages})
        self.say((f"\u201c{q}\u201d taken as {meant}, which adds {more_pages} page{'s' if more_pages != 1 else ''}. " if more_pages else "")
                          + f"{len(res)} page{'s' if len(res) != 1 else ''} found in {len(pages)} page{'s' if len(pages) != 1 else ''}"
                          + (" with a date in this time" if timed else "")
                          + (f", {yours} of them in what you added (notes, tags and titles)." if (
                              yours := sum(any(s in ADDED for s in r["sources"]) for r in res)) else ".") + note)
        if not res:
            read = f"the {len(pages)} pages" if len(pages) != 1 else "the only page"
            self.say(f"\u201c{q}\u201d was not found in {read}{' with a date in this time' if timed else ''} "
                              f"{'read so far' if self.all.isChecked() else 'of this piece read so far'}.{note}" if pages else
                              f"No page has a date in this time.{note}" if timed else "None of the pages have been read yet, so there is nothing to search.")
            self.wider.setVisible(not self.all.isChecked() and any(pfx != self.ctl.eng.prefix for pfx, _n in list(self.ctl.hub.pages)))
        out = []
        for r in res:
            key = (r["prefix"], r["n"])
            self.keys.append(key)
            self.extra[key] = [b for b in r["boxes"] if any(b["box"])]        # notes have no place on the photo
            line = r["line"]
            i = self.add_link(key, text=lambda line=line: line, quote=None if r["source"] in ADDED or r["source"] == "tag" else lambda line=line: line)
            k = line.lower().find(q.lower())
            text = mark(line, k, k + len(q)) if k >= 0 else html.escape(line)
            tag = "" if r["tag"] == "exact" else f" <span style='color:{theme.MUTED}'>({'mentions' if r.get('meant') else 'similar'}: {html.escape(r['tag'])})</span>"
            if r.get("meant"):
                a, b = r["meant"]
                text = mark(line, a, b)
            if r["source"] in ADDED:                         # not on the page itself: say so, plainly
                tag = f" &nbsp;<span style='background:{theme.SEARCH_C}; color:white; font-weight:700'>&nbsp;{ADDED[r['source']][0]}&nbsp;</span>" + tag
            tag += "".join(f" <span style='color:{theme.MUTED}'>\u00b7 {ADDED[s][1]}</span>" for s in r["sources"] if s in ADDED and s != r["source"])
            if r["source"] == "deep":
                tag += f" <span style='color:{theme.MUTED}'>{DEEP}</span>"
            if r["source"] in ADDED and {"", "deep"} & set(r["sources"]):
                tag += f" <span style='color:{theme.MUTED}'>\u00b7 also on the page</span>"
            more = f" <span style='color:{theme.MUTED}'>\u00b7 {r['lines']} lines</span>" if r["lines"] > 1 else ""
            if days := list(dict.fromkeys(dated.get(key, ()))):
                tag += f" <span style='color:{theme.MUTED}'>\u00b7 {', '.join(days[:3])}{f' and {len(days) - 3} more' if len(days) > 3 else ''}</span>"
            out.append(partial(self.page_row, i, f"<a href='open:{i}' style='text-decoration:none'><b>{piece_label(self.ctl, r['prefix'])}"
                               f"Page {r['n']}</b></a>{tag}{more}<br>{text}"))
        self.list.show_rows(out, keep=self.again)

    def _by_meaning(self, q, res, allowed):
        """Add to the results the pages that mention the same place, date or name in other words. Exact finds stay first, then
        these, then similar spellings. Returns (what the search was taken to mean, pages added)."""
        if not self.meaning.isChecked():
            return "", 0
        ix = self.ctl.names
        meant, mentions = entities.related(q, ix.names, ix.gaz, self.place.value(), self.date.value(), ix.same)
        exact = {(r["prefix"], r["n"]) for r in res if r["tag"] == "exact"}
        by = {}
        for m in mentions:
            if (m[0], m[1]) in allowed - exact:
                by.setdefault((m[0], m[1]), []).append(m)
        new = []
        for (prefix, n), ms in sorted(by.items()):
            pg = self.ctl.hub.get(prefix, n) or {"ocr": {"lines": []}}
            boxes, first, sources = [], None, []
            for _p, _n, where, li, a, b, text in ms:
                if where == "tag":
                    sources.append("tag")
                    continue
                lines = (pg.get("deep") or {}).get("lines", []) if where == "deep" else pg["ocr"]["lines"]
                if li < len(lines) and lines[li]["text"][a:b] == text:
                    boxes.append({"box": span_box(lines[li], a, b), "strength": "SEARCH"})
                    first = first or (lines[li]["text"], a, b, text)
                    sources.append("deep" if where == "deep" and not lines[li].get("edited") else "")
            if first is None and sources:
                text = next(m[6] for m in ms if m[2] == "tag")
                first = (text, 0, len(text), text)
            if first:
                new.append({"prefix": prefix, "n": n, "score": 95, "tag": first[3], "line": first[0], "meant": first[1:3], "boxes": boxes,
                            "lines": len(boxes), "source": "tag" if not boxes else "" if "" in sources else "deep", "sources": list(dict.fromkeys(sources))})
        added = {(r["prefix"], r["n"]) for r in new}
        res[:] = [r for r in res if r["tag"] == "exact"] + new + [r for r in res if r["tag"] != "exact" and (r["prefix"], r["n"]) not in added]
        return meant, len(new)


class MatchesTab(_Tab):
    """Every word-list match, in the sentence it was found in."""

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.term = TermPicker()
        self.term.changed.connect(self.refresh)
        self.maybe = QCheckBox("Include maybes")
        self.maybe.setChecked(True)
        self.maybe.setToolTip("Also list weaker or uncertain matches (amber)")
        self.all = QCheckBox("All pieces")
        self.all.setToolTip("List matches from every piece in the save folder")
        self.top.addWidget(self.term)
        self.top.addWidget(self.maybe)
        self.top.addWidget(self.all)
        self.top.setSpacing(12)
        self.say_beside()
        self.maybe.toggled.connect(lambda _b: self.refresh())
        self.all.toggled.connect(lambda _b: self.refresh())

    def refresh(self):
        super().refresh()
        ctl = self.ctl
        self.start_rows()
        if not ctl.hub.terms:
            self.say("There are no words to look for yet. Type some in Settings, Word list and file list.")
            self.list.set_rows("")
            return
        with ctl.hub.lock:
            pages = sorted(((pfx, n), pg) for (pfx, n), pg in ctl.hub.pages.items()
                           if self.all.isChecked() or pfx == ctl.eng.prefix)
        self.term.set_terms(Counter(h["term"] for _, pg in pages for h in all_hits(pg)))
        out, total, npages = [], 0, 0
        for key, pg in pages:
            hits = [(i, h) for i, h in enumerate(all_hits(pg))
                    if (self.maybe.isChecked() or h["strength"] == "HIT") and self.term.wants(h["term"])]
            if not hits:
                continue
            npages += 1
            self.keys.append(key)
            for hi, h in hits:
                total += 1
                out.append(partial(self._match_row, self.add_link(key, hi, *[partial(self._sentence, pg, h)] * 2), pg, h))
        self.say((f"{total} match{'es' if total != 1 else ''} on {npages} page{'s' if npages != 1 else ''}." if total else "No matches yet.")
                 + ("" if ctl.hub.is_loaded("") else " Still loading the text saved earlier\u2026"))
        self.list.show_rows(out, keep=self.again)

    @staticmethod
    def _sentence(pg, h):
        return "".join(sentence_context(pg["deep"]["lines"] if h.get("deep") else pg["ocr"]["lines"], h["line"], h["a"], h["b"]))

    def _match_row(self, i, pg, h):
        key = self.links[i][0]
        lines = pg["deep"]["lines"] if h.get("deep") else pg["ocr"]["lines"]
        before, match, after = sentence_context(lines, h["line"], h["a"], h["b"])
        bg, fg = theme.HIT_HL if h["strength"] == "HIT" else theme.MAYBE_HL
        word = "\u2605 Found" if h["strength"] == "HIT" else "? Maybe"
        notes = f" <span style='color:{theme.MUTED}'>({html.escape(h['notes'])})</span>" if h.get("notes") else ""
        if h.get("deep") and not lines[h["line"]].get("edited"):
            notes += f" <span style='color:{theme.MUTED}'>{DEEP}</span>"
        return self.page_row(i, f"<a href='open:{i}' style='text-decoration:none'><b>{piece_label(self.ctl, key[0])}Page {key[1]}</b></a>"
                       f" &nbsp;<span style='background:{bg}; color:{fg}; font-weight:700'>&nbsp;{word}: {html.escape(h['term'])}&nbsp;</span>{notes}"
                       f"<br><span style='font-size:13pt'>{html.escape(before)}<span style='background:{bg}; color:{fg}; "
                       f"font-weight:700'>&nbsp;{html.escape(match)}&nbsp;</span>{html.escape(after)}</span>")


class FullTextTab(_Tab):
    """All the text of the piece, page by page."""

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.say_beside()
        save = QPushButton("Save as text file\u2026")
        save.setIcon(icons.icon("export"))
        save.setToolTip("Save all the text of this piece in one plain text file (page by page)")
        save.clicked.connect(self._save)
        self.top.addWidget(save)

    def refresh(self):
        super().refresh()
        ctl = self.ctl
        self.start_rows()
        if not ctl.eng.prefix:
            self.say("Choose a piece first.")
            self.list.set_rows("")
            return
        pages = sorted(ctl.hub.for_prefix(ctl.eng.prefix).items())
        unread = len(set(ctl.pages) - {n for n, _ in pages})
        out = []
        for n, pg in pages:
            key = (ctl.eng.prefix, n)
            self.keys.append(key)
            out.append(partial(self._page_row, self.add_link(key), n, pg))
        self.say(f"{len(pages)} page{'s' if len(pages) != 1 else ''} read" + (f", {unread} not read yet" if unread else "") + "."
                          + ("" if ctl.hub.is_loaded(ctl.eng.prefix) else " Still loading the text saved earlier\u2026"))
        self.list.show_rows(out, keep=self.again)

    def _page_row(self, i, n, pg):
        return self.page_row(i, f"<a href='open:{i}' style='text-decoration:none'><b>Page {n}</b></a><br>{self._text(pg)}")

    def _text(self, pg):
        out, last = [], []
        for kind, idx in in_place(pg["ocr"], pg.get("deep")):
            last, idx = idx, only_fast(pg, last, idx) if kind == "under" else idx
            if not idx:
                continue
            deep, at = kind == "deep", {i: k for k, i in enumerate(idx)}
            hits = (pg.get("deep_match") or {}).get("hits", []) if deep else pg["match"]["hits"]
            text = self._marked([pg["deep" if deep else "ocr"]["lines"][i] for i in idx], [{**h, "line": at[h["line"]]} for h in hits if h["line"] in at])
            out.append(f"\u25c6 {text}" if deep else text if kind == "ocr" else f"<span style='color:{theme.MUTED}'>[{text}]</span>")
        return "<br>".join(out) or f"<span style='color:{theme.MUTED}'>No text found.</span>"

    def _marked(self, lines, hits):
        text, starts = page_text(lines)
        spans = sorted(((starts[h["line"]] + h["a"], starts[h["line"]] + h["b"], h["strength"]) for h in hits
                        if h["line"] < len(starts)), reverse=True)
        out = html.escape(text)
        # highlight from the end so earlier offsets stay valid (escape each piece separately)
        if spans:
            parts, pos = [], len(text)
            for a, b, st in spans:
                if b > pos:
                    continue
                bg, fg = theme.HIT_HL if st == "HIT" else theme.MAYBE_HL
                parts.append(html.escape(text[b:pos]))
                parts.append(f"<span style='background:{bg}; color:{fg}; font-weight:700'>{html.escape(text[a:b])}</span>")
                pos = a
            parts.append(html.escape(text[:pos]))
            out = "".join(reversed(parts))
        return out.replace("\n", "<br>")

    def _save(self):
        ctl = self.ctl
        if not ctl.eng.prefix:
            return
        default = str(Path(ctl.cfg["base_dir"]) / ctl.eng.prefix / f"{ctl.eng.prefix}_text.txt")
        p, _ = QFileDialog.getSaveFileName(self, "Save the text", default, "Text (*.txt)")
        if not p:
            return
        with open(p, "w", encoding="utf-8") as f:
            for n, pg in sorted(ctl.hub.for_prefix(ctl.eng.prefix).items()):
                f.write(f"===== {ctl.eng.prefix} page {n} =====\n{plain_text(pg)}\n\n")
        self.main.toast.show_message(f"Saved {Path(p).name}")


class AnalysisWorkspace(Workspace):
    title, label = "Analysis", "Explore the text"
    tooltip = "Explore the text, see every word-list match in context, read the full text (Ctrl+F)"

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.search = SearchTab(ctl, main)
        self.matches = MatchesTab(ctl, main)
        self.full = FullTextTab(ctl, main)
        self.tabs.addTab(self.search, icons.icon("search", checked_color=theme.TEXT), "Search")
        self.tabs.addTab(self.matches, icons.icon("star", checked_color=theme.TEXT), "Matches")
        self.tabs.addTab(self.full, icons.icon("text", checked_color=theme.TEXT), "Full text")
        from pageturner.ui.workspaces.findings_tab import FindingsTab              # here, as they build on _Tab above
        from pageturner.ui.workspaces.timeline_tab import TimelineTab
        from pageturner.ui.workspaces.names_tabs import NamesTab, NetworkTab
        from pageturner.ui.workspaces.translation_tab import TranslationTab
        self.names = NamesTab(ctl, main)
        self.network = NetworkTab(ctl, main)
        self.translation = TranslationTab(ctl, main)
        self.findings = FindingsTab(ctl, main)
        self.tabs.addTab(self.names, icons.icon("lines", checked_color=theme.TEXT), "Entities")
        self.tabs.addTab(self.network, icons.icon("network", checked_color=theme.TEXT), "Network")
        self.tabs.addTab(self.translation, icons.icon("translate", checked_color=theme.TEXT), "Translation")
        self.tabs.addTab(self.findings, icons.icon("findings", checked_color=theme.TEXT), "Findings")
        self.timeline = TimelineTab(ctl, main)
        self.tabs.addTab(self.timeline, icons.icon("map", checked_color=theme.TEXT), "Timeline and map")
        for tab, tip in ((self.search, "Find words in the text of the pages, and every date written on them, in order"),
                         (self.matches, "Every word-list match, in the sentence it was found in"),
                         (self.full, "All the text of this piece, page by page"),
                         (self.names, "People, places, organisations and dates found on the pages, with their different spellings together, and your tags"),
                         (self.network, "Which names join which documents, as a picture"),
                         (self.translation, "A page's text beside its English translation"),
                         (self.findings, "What you have found out about a person, a place, a period or anything else, with its sources"),
                         (self.timeline, "Your findings on a map and on a timeline")):
            self.tabs.setTabToolTip(self.tabs.indexOf(tab), tip)
        root.addWidget(self.tabs)
        self._dirty = QTimer(self, singleShot=True, interval=800, timeout=self._refresh_lists)
        ctl.pages_reset.connect(self._refresh_lists)
        ctl.page_updated.connect(lambda _n: self._dirty.start())
        ctl.pages_changed.connect(self._dirty.start)
        ctl.text_changed.connect(lambda _p, _n: self._dirty.start())
        ctl.notes_changed.connect(lambda _n: self._dirty.start())
        ctl.page_removed.connect(lambda _n: self._dirty.start())

    def _refresh_lists(self):
        for t in (self.search, self.matches, self.full, self.translation):
            t.mark_dirty()

    def activated(self):
        if self.tabs.currentWidget() is self.search:
            self.search.focus_box()

    def delete_key(self):
        if self.tabs.currentWidget() is self.findings:
            self.findings.delete_key()

    def find(self):
        self.tabs.setCurrentWidget(self.search)
        self.search.focus_box()

