"""Analysis: tools that work on the text of the pages that have been read.

Tabs: Search · Matches (every word-list match in its sentence) · Full text · Dates · Names and Network
(names_tabs.py) · Translation (translation_tab.py). Every list shows a thumbnail beside each page; click it (or the page name) to open the
page big with its text, and move to the pages before and after.

To add a tool: write a QWidget with an optional refresh() and add it in AnalysisWorkspace.__init__."""
import html
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QPixmap, QTextDocument
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

import dates
import entities
from results import all_hits
from search import page_text, search_pages, sentence_context, span_box
from ui import icons, theme
from ui.widgets.filmstrip import ThumbCache
from ui.widgets.granularity import Granularity
from ui.workspaces.base import Workspace

THUMB_W = 78
MAX_ROWS = 600              # rows drawn at once (more is slow to lay out); the rest are counted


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
        self.placeholder = QPixmap(THUMB_W, int(THUMB_W * 1.35))
        self.placeholder.fill(QColor(theme.BORDER))
        thumbs.ready.connect(self._ready)
        self._relayout = QTimer(self, singleShot=True, interval=250, timeout=self._do_relayout)

    def thumb(self, ref, link):
        url = f"thumb:{ref['prefix']}/{ref['n']}"
        self.refs[url] = ref
        return f"<a href='{link}'><img src='{url}' width={THUMB_W}></a>"

    def set_rows(self, body):
        self.waiting = {}
        sb = self.verticalScrollBar().value()
        self.setHtml(body)
        self.verticalScrollBar().setValue(sb)

    def loadResource(self, kind, url):
        if kind == QTextDocument.ResourceType.ImageResource and url.scheme() == "thumb":
            ref = self.refs.get(url.toString())
            if ref:
                pm = self.thumbs.get(ref)
                if pm is not None and not pm.isNull():
                    return pm
                self.waiting[ThumbCache.key(ref)] = url.toString()
            return self.placeholder
        return super().loadResource(kind, url)

    def _ready(self, key):
        url = self.waiting.pop(key, None)
        if url:
            pm = self.thumbs.cache.get(key)
            if pm is not None and not pm.isNull():
                self.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(url), pm)
                self._relayout.start()

    def _do_relayout(self):
        sb = self.verticalScrollBar().value()
        d = self.document()
        d.markContentsDirty(0, d.characterCount())
        self.verticalScrollBar().setValue(sb)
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
        self.dirty = True

    def mark_dirty(self):
        self.dirty = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        if self.dirty:
            self.refresh()

    def refresh(self):
        self.dirty = False

    def _open(self, link):
        if link.startswith("open:"):
            i = int(link[5:])
            key, focus = self.links[i]
            self.main.open_page(self.keys, self.keys.index(key), focus=focus, extra=self.extra)


