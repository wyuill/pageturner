"""One line in Review for deciding about a page's possible (MAYBE) word-list matches: accept it as a match,
remove it, or undo. Hidden when there is nothing to decide on the page."""
import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy

from pageturner import deep_read
from pageturner.results import all_hits, hit_line
from pageturner.ui import icons, theme
from pageturner.ui.widgets.common import icon_button


def maybe_terms(pg):
    """The page's undecided possible matches (the fast reader's, then any only the deep read found), each term once.
    A term either of them found definitely is not asked about (see results.agreed)."""
    hits = all_hits(pg)
    sure = {h["term"] for h in hits if h["strength"] == "HIT"}
    return list(dict.fromkeys(h["term"] for h in hits if h["strength"] == "MAYBE" and h["term"] not in sure))


def deep_view(pg, term):
    """What the deep read made of a possible match: 'close', 'deep only', 'not seen', 'waiting' or '' (not read there)."""
    if not pg:
        return ""
    if not pg.get("deep") or pg["deep"].get("part") and not pg["deep"]["lines"]:
        return "waiting"
    rot = pg["ocr"].get("rotation", "none")
    boxes = [hit_line(pg, h)["box"] for h in pg["match"]["hits"] if h["term"] == term and not h.get("deep")]
    if not boxes:
        return "deep only"                       # the fast reader didn't find it at all
    if boxes and all(deep_read.covers(pg["deep"], b, rot) for b in boxes):
        deep_terms = {h["term"] for h in (pg.get("deep_match") or {}).get("hits", [])}
        return "close" if term in deep_terms else "not seen"
    return "waiting"


