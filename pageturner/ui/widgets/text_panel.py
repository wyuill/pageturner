"""A page's OCR text with word-list matches highlighted, and a row of match pills (above it, or under the photo).

Each pill is one word-list term with how often it was found, e.g. "★ Smith (3)". Clicking a pill jumps to the next
place that term was found (and the photo, if it is listening to hit_focused, outlines it). Clicking a highlighted
word does the same. The pills wrap and scroll in their own area, so a long list never squeezes the text out.

"Correct" turns the text into a box to type in (text_editor.py); a right-click corrects or removes one line."""
import html
import re

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import (QApplication, QFrame, QLabel, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTextBrowser, QToolTip,
                               QVBoxLayout, QWidget)
from rapidfuzz import fuzz

from pageturner.deep_read import in_place
from pageturner.results import all_hits, as_read, corrected, only_fast
from pageturner.search import in_order, page_text, place_of, same_lines, span_box
from pageturner.ui import icons, theme
from pageturner.ui.widgets.common import Corner, badge, eta_text, more_button
from pageturner.ui.widgets.flow import FlowLayout
from pageturner.ui.widgets.image_view import rot_box
from pageturner.ui.widgets.text_editor import TextEditor

WORD = re.compile(r"\S+")
PILL_ROWS = 2              # pills shown before the pill area scrolls


def focus_colours():
    """(background, text) of the 'you are here' highlight: GOV.UK focus yellow."""
    return "#ffdd00", "#0b0c0c"


def pill_style(level, active=False):
    col = theme.level_color("hit" if level == "HIT" else "maybe")
    fg = theme.on("hit" if level == "HIT" else "maybe")
    ring = focus_colours()[0]
    rad = 2 if theme.RADIUS == 0 else 12
    border = f"3px solid {ring}" if active else f"3px solid {col}"
    return (f"QPushButton {{ background: {col}; color: {fg}; border: {border}; border-radius: {rad}px; padding: 1px 8px;"
            f" font-weight: 700; min-height: 20px; }} QPushButton:hover {{ border-color: {ring}; }}")


def read_level(r, cfg):
    return "ok" if r >= float(cfg.get("min_readable", 0.5)) else "check"


def plain_text(pg):
    """All the text of a page, as it is shown: for the clipboard and for saving."""
    out, last = [], []
    for kind, idx in in_place(pg["ocr"], pg.get("deep")):
        last, idx = idx, only_fast(pg, last, idx) if kind == "under" else idx
        if not idx:
            continue
        text = page_text([pg["deep" if kind == "deep" else "ocr"]["lines"][i] for i in idx])[0]
        out.append({"ocr": text, "deep": f"\u25c6 {text}", "under": f"[{text}]"}[kind])
    return "\n".join(out)


def small_button(icon, text, tip, cb):
    b = QPushButton(text)
    b.setObjectName("chip")
    b.setIcon(icons.icon(icon, size=16))
    b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda _c=False: cb())
    return b


def places(shown, text):
    """For each character of a line as it is shown, where that is in the line's text. More is shown than the text: the room around
    a match, and the pen of a corrected line."""
    out, k = [], 0
    for c in shown:
        while k < len(text) and text[k].isspace() and not c.isspace():       # spaces that are not shown twice
            k += 1
        out.append(k)
        if k < len(text) and (c == text[k] or c == " " and text[k].isspace()):
            k += 1
    return out + [k]


class PillArea(QScrollArea):
    resized = Signal()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.resized.emit()