class SearchTab(_Tab):
    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Type a name, number or word\u2026")
        self.q.setStyleSheet("font-size: 14pt; padding: 8px;")
        self.q.setClearButtonEnabled(True)
        self.top.addWidget(self.q, 1)
        self.fuzzy = QCheckBox("Similar spellings")
        self.fuzzy.setChecked(True)
        self.fuzzy.setToolTip("Also find words spelled slightly differently or that sound alike (Smith / Smyth).\n"
                              "Old handwriting is often read with small mistakes.")
        self.all = QCheckBox("All pieces")
        self.all.setToolTip("Search every piece in the save folder, not just the current one")
        self.top.addWidget(self.fuzzy)
        self.top.addWidget(self.all)
        near = QHBoxLayout()
        self.meaning = QCheckBox("Also search by meaning")
        self.meaning.setChecked(True)
        self.meaning.setToolTip("Uses the names and dates found on the pages:<br><b>Apulia</b> also finds Bari; <b>March 1945</b> also finds 12.3.45; "
                                "<b>XIII Corps</b> also finds 13 Corps.<br>The sliders widen it: with Places at Region, <b>Bari</b> finds "
                                "everywhere in Apulia.")
        near.addWidget(self.meaning)
        self.place, self.date = Granularity("place", "town"), Granularity("date", "day")
        for w in (self.place, self.date):
            near.addWidget(w)
            w.changed.connect(lambda _v: self.timer.start())
            self.meaning.toggled.connect(w.setEnabled)
        near.addStretch()
        self.lay.insertLayout(1, near)
        self.info.setText("Only pages whose text has been read can be searched. Click a page to see it with its text.")
        self.timer = QTimer(self, singleShot=True, interval=250, timeout=self.refresh)
        self.q.textChanged.connect(lambda _t: self.timer.start())
        self.q.returnPressed.connect(self.refresh)
        self.fuzzy.toggled.connect(lambda _b: self.refresh())
        self.meaning.toggled.connect(lambda _b: self.refresh())
        self.all.toggled.connect(lambda _b: self.refresh())

    def focus_box(self):
        self.q.setFocus()
        self.q.selectAll()

    def refresh(self):
        super().refresh()
        q = self.q.text().strip()
        self.keys, self.links, self.extra = [], [], {}
        if not q:
            self.info.setText("Only pages whose text has been read can be searched. Click a page to see it with its text.")
            self.list.set_rows("")
            return
        with self.ctl.hub.lock:
            # the deep read's text is searched too (it reads handwriting the fast reader could not)
            pages = [(pfx, n, {"lines": pg["ocr"]["lines"] + (pg.get("deep") or {}).get("lines", [])})
                     for (pfx, n), pg in self.ctl.hub.pages.items() if self.all.isChecked() or pfx == self.ctl.eng.prefix]
        found = {(pfx, n): o for pfx, n, o in pages}
        for pfx in ({p for p, _n in found} | {self.ctl.eng.prefix}) - {""}:
            for n, texts in self.ctl.note_texts(pfx).items():       # your notes, tags and pin notes
                o = found.setdefault((pfx, n), {"lines": []})
                o["lines"] = o["lines"] + [{"text": t, "box": [0, 0, 0, 0]} for t in texts]
        pages = [(pfx, n, o) for (pfx, n), o in found.items()]
        res = search_pages(q, pages, self.fuzzy.isChecked())
        meant, more_pages = self._by_meaning(q, res, {(p, n) for p, n, _o in pages})
        self.info.setText((f"\u201c{q}\u201d taken as {meant}, which adds {more_pages} page{'s' if more_pages != 1 else ''}. " if more_pages else "")
                          + f"{len(res)} page{'s' if len(res) != 1 else ''} found in {len(pages)} read page{'s' if len(pages) != 1 else ''}."
                          + (f" Showing the first {MAX_ROWS}." if len(res) > MAX_ROWS else ""))
        out = []
        for r in res[:MAX_ROWS]:
            key = (r["prefix"], r["n"])
            self.keys.append(key)
            self.extra[key] = [b for b in r["boxes"] if any(b["box"])]        # notes have no place on the photo
            i = len(self.links)
            self.links.append((key, -1))
            ref = self.ctl.page_ref(*key)
            line = r["line"]
            k = line.lower().find(q.lower())
            text = mark(line, k, k + len(q)) if k >= 0 else html.escape(line)
            tag = "" if r["tag"] == "exact" else f" <span style='color:{theme.MUTED}'>({'mentions' if r.get('meant') else 'similar'}: {html.escape(r['tag'])})</span>"
            if r.get("meant"):
                a, b = r["meant"]
                text = mark(line, a, b)
            more = f" <span style='color:{theme.MUTED}'>\u00b7 {r['lines']} lines</span>" if r["lines"] > 1 else ""
            out.append(row(self.list.thumb(ref, f"open:{i}"),
                           f"<a href='open:{i}' style='text-decoration:none'><b>{piece_label(self.ctl, r['prefix'])}Page {r['n']}</b></a>"
                           f"{tag}{more}<br>{text}"))
        self.list.set_rows("".join(out))


    def _by_meaning(self, q, res, allowed):
        """Add to the results the pages that mention the same place, date or name in other words. Exact finds stay first, then
        these, then similar spellings. Returns (what the search was taken to mean, pages added)."""
        if not self.meaning.isChecked():
            return "", 0
        ix = self.ctl.names
        meant, mentions = entities.related(q, ix.names, ix.gaz, self.place.value(), self.date.value())
        exact = {(r["prefix"], r["n"]) for r in res if r["tag"] == "exact"}
        by = {}
        for m in mentions:
            if (m[0], m[1]) in allowed - exact:
                by.setdefault((m[0], m[1]), []).append(m)
        new = []
        for (prefix, n), ms in sorted(by.items()):
            pg = self.ctl.hub.get(prefix, n)
            boxes, first = [], None
            for _p, _n, where, li, a, b, text in ms:
                lines = (pg.get("deep") or {}).get("lines", []) if where == "deep" else pg["ocr"]["lines"]
                if li < len(lines) and lines[li]["text"][a:b] == text:
                    boxes.append({"box": span_box(lines[li], a, b), "strength": "SEARCH"})
                    first = first or (lines[li]["text"], a, b, text)
            if first:
                new.append({"prefix": prefix, "n": n, "score": 95, "tag": first[3], "line": first[0], "meant": first[1:3], "boxes": boxes,
                            "lines": len(boxes)})
        added = {(r["prefix"], r["n"]) for r in new}
        res[:] = [r for r in res if r["tag"] == "exact"] + new + [r for r in res if r["tag"] != "exact" and (r["prefix"], r["n"]) not in added]
        return meant, len(new)