class MaybeBar(QFrame):
    go_to = Signal(str)                          # show this term in the page text and on the photo

    def __init__(self, ctl, go=None):
        """go(n): show another page of the same piece."""
        super().__init__()
        self.ctl, self.n, self.term = ctl, 0, None
        self.go, self.piece = go or ctl.select, None          # piece None: the open one
        # the word (what the deep read made of it is in its tooltip) and what to do with it, on one line
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 4)
        lay.setSpacing(6)
        self.lbl = QLabel()
        self.lbl.setTextFormat(Qt.TextFormat.RichText)
        self.lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)         # a long one is cut off, not the buttons
        lay.addWidget(self.lbl, 1)
        self.back = icon_button("back", "The possible match before this one, on this page or an earlier one", lambda: self.step(-1))
        self.next = icon_button("next", "The next possible match, on this page or a later one", lambda: self.step(1))
        self.pos = QLabel()
        self.pos.setObjectName("muted")

        def btn(text, ic, tip, cb):
            b = QPushButton(text)
            b.setObjectName("chip")
            b.setIcon(icons.icon(ic))
            b.setToolTip(tip)
            b.clicked.connect(cb)
            lay.addWidget(b)
            return b
        self.yes = btn("Match", "keep", "Yes, this is a match: it counts as found (green), on the page, in Explore the text, "
                       "the CSV files and the PDF summary.", lambda: self._decide("yes"))
        self.no = btn("Not a match", "cancel", "No, not a match: remove it from this page (you can undo).",
                      lambda: self._decide("no"))
        self.undo = btn("Undo", "back", "Make it a possible match again.", lambda: self._decide(None))
        for w in (self.back, self.pos, self.next):
            lay.addWidget(w)
        self.hide()
        self.setToolTip("Possible word-list matches are words close to a term on your list (a letter or two different, "
                        "or without the context words). Decide here whether each is really a match.<br>Click a "
                        "<b>?</b> pill to pick which one.")

    # ------------------------------------------------------------------ what to show
    @property
    def prefix(self):
        return self.piece or self.ctl.eng.prefix

    def _page(self, n):
        return self.ctl.hub.get(self.prefix, n) if n else None

    def show_page(self, n, prefix=None):
        piece = None if prefix == self.ctl.eng.prefix else prefix
        if (n, piece) != (self.n, self.piece):
            self.n, self.piece, self.term = n, piece, None
        self.refresh()

    def focus_hit(self, i):
        """A pill was clicked in the page text: if it is a possible (or decided) match, decide about that one."""
        hits = all_hits(self._page(self.n))
        if 0 <= i < len(hits):
            t = hits[i]["term"]
            if t in maybe_terms(self._page(self.n)) or t in self._verdicts():
                self.term = t
                self.refresh()

    def _verdicts(self):
        if not self.n or not (self.piece or self.ctl.page(self.n)):
            return {}
        return self.ctl.hub.verdicts_for(self.prefix, self.n)

    def refresh(self):
        pg = self._page(self.n)
        undecided, vs = maybe_terms(pg), self._verdicts()
        if self.term not in undecided and self.term not in vs:
            self.term = undecided[0] if undecided else None
        t, v = self.term, vs.get(self.term)
        pos = tip = ""
        self.setVisible(t is not None)
        if v:
            word = "accepted as a match" if v == "yes" else "removed (not a match)"
            lv = "hit" if v == "yes" else "idle"
            mark = theme.LEVELS["hit"][2] if v == "yes" else "\u00d7"
            self.lbl.setText(f"<b style='color:{theme.level_color(lv)}'>{mark} "
                             f"{html.escape(t)}</b> {word}")
        elif t is not None:
            k = len(undecided)
            pos = f"{undecided.index(t) + 1} of {k}" if k > 1 else ""
            note = {"close": "The deep read also read something close.", "deep only": "Only the deep read found it.",
                    "not seen": "The deep read did not see it there.", "waiting": "The deep read will check it."}.get(deep_view(pg, t), "")
            bg, fg = theme.level_color("maybe"), theme.on("maybe")
            self.lbl.setText(f"<span style='background:{bg}; color:{fg}; font-weight:700'>&nbsp;? {html.escape(t)}&nbsp;</span>")
            tip = f"<b>{html.escape(t)}</b> is a possible match. {note}"
        self.pos.setText(pos)
        self.pos.setVisible(bool(pos))
        self.lbl.setToolTip(tip)
        self.yes.setEnabled(t is not None and not v)
        self.no.setEnabled(t is not None and not v)
        self.undo.setEnabled(bool(v))
        for b, d in ((self.back, -1), (self.next, 1)):
            b.setEnabled(self._beside(d) is not None)
        for b in (self.yes, self.no):
            b.setVisible(not v)
        self.undo.setVisible(bool(v))

    def _beside(self, d):
        """(page, term) of the possible match before (-1) or after (1) this one, or None."""
        if not self.n:
            return None
        here = maybe_terms(self._page(self.n))
        i = here.index(self.term) + d if self.term in here else 0 if d > 0 else len(here) - 1
        if 0 <= i < len(here):
            return self.n, here[i]
        pages = [n for prefix, n in list(self.ctl.hub.pages) if prefix == self.piece] if self.piece else self.ctl.pages
        for n in sorted((n for n in pages if (n - self.n) * d > 0), reverse=d < 0):
            terms = maybe_terms(pg) if (pg := self._page(n)) else []
            if terms:
                return n, terms[0 if d > 0 else -1]
        return None

    def step(self, d):
        to = self._beside(d)
        if to:
            if to[0] != self.n:
                self.go(to[0])
            self.n, self.term = to
            self.refresh()
            self.go_to.emit(self.term)

    def _decide(self, verdict):
        if not self.term or not self.n:
            return
        t = self.term
        undecided = maybe_terms(self._page(self.n))
        self.ctl.set_verdict(self.n, t, verdict, self.piece)
        rest = [x for x in undecided if x != t]
        # go on to the next undecided one on the page; after the last, keep showing this one (so it can be undone)
        self.term = rest[0] if verdict and rest else t
        self.refresh()
