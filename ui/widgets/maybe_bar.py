"""One line in Review for deciding about a page's possible (MAYBE) word-list matches: accept it as a match,
remove it, or undo. Hidden when there is nothing to decide on the page."""
import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

import deep_read
from results import all_hits, hit_line
from ui import icons, theme


def maybe_terms(pg):
    """The page's undecided possible matches (the fast reader's, then any only the deep read found), each term once.
    A term the fast reader found definitely is not asked about."""
    hits = all_hits(pg)
    sure = {h["term"] for h in hits if h["strength"] == "HIT" and not h.get("deep")}
    return list(dict.fromkeys(h["term"] for h in hits if h["strength"] == "MAYBE" and h["term"] not in sure))


def deep_view(pg, term):
    """What the deep read made of a possible match: 'found', 'not seen', 'waiting' or '' (not read there)."""
    if not pg:
        return ""
    if any(h["term"] == term and h["strength"] == "HIT" for h in (pg.get("deep_match") or {}).get("hits", [])):
        return "found"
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
    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.n, self.term = ctl, 0, None
        # the word and what the deep read made of it (up to two lines: the column is narrow on a laptop), buttons below
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 4)
        outer.setSpacing(4)
        self.lbl = QLabel()
        self.lbl.setTextFormat(Qt.TextFormat.RichText)
        self.lbl.setWordWrap(True)
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.lbl.setFixedHeight(2 * self.lbl.fontMetrics().lineSpacing() + 8)
        outer.addWidget(self.lbl)
        lay = QHBoxLayout()
        lay.setSpacing(6)
        outer.addLayout(lay)

        def btn(text, ic, tip, cb):
            b = QPushButton(text)
            b.setObjectName("chip")
            b.setIcon(icons.icon(ic))
            b.setToolTip(tip)
            b.setFixedHeight(30)
            b.clicked.connect(cb)
            lay.addWidget(b)
            return b
        self.yes = btn("Match", "keep", "Yes, this is a match: it counts as found (green), on the page, in Analysis, "
                       "the CSV files and the PDF summary.", lambda: self._decide("yes"))
        self.no = btn("Not a match", "cancel", "No, not a match: remove it from this page (you can undo).",
                      lambda: self._decide("no"))
        self.undo = btn("Undo", "back", "Make it a possible match again.", lambda: self._decide(None))
        lay.addStretch()
        self.hide()
        self.setToolTip("Possible word-list matches are words close to a term on your list (a letter or two different, "
                        "or without the context words). Decide here whether each is really a match.<br>Click a "
                        "<b>?</b> pill to pick which one.")

    # ------------------------------------------------------------------ what to show
    def show_page(self, n):
        if n != self.n:
            self.n, self.term = n, None
        self.refresh()

    def focus_hit(self, i):
        """A pill was clicked in the page text: if it is a possible (or decided) match, decide about that one."""
        hits = all_hits(self.ctl.ocr_page(self.n))
        if 0 <= i < len(hits):
            t = hits[i]["term"]
            if t in maybe_terms(self.ctl.ocr_page(self.n)) or t in self._verdicts():
                self.term = t
                self.refresh()

    def _verdicts(self):
        if not self.n or not self.ctl.page(self.n):
            return {}
        return self.ctl.hub.verdicts_for(self.ctl.eng.prefix, self.n)

    def refresh(self):
        pg = self.ctl.ocr_page(self.n) if self.n else None
        undecided, vs = maybe_terms(pg), self._verdicts()
        if self.term not in undecided and self.term not in vs:
            self.term = undecided[0] if undecided else None
        t, v = self.term, vs.get(self.term)
        muted = theme.MUTED
        self.setVisible(t is not None)
        if v:
            word = "accepted as a match" if v == "yes" else "removed (not a match)"
            lv = "hit" if v == "yes" else "idle"
            mark = theme.LEVELS["hit"][2] if v == "yes" else "\u00d7"
            self.lbl.setText(f"<b style='color:{theme.level_color(lv)}'>{mark} "
                             f"{html.escape(t)}</b> {word}")
        elif t is not None:
            k = len(undecided)
            pos = f" ({undecided.index(t) + 1} of {k})" if k > 1 else ""
            note = {"found": " \u00b7 the deep read found it too",
                    "close": " \u00b7 the deep read also read something close",
                    "deep only": " \u00b7 \u25c6 found only by the deep read: check the photo",
                    "not seen": " \u00b7 the deep read didn't see it there",
                    "waiting": " \u00b7 the deep read will check it"}.get(deep_view(pg, t), "")
            bg, fg = theme.level_color("maybe"), theme.on("maybe")
            self.lbl.setText(f"<span style='background:{bg}; color:{fg}; font-weight:700'>&nbsp;? {html.escape(t)}&nbsp;</span>"
                             f" possible match{pos}<span style='color:{muted}'>{note}</span>")
        self.yes.setEnabled(t is not None and not v)
        self.no.setEnabled(t is not None and not v)
        self.undo.setEnabled(bool(v))
        for b in (self.yes, self.no):
            b.setVisible(not v)
        self.undo.setVisible(bool(v))

    def _decide(self, verdict):
        if not self.term or not self.n:
            return
        t = self.term
        undecided = maybe_terms(self.ctl.ocr_page(self.n))
        self.ctl.set_verdict(self.n, t, verdict)
        rest = [x for x in undecided if x != t]
        # go on to the next undecided one on the page; after the last, keep showing this one (so it can be undone)
        self.term = rest[0] if verdict and rest else t
        self.refresh()