class MatchesTab(_Tab):
    """Every word-list match, in the sentence it was found in."""

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.term = QComboBox()
        self.term.setMinimumWidth(200)
        self.term.setToolTip("Show the matches for one term only")
        self.term.currentIndexChanged.connect(lambda _i: self.refresh() if not self._filling else None)
        self._filling = False
        self.maybe = QCheckBox("Include maybes")
        self.maybe.setChecked(True)
        self.maybe.setToolTip("Also list weaker or uncertain matches (amber)")
        self.all = QCheckBox("All pieces")
        self.all.setToolTip("List matches from every piece in the save folder")
        self.top.addWidget(QLabel("Term:"))
        self.top.addWidget(self.term)
        self.top.addWidget(self.maybe)
        self.top.addWidget(self.all)
        self.top.addStretch()
        self.maybe.toggled.connect(lambda _b: self.refresh())
        self.all.toggled.connect(lambda _b: self.refresh())

    def refresh(self):
        super().refresh()
        ctl = self.ctl
        self.keys, self.links, self.extra = [], [], {}
        if not ctl.hub.terms:
            self.info.setText("No word list is loaded. Load one from the \u2699 menu to find matches.")
            self.list.set_rows("")
            return
        with ctl.hub.lock:
            pages = sorted(((pfx, n), pg) for (pfx, n), pg in ctl.hub.pages.items()
                           if self.all.isChecked() or pfx == ctl.eng.prefix)
        terms = sorted({h["term"] for _, pg in pages for h in all_hits(pg)}, key=str.lower)
        cur = self.term.currentData()
        self._filling = True
        self.term.clear()
        self.term.addItem("All terms", None)
        for t in terms:
            self.term.addItem(t, t)
        i = self.term.findData(cur)
        self.term.setCurrentIndex(i if i >= 0 else 0)
        self._filling = False
        want = self.term.currentData()
        out, total, npages = [], 0, 0
        for key, pg in pages:
            hits = [(i, h) for i, h in enumerate(all_hits(pg))
                    if (self.maybe.isChecked() or h["strength"] == "HIT") and (want is None or h["term"] == want)]
            if not hits:
                continue
            npages += 1
            self.keys.append(key)
            ref = ctl.page_ref(*key)
            for hi, h in hits:
                lines = pg["deep"]["lines"] if h.get("deep") else pg["ocr"]["lines"]
                total += 1
                if len(out) >= MAX_ROWS:
                    continue
                i = len(self.links)
                self.links.append((key, hi))
                before, match, after = sentence_context(lines, h["line"], h["a"], h["b"])
                bg, fg = theme.HIT_HL if h["strength"] == "HIT" else theme.MAYBE_HL
                word = "\u2605 Found" if h["strength"] == "HIT" else "? Maybe"
                note = "; ".join(x for x in (h.get("notes"), "\u25c6 deep read: check the photo" if h.get("deep") else "") if x)
                notes = f" <span style='color:{theme.MUTED}'>({html.escape(note)})</span>" if note else ""
                out.append(row(self.list.thumb(ref, f"open:{i}"),
                               f"<a href='open:{i}' style='text-decoration:none'><b>{piece_label(ctl, key[0])}Page {key[1]}</b></a>"
                               f" &nbsp;<span style='background:{bg}; color:{fg}; font-weight:700'>&nbsp;{word}: {html.escape(h['term'])}&nbsp;</span>{notes}"
                               f"<br><span style='font-size:12pt'>{html.escape(before)}<span style='background:{bg}; color:{fg}; "
                               f"font-weight:700'>&nbsp;{html.escape(match)}&nbsp;</span>{html.escape(after)}</span>"))
        self.info.setText((f"{total} match{'es' if total != 1 else ''} on {npages} page{'s' if npages != 1 else ''}."
                           if total else "No matches yet.") + (f" Showing the first {MAX_ROWS}." if total > MAX_ROWS else "")
                          + " Click a page to see it with its text; the match is outlined.")
        self.list.set_rows("".join(out))