class TextPanel(QWidget):
    hit_focused = Signal(int)            # index into the page's match hits, -1 = none
    line_shown = Signal(object)          # the box of the line being corrected, or None
    editing_changed = Signal(bool)       # correcting has begun or ended
    picked = Signal(list)                # the places on the photo (boxes) of the words that are selected

    def __init__(self, ctl, stats=True, pills_in=None, parent=None):
        """stats: say how much was read in the heading (see set_title). pills_in: a layout under the photo to put the match
        pills in, which then always keep room for one row, so the photo keeps its size from page to page."""
        super().__init__(parent)
        self.ctl, self.with_stats, self.apart = ctl, stats, pills_in is not None
        self.read = None                 # (badge, words, more) for the heading
        self.key = None                  # (prefix, n) shown
        self.hits, self.groups, self.cursor, self.focus = [], [], {}, -1
        self.title_lbl, self.title_base = None, ""
        self.search = {}                 # {(source, line): [(a, b, current)]} from the search box
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.pill_area = PillArea()
        self.pill_area.setWidgetResizable(True)
        self.pill_area.setFrameShape(QFrame.Shape.NoFrame)
        self.pill_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.pill_area.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        host = QWidget()
        self.flow = FlowLayout(host, spacing=5)
        self.pill_area.setWidget(host)
        self.pill_area.setVisible(False)
        self.pill_area.resized.connect(self._fit_pills)
        (pills_in if self.apart else lay).addWidget(self.pill_area)
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._link)
        self.browser.setPlaceholderText("The text of the selected page appears here once it has been read.")
        self.browser.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.browser.customContextMenuRequested.connect(self._menu)
        self.browser.setStyleSheet(f"selection-background-color: {theme.PICK_C}; selection-color: white;")
        self.browser.selectionChanged.connect(self._picked)
        self.browser.viewport().installEventFilter(self)
        self._known = None                           # see _parts()
        self.pick, self._drawing = [], False         # what is selected, as in picks(); the text is being put in the box
        self.editor = TextEditor(ctl)
        self.editor.line_shown.connect(self.line_shown.emit)
        self.editor.finished.connect(self._edited)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.browser)
        self.stack.addWidget(self.editor)
        lay.addWidget(self.stack, 1)
        self.edit_elsewhere = None       # fn(reader, line): correct in a bigger window, where this panel is too small to type in
        self.show_left_out = False       # the lines the deep read seemed to make up are listed only when asked for
        self.words_lbl = QLabel()        # words highlighted while working, with remove / save links
        self.words_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.words_lbl.setWordWrap(True)
        self.words_lbl.setStyleSheet(f"color: {theme.MUTED}; font-size: 11pt;")
        self.words_lbl.linkActivated.connect(self._word_link)
        self.words_lbl.hide()
        lay.addWidget(self.words_lbl)
        for name in ("words_changed", "pages_reset"):
            if hasattr(ctl, name):
                getattr(ctl, name).connect(self._words)
        ctl.text_changed.connect(self._changed)

    def add_find(self, bar):
        """Put a search bar above the text, brought up by a button in its corner."""
        self.layout().insertWidget(self.layout().indexOf(self.stack), bar)
        self.corner = Corner("search", "Find a word in the text (Ctrl+F)", bar, self.browser, opened=bar.focus)
        self.editing_changed.connect(lambda on: bar.close_bar() if on else None)

    # ------------------------------------------------------------ correcting
    def edit_button(self, text=""):
        self.edit_btn = small_button("edit", text, "<b>Correct the text</b><br>Type over mistakes, or take out lines that should not be there. "
                                     "The corrected text is used everywhere; what was read is kept, so you can put it back.<br>"
                                     "Right-click a line to correct or remove just that one.", self.toggle_edit)
        self.edit_btn.setAccessibleName("Correct the text")
        self.edit_btn.setCheckable(True)
        self.edit_btn.setEnabled(False)
        return self.edit_btn

    @property
    def editing(self):
        return self.editor.editing

    def toggle_edit(self):
        self.editor.save() if self.editing else self.edit()
        self._edit_state()

    def edit(self, reader="ocr", line=0):
        """Correct the page shown, starting at a line."""
        if self.edit_elsewhere:
            self._edit_state()
            self.edit_elsewhere(reader, line)
            return
        if self.key and self.editor.start(*self.key, reader, line):
            self.stack.setCurrentWidget(self.editor)
            self.editing_changed.emit(True)
        self._edit_state()

    def flush(self):
        """Save what is being corrected (before the page or the window goes)."""
        if self.editing and not self.editor.save():
            self.editor._close()             # said why already; the page is going, so there is nothing to stay open for

    def _edited(self):
        self.stack.setCurrentWidget(self.browser)
        self._edit_state()
        self.editing_changed.emit(False)
        if self.key:
            self.show(*self.key)

    def _edit_state(self):
        if hasattr(self, "edit_btn"):
            self.edit_btn.setChecked(self.editing)

    def _changed(self, prefix, n):
        """The text of a page was corrected, maybe in another window."""
        if self.key == (prefix, n) and prefix != self.ctl.eng.prefix and self.isVisible():      # the open piece has its own signal
            self.show(prefix, n)

    def _line_at(self, pos):
        """(reader, line) of the text under the mouse, or None."""
        return self._line_of(self.browser.cursorForPosition(pos).block())

    @staticmethod
    def _line_of(block):
        """(reader, line) of a paragraph of the text box, or None."""
        it = block.begin()
        while not it.atEnd():
            for name in it.fragment().charFormat().anchorNames():
                if name.startswith("line:"):
                    _l, reader, i = name.split(":")
                    return reader, int(i)
            it += 1
        return None

    # ------------------------------------------------------------ what is selected, here and on the photo
    def _lines_of(self, reader):
        pg = self.ctl.hub.get(*self.key) if self.key else None
        return ((pg or {}).get(reader) or {}).get("lines") or []

    def _fast_tip(self, i):
        """What the fast reader made of the part that line i of the deep read is in."""
        parts = self._parts()[0]
        for (kind, deep), (after, idx) in zip(parts, [*parts[1:], ("", [])]):
            if kind == "deep" and i in deep:
                lines = [html.escape(self._lines_of("ocr")[k]["text"]) for k in idx] if after == "under" else []
                more = f"<br>\u2026 and {len(lines) - 25} more lines" if len(lines) > 25 else ""
                return "<b>Fast read</b><br>" + ("<br>".join(lines[:25]) + more if lines else "Nothing could be read here.")
        return ""

    def _parts(self):
        """(the page as deep_read.in_place has it, {line of the fast reader: the same line of the deep read})"""
        pg = (self.ctl.hub.get(*self.key) if self.key else None) or {"ocr": {}}
        ocr, deep = pg["ocr"], pg.get("deep")
        if not self._known or self._known[0] is not ocr or self._known[1] is not deep:
            parts = in_place(ocr, deep)
            self._known = ocr, deep, parts, same_lines(self._lines_of("ocr"), self._lines_of("deep"), parts)
        return self._known[2:]

    def _placed(self, reader, i):
        """A line, with where it is on the photo."""
        l = self._lines_of(reader)[i]
        return l if reader == "ocr" or not any(l["box"]) else {**l, "box": place_of(self._lines_of("ocr"), self._lines_of("deep"), self._parts()[1], i)}

    def picks(self):
        """What is selected: [(reader, line, from, to)], as characters of the line's text."""
        cur, out = self.browser.textCursor(), []
        if not cur.hasSelection():
            return out
        first, last = cur.selectionStart(), cur.selectionEnd()
        block = self.browser.document().findBlock(first)
        while block.isValid() and block.position() < last:
            at = self._line_of(block)
            lines = self._lines_of(at[0]) if at else []
            if at and at[1] < len(lines):
                to = places(block.text(), lines[at[1]]["text"])
                a, b = (to[min(max(x - block.position(), 0), len(to) - 1)] for x in (first, last))
                if b > a:
                    out.append((*at, a, b))
            block = block.next()
        return out

    def _picked(self):
        if self._drawing:
            return
        now = self.picks()
        if now != self.pick:
            self.pick = now
            self.picked.emit([span_box(l, a, b) for reader, i, a, b in now if any((l := self._placed(reader, i))["box"])])

    def select(self, first, last):
        """Select from one place to another, each (reader, line, character), and scroll there."""
        ends, block = {}, self.browser.document().begin()                 # end: where it begins (after a sign put before it), where it ends
        while block.isValid():
            at = self._line_of(block)
            for end in (first, last):
                if at == end[:2] and at[1] < len(self._lines_of(at[0])):
                    to = places(block.text(), self._lines_of(at[0])[at[1]]["text"])
                    k = next((k for k, x in enumerate(to) if x >= end[2]), len(to) - 1)
                    ends[end] = block.position() + k + to.count(to[k]) - 1, block.position() + k
            block = block.next()
        cur = self.browser.textCursor()
        cur.clearSelection()
        if first in ends and last in ends:
            forward = ends[first] <= ends[last]
            cur.setPosition(ends[first][not forward])
            cur.setPosition(ends[last][forward], QTextCursor.MoveMode.KeepAnchor)
        self.browser.setTextCursor(cur)

    def pick_at(self, start, end, rot):
        """Select what is at a point of the photo (its line), or from there to another point (whole words): in the deep read, where there is
        one, and otherwise in the fast reader's text. Beside the text: nothing."""
        def near(at, box):
            x0, y0, x1, y1 = rot_box(box, rot)
            return max(x0 - at[0], 0, at[0] - x1) + 2 * max(y0 - at[1], 0, at[1] - y1)          # rather on the same line than above it

        def line_at(at, reader):
            found = [(near(at, l["box"]), i) for i, l in enumerate(self._lines_of(reader)) if any(l["box"]) and l["text"].strip()]
            return min(found, default=(9, None))

        def word_at(at, reader, i, like=""):
            l = self._placed(reader, i)
            return min((-fuzz.ratio(like, m[0].lower(), score_cutoff=70) if like else 0, near(at, span_box(l, *m.span())), *m.span())
                       for m in WORD.finditer(l["text"]))[2:]

        def find(at):
            """(how far off, reader, line, from, to) of the word there"""
            (far, i), (far2, j) = line_at(at, "ocr"), line_at(at, "deep")
            if i is not None and far <= max(far2, .01) and i in same:         # its place in the deep read is known by its words
                a, b = word_at(at, "ocr", i)
                return far, "deep", same[i], *word_at(at, "deep", same[i], self._lines_of("ocr")[i]["text"][a:b].lower())
            if j is not None and (far2 < far or i in under):
                return far2, "deep", j, *word_at(at, "deep", j)
            return (far, "ocr", i, *word_at(at, "ocr", i)) if i is not None else None
        if self.editing:
            return
        parts, same = self._parts()
        under, order = {i for kind, idx in parts if kind == "under" for i in idx}, in_order(parts)
        one, other = find(start), find(end) if end else None
        if not one or end is None and one[0] > .01:
            self.select(("", 0, 0), ("", 0, 0))
            return
        _far, reader, i, a, b = one
        if end is None:
            self.select((reader, i, 0), (reader, i, len(self._lines_of(reader)[i]["text"])))
            return
        _far, reader2, j, c, d = other
        if (order[(reader2, j)], c) >= (order[(reader, i)], a):
            self.select((reader, i, a), (reader2, j, d))
        else:
            self.select((reader, i, b), (reader2, j, c))

    def _put(self, text):
        """Put the page in the text box. What was selected stays so, if it is still there."""
        was, self._drawing = self.pick, True
        try:
            sb = self.browser.verticalScrollBar().value()
            self.browser.setHtml(text)
            if was and all(i < len(self._lines_of(r)) for r, i, _a, _b in was):
                self.select(was[0][:3], (*was[-1][:2], was[-1][3]))
            self.browser.verticalScrollBar().setValue(sb)
        finally:
            self._drawing = False
        self._picked()

    def _set_line(self, reader, line, texts):
        """Put these texts in place of one line."""
        base = self.ctl.text_base(*self.key)
        lines = [l["text"] for l in base[reader][1]]
        if line < len(lines):
            self.ctl.correct_text(*self.key, {reader: lines[:line] + texts + lines[line + 1:]}, base)

    # ------------------------------------------------------------ copying
    def copy_button(self, text=""):
        self.copy_btn = small_button("copy", text, "Copy this page's text", self.copy)
        self.copy_btn.setEnabled(False)
        return self.copy_btn

    def copy(self):
        pg = self.ctl.hub.get(*self.key) if self.key else None
        if pg:
            QApplication.clipboard().setText(plain_text(pg))
            b = self.copy_btn if hasattr(self, "copy_btn") else self.more_btn
            QToolTip.showText(b.mapToGlobal(b.rect().bottomLeft()), "Copied the text of this page", b)

    def more_menu(self, *others, always=()):
        """The same in one "..." button, for a narrow panel. others: (icon, words, what it does); always: those that need no text."""
        b, m = more_button("Correct or copy the text, cite the page, write a note, or choose the word list")
        self.needs_text = [m.addAction(icons.icon(icon), words, fn) for icon, words, fn in (
            ("edit", "Correct the text\u2026", self.toggle_edit), ("copy", "Copy the text", self.copy), *others)]
        for a in self.needs_text:
            a.setEnabled(False)
        for icon, words, fn in always:
            m.addAction(icons.icon(icon), words, fn)
        self.more_btn = b
        return b

    # ------------------------------------------------------------ search and words
    def set_search(self, spans):
        """Highlight the search box's hits (see FindBar.spans) and scroll to the current one."""
        if spans == self.search:
            return
        self.search = spans
        self._render()
        if any(cur for marks in spans.values() for _a, _b, cur in marks):
            self.browser.scrollToAnchor("find")

    def selected_word(self):
        return " ".join(self.browser.textCursor().selectedText().replace("\u25c6", " ").split())

    def _menu(self, pos):
        menu, at = self.browser.createStandardContextMenu(), self._line_at(pos)
        cur = self.browser.textCursor()
        if not cur.hasSelection():
            cur = self.browser.cursorForPosition(pos)
            cur.select(cur.SelectionType.WordUnderCursor)
            self.browser.setTextCursor(cur)
        word = self.selected_word()
        if word and self.key and self.key[0] == self.ctl.eng.prefix:
            short = word if len(word) <= 30 else word[:29] + "\u2026"
            first = menu.actions()[0] if menu.actions() else None
            for label, fn in ((f'Highlight "{short}" on this piece', self.ctl.add_word),
                              (f'Add "{short}" to the word list', self.ctl.save_word_to_list)):
                a = menu.addAction(label)
                a.triggered.connect(lambda _c=False, fn=fn: fn(word))
                menu.insertAction(first, a)
            menu.insertSeparator(first)
        if at:
            first = menu.actions()[0] if menu.actions() else None
            for label, fn in (("Correct this line\u2026", lambda: self.edit(*at)), ("Remove this line", lambda: self._set_line(*at, []))):
                a = menu.addAction(label)
                a.triggered.connect(lambda _c=False, fn=fn: fn())
                menu.insertAction(first, a)
            menu.insertSeparator(first)
        self._popup(menu, self.browser.viewport().mapToGlobal(pos))

    def _popup(self, menu, at):
        menu.exec(at)

    def _words(self):
        words = self.ctl.notes.words(self.ctl.eng.prefix) if self.ctl.eng.prefix else []
        parts = [f"<b>{html.escape(w)}</b> <a href='save:{i}'>save to word list</a> <a href='drop:{i}'>remove</a>"
                 for i, w in enumerate(words)]
        self.words_lbl.setText("Also highlighting: " + " \u00b7 ".join(parts) if parts else "")
        self.words_lbl.setVisible(bool(parts))

    def _word_link(self, link):
        kind, _, i = link.partition(":")
        words = self.ctl.notes.words(self.ctl.eng.prefix)
        if i.isdigit() and int(i) < len(words):
            if kind == "drop":
                self.ctl.remove_word(words[int(i)])
            elif self.ctl.save_word_to_list(words[int(i)]):
                self.ctl.remove_word(words[int(i)])

    # ------------------------------------------------------------ title
    def set_title(self, label):
        """Keep `label` (the box's "Page text" heading) saying when the page shown is being deep read, with a rough
        time left. Updated every second from the controller's deep_queue signal. How much was read goes there too."""
        self.title_lbl, self.title_base = label, label.text()
        label.setTextFormat(Qt.TextFormat.RichText)
        if self.with_stats:                      # takes the room there is, rather than asking for more
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            label.installEventFilter(self)
        self.ctl.deep_queue.connect(lambda *_: self._update_title())
        self._update_title()

    def deep_title(self):
        """'' or e.g. '◆ Deep reading now (area 2 of 4) · about 3 min left' for the page shown."""
        if not self.key or not self.key[1] or self.key[0] != self.ctl.eng.prefix or not self.ctl.page(self.key[1]):
            return ""
        d = self.ctl.page_queue(self.key[1]).get("deep")
        if not d:
            return ""
        if d["now"]:
            return (f"\u25c6 Deep reading now (area {d['total'] - d['left'] + 1} of {d['total']}) \u00b7 "
                    f"{eta_text(d['eta'])} left")
        return f"\u25c6 Deep read waiting \u00b7 {eta_text(d['eta'])}"

    def eventFilter(self, obj, e):
        if obj is self.browser.viewport():
            if e.type() != QEvent.Type.ToolTip:
                return False
            at = self._line_at(e.pos())
            tip = self._fast_tip(at[1]) if at and at[0] == "deep" else ""
            QToolTip.showText(e.globalPos(), tip, self.browser.viewport()) if tip else QToolTip.hideText()
            return True
        if e.type() == QEvent.Type.Resize:
            self._update_title()
        return False

    def _update_title(self):
        if self.title_lbl is None:
            return
        def small(t):
            return f" <span style='color:{theme.MUTED}; font-weight:400; font-size:9.5pt'>&nbsp;{html.escape(t)}</span>" if t else ""
        extra, text, tips = self.deep_title(), html.escape(self.title_base), []
        if self.read:
            mark, words, more = self.read
            text += f" &nbsp;<span style='font-size:9.5pt'>{mark}</span>"
            doc = QTextDocument()
            doc.setDefaultFont(self.title_lbl.font())
            deep = "\u25c6 deep reading" if extra.startswith("\u25c6 Deep reading") else "\u25c6 deep read waiting" if extra else ""
            for tail in (small(words + more) + small(deep), small(words + more), small(words), small(words.split()[0].rstrip(")") + ")") if words[0] == "(" else "", ""):      # as much as fits
                doc.setHtml(text + tail)
                if doc.idealWidth() <= self.title_lbl.width():
                    break
            text += tail
            tips.append(f"<b>{words}{more}</b><br><b>% read</b>: of the areas that look like writing, how much was read confidently. "
                        "Drawings, ruled lines and photos are not counted. Below "
                        f"{int(float(self.ctl.cfg.get('min_readable', 0.5)) * 100)}% is flagged to check; the unread parts are outlined in "
                        "red on the photo.")
        else:
            text += small(extra)
        if extra:
            tips.append(f"{html.escape(extra)}<br>The deep read (better at handwriting) is reading this page's hard parts in the "
                        "background. The time is a rough estimate.")
        if text != self.title_lbl.text():
            self.title_lbl.setText(text)
        self.title_lbl.setToolTip("<br><br>".join(tips))

    # ------------------------------------------------------------ data
    def show_page(self, n):
        self.show(self.ctl.eng.prefix, n)

    def show(self, prefix, n):
        same = self.key == (prefix, n)
        if not same:
            self.flush()                     # corrections typed on the page being left
            self.show_left_out = False
        self.key = (prefix, n)
        if not same:
            self.cursor, self.focus = {}, -1
            self.browser.verticalScrollBar().setValue(0)
            if self.pick:
                self.pick = []
                self.picked.emit([])
        self.read = None
        state = self.ctl.page(n) if prefix == self.ctl.eng.prefix else None
        pg = self.ctl.hub.get(prefix, n) if n else None
        self.hits, self.groups = [], []
        for a in getattr(self, "needs_text", ()):
            a.setEnabled(bool(pg))
        if hasattr(self, "copy_btn"):
            self.copy_btn.setEnabled(bool(pg))
        if hasattr(self, "edit_btn"):
            self.edit_btn.setEnabled(bool(pg))
        if not n or (state is None and pg is None):
            self._pills()
            self._update_title()
            self._put("")
            return
        if not pg:
            self._pills()
            self._update_title()
            if not self.ctl.hub.is_loaded(prefix):
                msg = "loading the text saved earlier\u2026"
            elif state and "blurry" in state["codes"] and not state["approved"]:
                msg = "the text is not read because the photo looks blurry. Keep or retake the page to read it."
            elif state and self.ctl.to_read(n):
                msg = "reading the text\u2026" + (" The parts that are hard to read are then deep read." if self.ctl.then_deep(n) else "")
            elif self.ctl.cfg.get("auto_ocr", True):
                msg = "reading the text\u2026"
            else:
                msg = "automatic text reading is off. Use More \u2192 Read the text again."
            self._put(f"<p style='color:{theme.MUTED}'>Page {n}: {msg}</p>")
            return
        m, o = pg["match"], pg["ocr"]
        self.hits = all_hits(pg)                 # the fast reader's matches, then the deep read's
        groups, order = {}, in_order(self._parts()[0])
        at = lambda i: (order.get(("deep" if self.hits[i].get("deep") else "ocr", self.hits[i]["line"]), 0), self.hits[i]["a"])
        twice = set()                                             # the same match in what the deep read stands for
        for (_k, deep), (kind, idx) in zip(self._parts()[0], self._parts()[0][1:]):
            twice |= set(idx) - set(only_fast(pg, deep, idx)) if kind == "under" else set()
        for i, h in sorted(enumerate(self.hits), key=lambda t: at(t[0])):          # as they are shown
            if not h.get("deep") and h["line"] in twice:
                continue
            g = groups.setdefault(h["term"], {"term": h["term"], "level": "MAYBE", "idx": [], "deep": 0})
            g["idx"].append(i)
            g["deep"] += bool(h.get("deep"))
            if h["strength"] == "HIT":
                g["level"] = "HIT"
        self.groups = sorted(groups.values(), key=lambda g: (g["level"] != "HIT", at(g["idx"][0])))
        self._pills()
        self._stats(m, o)
        self._update_title()
        self._render()
        if self.focus >= 0:
            self.browser.scrollToAnchor(f"h{self.focus}")

    def _stats(self, m, o):
        if not self.with_stats:
            return
        r = o.get("readable")
        words = sum(len(l["text"].split()) for l in o.get("lines", []))
        if not o.get("rv"):
            mark, said = badge("info", "RE-READING"), "read with an older measure"
        elif r is None:
            mark, said = badge("check", "NO TEXT"), "a blank page?"
        else:
            mark, said = badge(read_level(r, self.ctl.cfg), f"{int(r * 100)}% READ"), f"({words} word{'s' if words != 1 else ''})"
        more = " \u00b7 no matches" if self.ctl.hub.terms and not self.hits else ""
        k = corrected(self.ctl.hub.get(*self.key))
        more += f" \u00b7 {k} line{'s' if k != 1 else ''} corrected" if k else ""
        self.read = mark, said, more + (" \u00b7 " + "; ".join(m["labels"]) if m["labels"] else "")

    # ------------------------------------------------------------ pills
    def _pills(self):
        self.flow.clear()
        for g in self.groups:
            k = len(g["idx"])
            b = QPushButton(self._pill_text(g))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(pill_style(g["level"], active=self._active(g)))
            word = "Found" if g["level"] == "HIT" else "Maybe (a weaker or uncertain match)"
            deep = (f"<br>{g['deep']} of them found by the deep read: check against the photo." if g["deep"] else "")
            b.setToolTip(f"{word}: {html.escape(g['term'])}, {k} time{'s' if k != 1 else ''} on this page.{deep}<br>"
                         "Click to go to the next one.")
            b.clicked.connect(lambda _c=False, g=g: self._next(g))
            self.flow.addWidget(b)
            b.show()                     # a new, not yet shown button measures 0 high, which collapsed the pill row
        self.pill_area.setVisible(bool(self.groups) or self.apart)
        self._fit_pills()
        QTimer.singleShot(0, self._fit_pills)            # and again once the layout has settled

    def _active(self, g):
        return self.focus in g["idx"]

    def _pill_text(self, g):
        icon = "\u2605" if g["level"] == "HIT" else "?"
        if g["deep"] == len(g["idx"]):
            icon += "\u25c6"                     # found only by the deep read
        k = len(g["idx"])
        if self._active(g) and k > 1:
            return f"{icon} {g['term']} ({g['idx'].index(self.focus) + 1}/{k})"
        return f"{icon} {g['term']} ({k})"

    def _fit_pills(self):
        if not self.groups:
            if self.apart:
                self.pill_area.setFixedHeight(32)
            return
        w = max(self.pill_area.viewport().width(), 100)
        need = self.flow.heightForWidth(w)
        row = self.flow.itemAt(0).sizeHint().height() if self.flow.count() else 28
        cap = PILL_ROWS * row + (PILL_ROWS - 1) * self.flow.spacing()
        self.pill_area.setFixedHeight(max(min(need, cap) + 2, 32 if self.apart else 0))
        self.pill_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if need > cap
                                                  else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def _next(self, g):
        cur = self.cursor.get(g["term"], -1) + 1
        if cur >= len(g["idx"]):
            cur = 0
        self.cursor[g["term"]] = cur
        self.focus_hit(g["idx"][cur])

    def show_term(self, term):
        """Go to the first place this term was found on the page."""
        g = next((g for g in self.groups if g["term"] == term), None)
        if g:
            self.cursor[term] = 0
            self.focus_hit(g["idx"][0])

    def focus_hit(self, i):
        self.focus = i if 0 <= i < len(self.hits) else -1
        for k, g in enumerate(self.groups):
            it = self.flow.itemAt(k)
            if it and it.widget():
                it.widget().setText(self._pill_text(g))
                it.widget().setStyleSheet(pill_style(g["level"], active=self._active(g)))
                if self._active(g):
                    self.pill_area.ensureWidgetVisible(it.widget())
        self._render()
        if self.focus >= 0:
            self.browser.scrollToAnchor(f"h{self.focus}")
        self.hit_focused.emit(self.focus)

    def _link(self, url):
        s = url.toString()
        if s.startswith("hit:"):
            i = int(s[4:])
            g = next((g for g in self.groups if i in g["idx"]), None)
            if g:
                self.cursor[g["term"]] = g["idx"].index(i)
            self.focus_hit(i)
        elif s.startswith("guess:"):
            what = s[6:]
            if what in ("show", "hide"):
                self.show_left_out = what == "show"
                self._render()
            else:
                self.ctl.keep_guess(*self.key, None if what == "all" else [int(what)])
        elif s == "lost:drop":
            self.ctl.drop_lost(*self.key)

    # ------------------------------------------------------------ text
    def _render(self):
        if not self.key:
            return
        pg = self.ctl.hub.get(*self.key)
        if not pg:
            return
        rows = {}
        for reader in ("ocr", "deep"):
            hits = [(i, h) for i, h in enumerate(self.hits) if bool(h.get("deep")) == (reader == "deep")]
            rows[reader] = lambda idx, reader=reader, hits=hits, **k: self._lines_html(
                self._lines_of(reader), hits, {li: s for (r, li), s in self.search.items() if r == reader}, reader, idx, **k)
        out, last = [], []
        for kind, idx in self._parts()[0]:
            if kind == "under":                                   # seen by hovering over the deep read; here only what is looked for
                wanted = {li for r, li in self.search if r == "ocr"} | set(only_fast(pg, last, idx))
                if 0 <= self.focus < len(self.hits) and not self.hits[self.focus].get("deep"):
                    wanted.add(self.hits[self.focus]["line"])
                idx = [li for li in idx if li in wanted]
            last = idx
            out += rows["ocr"](idx) if kind == "ocr" else rows["deep"](idx, before="\u25c6 ", style=f"background:{theme.BTN}") if kind == "deep" else \
                rows["ocr"](idx, before="[", after="]", style=f"color:{theme.MUTED}; font-size:10pt")
        if not out:
            out.append(f"<p style='color:{theme.MUTED}'>No text was found on this page.</p>")
        out += self._deep_html(pg) + self._left_out_html(pg) + self._lost_html(pg)
        self._put("".join(out))

    def _left_out_html(self, pg):
        """What the deep read was probably making up: out of the way, but not hidden."""
        left = pg.get("left_out")
        if not left:
            return []
        read, k, muted = as_read(pg, "deep")["lines"], len(left), theme.MUTED
        head = (f"<p style='color:{muted}'>Left out: {k} line{'s' if k != 1 else ''} the deep read was probably making up. "
                f"<a href='guess:{'hide' if self.show_left_out else 'show'}'>{'Hide' if self.show_left_out else 'Show'}</a>")
        if not self.show_left_out:
            return [head + "</p>"]
        rows = "".join(f"<div style='color:{muted}'>{html.escape(read[i]['text'])} &nbsp;<a href='guess:{i}'>put back</a></div>" for i in left)
        return [head + (" \u00b7 <a href='guess:all'>Put them all back</a>" if k > 1 else "") + "</p>" + rows]

    def _lost_html(self, pg):
        """Corrections that no longer fit, as the page was read differently since."""
        lost = [f for fs in pg.get("lost", {}).values() for f in fs]
        if not lost:
            return []
        rows = "".join(f"<div>{html.escape(f['was'] or '(nothing)')} \u2192 <b>{html.escape(' / '.join(f['now']) or '(removed)')}</b></div>" for f in lost)
        return [f"<hr><p><b>{len(lost)} of your corrections no longer fit{'s' if len(lost) == 1 else ''}</b>, as this page has been read again and "
                f"came out differently. Make them again if they are still needed, then <a href='lost:drop'>clear this list</a>.</p>{rows}"]

    def _lines_html(self, lines, hits, found=None, reader="ocr", only=(), before="", after="", style=""):
        """Lines as HTML with the given (index, hit) pairs highlighted as clickable links, and the search box's
        hits (found: {line: [(a, b, current)]}) on top of them. only: the lines wanted. before, after: signs before the first of them and after the last."""
        by_line = {}
        for i, h in hits:
            by_line.setdefault(h["line"], []).append((i, h))
        fbg, ffg = focus_colours()
        out = []
        for li in only:
            l, t = lines[li], lines[li]["text"]
            marks = (found or {}).get(li, [])
            spans = [(a, b, None, cur) for a, b, cur in marks]
            spans += [(h["a"], h["b"], (i, h), False) for i, h in by_line.get(li, [])
                      if not any(h["a"] < b and h["b"] > a for a, b, _ in marks)]
            parts, pos = [], 0
            for a, b, hit, current in sorted(spans, key=lambda x: x[:2]):
                if a < pos:
                    continue
                parts.append(html.escape(t[pos:a]))
                word = html.escape(t[a:b])
                if hit is None:
                    bg, fg = (fbg, ffg) if current else (theme.SEARCH_C, "#ffffff")
                    anchor = "<a name='find'></a>" if current else ""
                    parts.append(f"{anchor}<span style='background:{bg}; color:{fg}'>{word}</span>")
                else:
                    i, h = hit
                    bg, fg = theme.HIT_HL if h["strength"] == "HIT" else theme.MAYBE_HL
                    if i == self.focus:
                        bg, fg = fbg, ffg
                    parts.append(f"<a name='h{i}' href='hit:{i}' style='text-decoration:none; background:{bg}; "
                                 f"color:{fg}; font-weight:700'>&nbsp;{word}&nbsp;</a>")
                pos = b
            parts.append(html.escape(t[pos:]))
            mine = f" <span style='color:{theme.MUTED}'>\u270e</span>" if l.get("edited") else ""
            sign, end = before if li == only[0] else "", after if li == only[-1] else ""
            out.append(f"<div style='{style}'><a name='line:{reader}:{li}'></a>{sign}" + "".join(parts) + mine + f"{end}</div>")
        return out

    def _deep_html(self, pg):
        """What to know about the deep read of the page, after its text."""
        (prefix, n), deep = self.key, pg.get("deep")
        head = "<hr><p style='color:%s'><b>\u25c6 Deep read</b>%%s</p>" % theme.MUTED
        if not deep:
            waiting = self.ctl.deep.waiting(prefix, n)
            if not waiting:
                return []
            return [head % (": the area you chose is read next." if self.ctl.deep.asked(prefix, n) else
                            f": {waiting} area(s) waiting; they are read in the background while the fast reader is idle.")]
        out = [head % " of the hard-to-read parts, by a slower reader that is better at handwriting. It can guess wrongly, so check it against the photo. "
               "Hover over it to see what the fast reader made of the same part."] if deep["lines"] else []
        none = [k for k, c in enumerate(deep["chunks"]) if c.get("asked") and not any(l["chunk"] == k for l in as_read(pg, "deep")["lines"])]
        if none:
            out.append(head % (": nothing could be read in " + ("the area you chose." if len(none) == 1 else f"{len(none)} of the areas you chose.")))
        return out