class DatesTab(_Tab):
    """Every date written on the pages, in date order, with the page it is on."""

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.year = QComboBox()
        self.year.setToolTip("Show one year only")
        self.year.currentIndexChanged.connect(lambda _i: self.refresh() if not self._filling else None)
        self._filling = False
        self.all = QCheckBox("All pieces")
        self.all.setToolTip("List dates from every piece in the save folder")
        self.all.toggled.connect(lambda _b: self.refresh())
        self.top.addWidget(QLabel("Year:"))
        self.top.addWidget(self.year)
        self.top.addWidget(self.all)
        self.top.addStretch()

    def refresh(self):
        super().refresh()
        ctl = self.ctl
        self.keys, self.links, self.extra = [], [], {}
        with ctl.hub.lock:
            pages = [(pfx, n, pg["ocr"]["lines"] + (pg.get("deep") or {}).get("lines", []))
                     for (pfx, n), pg in ctl.hub.pages.items() if self.all.isChecked() or pfx == ctl.eng.prefix]
        found = dates.index(pages)
        lines_of = {(pfx, n): lines for pfx, n, lines in pages}
        cur = self.year.currentData()
        self._filling = True
        self.year.clear()
        self.year.addItem("All years", None)
        for y in sorted({d[0] for d, *_ in found}):
            self.year.addItem(str(y), y)
        self.year.setCurrentIndex(max(0, self.year.findData(cur)))
        self._filling = False
        want = self.year.currentData()
        found = [f for f in found if want is None or f[0][0] == want]
        out = []
        for d, prefix, n, line, a, b, assumed in found[:MAX_ROWS]:
            key = (prefix, n)
            if key not in self.extra:
                self.keys.append(key)
                self.extra[key] = []
            lines = lines_of[key]
            self.extra[key].append({"box": span_box(lines[line], a, b), "strength": "SEARCH"})
            i = len(self.links)
            self.links.append((key, -1))
            before, match, after = sentence_context(lines, line, a, b)
            out.append(row(self.list.thumb(ctl.page_ref(*key), f"open:{i}"),
                           f"<a href='open:{i}' style='text-decoration:none'><b>{dates.label(d)}</b> &nbsp;\u00b7 "
                           f"{piece_label(ctl, prefix)}Page {n}</a>{' (year assumed from the page)' if assumed else ''}<br>{html.escape(before)}<b>{html.escape(match)}</b>"
                           f"{html.escape(after)}"))
        self.info.setText((f"{len(found)} date{'s' if len(found) != 1 else ''} found. A date without a year is listed only if the page gives one year; "
                           "check them against the photo." if found else
                           "No dates found yet. Only pages whose text has been read are included.")
                          + (f" Showing the first {MAX_ROWS}." if len(found) > MAX_ROWS else ""))
        self.list.set_rows("".join(out))


class FullTextTab(_Tab):
    """All the text of the piece, page by page."""

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.top.addStretch()
        save = QPushButton("Save as text file\u2026")
        save.setIcon(icons.icon("export"))
        save.setToolTip("Save all the text of this piece in one plain text file (page by page)")
        save.clicked.connect(self._save)
        self.top.addWidget(save)

    def refresh(self):
        super().refresh()
        ctl = self.ctl
        self.keys, self.links, self.extra = [], [], {}
        if not ctl.eng.prefix:
            self.info.setText("Choose a piece first.")
            self.list.set_rows("")
            return
        pages = sorted(ctl.hub.for_prefix(ctl.eng.prefix).items())
        unread = len(set(ctl.pages) - {n for n, _ in pages})
        out = []
        for n, pg in pages[:MAX_ROWS]:
            key = (ctl.eng.prefix, n)
            self.keys.append(key)
            i = len(self.links)
            self.links.append((key, -1))
            out.append(row(self.list.thumb(ctl.page_ref(*key), f"open:{i}"),
                           f"<a href='open:{i}' style='text-decoration:none'><b>Page {n}</b></a><br>{self._text(pg)}"))
        self.info.setText(f"{len(pages)} page{'s' if len(pages) != 1 else ''} read" + (f", {unread} not read yet" if unread else "")
                          + "." + (f" Showing the first {MAX_ROWS}." if len(pages) > MAX_ROWS else "")
                          + " Word-list matches are highlighted. Click a page to see it with its text.")
        self.list.set_rows("".join(out))

    def _text(self, pg):
        lines = pg["ocr"]["lines"]
        out = self._marked(lines, pg["match"]["hits"]) if lines else f"<span style='color:{theme.MUTED}'>No text found.</span>"
        deep = pg.get("deep") or {}
        if deep.get("lines"):
            out += (f"<br><span style='color:{theme.MUTED}'>\u25c6 Deep read of the hard parts (check the photo):</span><br>"
                    + self._marked(deep["lines"], (pg.get("deep_match") or {}).get("hits", [])))
        return out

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
                f.write(f"===== {ctl.eng.prefix} page {n} =====\n{page_text(pg['ocr']['lines'])[0]}\n\n")
                if (pg.get("deep") or {}).get("lines"):
                    f.write(f"--- deep read of the hard parts (check against the photo) ---\n"
                            f"{page_text(pg['deep']['lines'])[0]}\n\n")
        self.main.toast.show_message(f"Saved {Path(p).name}")


class AnalysisWorkspace(Workspace):
    title = "Analysis"
    tooltip = "Search the text, see every word-list match in context, read the full text (Ctrl+F)"

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.search = SearchTab(ctl, main)
        self.matches = MatchesTab(ctl, main)
        self.full = FullTextTab(ctl, main)
        self.dates = DatesTab(ctl, main)
        self.tabs.addTab(self.search, icons.icon("search", checked_color=theme.TEXT), "Search")
        self.tabs.addTab(self.matches, icons.icon("star", checked_color=theme.TEXT), "Matches")
        self.tabs.addTab(self.full, icons.icon("text", checked_color=theme.TEXT), "Full text")
        self.tabs.addTab(self.dates, icons.icon("calendar", checked_color=theme.TEXT), "Dates")
        from ui.workspaces.names_tabs import NamesTab, NetworkTab       # here, as they build on _Tab above
        from ui.workspaces.translation_tab import TranslationTab
        self.names = NamesTab(ctl, main)
        self.network = NetworkTab(ctl, main)
        self.translation = TranslationTab(ctl, main)
        self.tabs.addTab(self.names, icons.icon("lines", checked_color=theme.TEXT), "Names")
        self.tabs.addTab(self.network, icons.icon("network", checked_color=theme.TEXT), "Network")
        self.tabs.addTab(self.translation, icons.icon("sync", checked_color=theme.TEXT), "Translation")
        self.tabs.setTabToolTip(3, "Every date written on the pages, in date order")
        self.tabs.setTabToolTip(4, "People, places, organisations and dates found on the pages, with their different spellings together")
        self.tabs.setTabToolTip(5, "Which names join which documents, as a picture")
        self.tabs.setTabToolTip(6, "A page's text beside its English translation")
        self.tabs.setTabToolTip(0, "Find words in the text of the pages")
        self.tabs.setTabToolTip(1, "Every word-list match, in the sentence it was found in")
        self.tabs.setTabToolTip(2, "All the text of this piece, page by page")
        root.addWidget(self.tabs)
        self._dirty = QTimer(self, singleShot=True, interval=800, timeout=self._refresh_lists)
        ctl.pages_reset.connect(self._refresh_lists)
        ctl.page_updated.connect(lambda _n: self._dirty.start())
        ctl.text_changed.connect(lambda _p, _n: self._dirty.start())
        ctl.notes_changed.connect(lambda _n: self._dirty.start())
        ctl.page_removed.connect(lambda _n: self._dirty.start())

    def _refresh_lists(self):
        for t in (self.matches, self.full, self.dates, self.translation):
            t.mark_dirty()
        if self.search.q.text().strip():
            self.search.mark_dirty()

    def activated(self):
        if self.tabs.currentWidget() is self.search:
            self.search.focus_box()

    def find(self):
        self.tabs.setCurrentWidget(self.search)
        self.search.focus_box()

