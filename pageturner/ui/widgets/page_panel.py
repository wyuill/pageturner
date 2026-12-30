"""The page photo, shared by Capture and Review (and the pop-up viewer), so a page looks and behaves the same
everywhere:

 - PagePanel   titled panel: the photo with its overlays, a status line, and a row of check results that says *why*
               a page is red, amber or green. Header buttons: text areas on/off, original photo, rotate, enlarge.
 - PageDialog  a big pop-up: photo on one side, the page's text (with match pills) on the other, Previous / Next.
 - render_page draw any saved page (of any piece) into an ImageView, with read / unread text areas and matches.
"""
import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QSplitter, QStackedWidget,
                               QVBoxLayout, QApplication, QToolTip)

from pageturner import page_detect as pd
from pageturner.deep_read import engine_name
from pageturner.engine import FAILED_CODES, PROBLEM_TEXT
from pageturner.ocr import READ_CONF
from pageturner.results import all_hits, corrected
from pageturner.ui import icons, theme
from pageturner.ui.widgets.aspect_box import AspectBox
from pageturner.ui.widgets.find_bar import FindBar
from pageturner.ui.widgets.notes_panel import NotesPanel, text_and_notes
from pageturner.ui.widgets.common import badge, eta_text, icon_button, info_icon, ordinal, set_status, small, status_label
from pageturner.ui.widgets.image_view import ROT_DEG, ImageView, rot_box, upright_size
from pageturner.ui.widgets.photos import photos
from pageturner.ui.widgets.text_panel import TextPanel, focus_colours, small_button

MOVE = {"left": "right", "right": "left", "top": "down", "bottom": "up"}


def min_readable(cfg):
    return float(cfg.get("min_readable", 0.5))


# ---------------------------------------------------------------- why is this page red / amber / green
def page_checks(cfg, p, pg, with_text=True, deep_wait=None, reading=False):
    """The result of each check on a page, as [(level, short text, longer explanation)]. p: page state (or None
    for pages of another piece), pg: its OCR result (or None), deep_wait: hard areas waiting for the deep read, reading: its text is
    being read, or waiting to be."""
    out = []
    if p:
        c, kept = p["codes"], p["approved"]
        cuts = [x[4:] for x in c if x.startswith("cut_")]
        bad = []
        if "covered" in c:
            bad.append(("problem", "Something on the page", "The page outline has a piece missing \u2014 a hand or an object "
                        "is probably in the way."))
        if cuts:
            bad.append(("problem", "Cut off: " + " and ".join(cuts), "Part of the page runs off the edge of the photo on that side."))
        for code in ("spread_cut", *FAILED_CODES):
            if code in c:
                bad.append(("problem", PROBLEM_TEXT[code].split(" - ")[0], PROBLEM_TEXT[code]))
        if "legacy" in c:
            bad.append(("problem", "Flagged", p.get("notes") or "Flagged for a retake"))
        edges = [x[5:] for x in c if x.startswith("edge_")]
        if edges:
            bad.append(("check", "Reaches the edge: " + " and ".join(edges),
                        "The page reaches the edge of the photo there. Check nothing is missing."))
        if "uneven" in c:
            bad.append(("check", "Ragged outline", "The page outline is very uneven. Check nothing is over it."))
        if "not_found" in c:
            bad.append(("check", "Edges not found", "The page edges could not be found, so the whole photo was kept."))
        sh, need = p.get("sharpness"), float(cfg.get("min_sharpness", 60))
        if "blurry" in c:
            bad.append(("check", f"Blurry ({sh:.0f})" if sh is not None else "Blurry",
                        f"Sharpness {sh:.0f}; {need:.0f} or more counts as sharp." if sh is not None else "The text looks blurry."))
        if "duplicate" in c:
            bad.append(("check", "Same as the page before?", "This photo looks almost the same as the previous page \u2014 "
                        "was the page turned?"))
        if kept and bad:
            out.append(("ok", "Kept by you", "You chose to keep this page despite the warnings after it."))
            out += [("idle", t, tip) for _, t, tip in bad]
        else:
            out += bad
        if not cuts and "covered" not in c and "not_found" not in c:
            out.append(("idle", "Cropped loosely", "The edges were not certain enough to straighten the page, so more "
                        "of the photo was kept.") if p.get("how") == "box" else
                       ("ok", "One sheet", "Cropped to the one sheet with the writing on it. Right-click its small picture, Crop to the whole open file shows the rest.")
                       if p.get("how") == "sheet" else
                       ("ok", "Edges found", "Page edges found; the page was flattened and cropped.") if p.get("cropped")
                       else ("idle", "Not cropped", "The whole photo was kept."))
        if "blurry" not in c and sh is not None:
            out.append(("ok", "Sharp", f"Sharpness {sh:.0f}; {need:.0f} or more counts as sharp."))
    if with_text:
        if pg:
            r = pg["ocr"].get("readable")
            if not pg["ocr"].get("rv"):
                out.append(("info", "Re-reading text…", "This page was read before the % read measure was improved; "
                            "it is being read again."))
            elif r is None:
                out.append(("idle", "No text found", "Only writing that shows through from the back of the paper was found." if pg["ocr"].get("through") else
                            "Nothing that looks like writing was found (a blank page?)."))
            else:
                lv = "ok" if r >= min_readable(cfg) else "check"
                if p and p["approved"] and lv == "check":
                    lv = "idle"
                k = len(pg["ocr"].get("through") or [])
                out.append((lv, f"{int(r * 100)}% text read", (f"{k} area{'s' if k != 1 else ''} of writing that shows through from the back of the "
                            "paper w" + ("ere" if k != 1 else "as") + " left out. " if k else "") + "Of the areas that look like writing, how much was read "
                            f"confidently. Below {int(min_readable(cfg) * 100)}% is flagged to check. Drawings and ruled "
                            "lines are not counted."))
        elif p and not ("blurry" in p["codes"] and not p["approved"]):
            out.append(("info", "Reading text\u2026" if reading or cfg.get("auto_ocr", True) else "Text not read",
                        "The text of this page has not been read yet."))
    if pg and "deep" in pg and pg["deep"].get("part"):
        k = len(pg["deep"]["chunks"])
        out.append(("ok", f"Your areas read ({k})", f"{k} area(s) that you drew on the photo were read by the deep reader. It is in the page text, "
                    "marked \u25c6: check it against the photo."))
    if pg and "deep" in pg and not pg["deep"].get("part"):
        k, by = len(pg["deep"]["chunks"]), engine_name(pg["deep"].get("engine"))
        out.append(("ok", f"Deep read ({k})" if k else "Deep read: not needed",
                    f"{k} hard-to-read area(s) were read again by the deep reader{f' ({by})' if by else ''}, which is better at handwriting. "
                    "Its text is in the page text, marked \u25c6: check it against the photo." if k else
                    "The fast reader read everything confidently, so nothing needed reading again."))
    elif deep_wait:
        out.append(("idle", f"Deep read waiting ({deep_wait})", f"{deep_wait} hard-to-read area(s) of this page are "
                    "waiting for the deep reader, which works in the background when the fast reader is idle."))
    k = corrected(pg) if pg else 0
    if k:
        out.append(("info", f"Text corrected ({k})", f"You have corrected, added or removed {k} line{'s' if k != 1 else ''} of this page's text."))
    return out                               # the word-list matches have their own pills


def checks_html(items):
    return " ".join(badge(lv, t) for lv, t, _ in items)


def checks_tip(items):
    rows = "".join(f"<tr><td>{badge(lv, t)}</td><td>{html.escape(tip)}</td></tr>" for lv, t, tip in items)
    return f"<b>The checks on this page</b><table cellpadding=3>{rows}</table>"


# ---------------------------------------------------------------- drawing a page
def highlight_button(ctl):
    """One button, three states: all (read, unread, matches), matches only, none. Key: H."""
    b = QPushButton()
    b.setObjectName("chip")
    b.setIcon(icons.icon("highlight", size=16))
    b.setAccessibleName("Highlight")
    b.setFixedWidth(98)                      # the same whatever it says
    b.setToolTip("<b>Highlight</b>: what is outlined on the photo (H):<br><b>all</b>: text read (<span style='color:%s'>blue</span>), "
                 "not read (<span style='color:%s'>red</span>) and word-list matches<br><b>matches</b>: matches only"
                 "<br><b>none</b>: nothing. The page text stays highlighted." % (theme.READ_C, theme.UNREAD_C))
    b.clicked.connect(lambda _c=False: ctl.cycle_highlight())

    def show(state=None):
        b.setText(ctl.highlight().capitalize())
    ctl.highlight_changed.connect(show)
    show()
    return b


def text_boxes(cfg, pg, rot, focus=-1, state="all"):
    """Overlay boxes for a page's text: read lines (blue), unread text (red), matches (green / amber) and the
    match being looked at (focus yellow)."""
    boxes = []
    if not pg:
        return boxes
    o = pg["ocr"]
    if state == "all":
        boxes += [(rot_box(l["box"], rot), theme.READ_C, "read") for l in o.get("lines", []) if l["conf"] >= READ_CONF]
        boxes += [(rot_box(b, rot), theme.UNREAD_C, "unread") for b in o.get("unread", [])]
    for i, h in enumerate(all_hits(pg) if state != "none" else []):
        col = theme.LEVELS["hit"][0] if h["strength"] == "HIT" else theme.LEVELS["maybe"][0]
        boxes.append((rot_box(h["box"], rot), col, "hit"))
        if i == focus:
            boxes.append((rot_box(h["box"], rot), focus_colours()[0], "focus"))
    return boxes


def render_page(ctl, view, ref, original=False, focus=-1, load=True, extra_boxes=(), keep_zoom=False,
                find_boxes=(), picked=(), words=True):
    """Draw a saved page (ref from ctl.page_ref) into an ImageView. load=False only redraws the overlays. words: say on the photo that it is to
    be retaken or checked; the coloured frame says so too."""
    p = ref["state"]
    view.showing_original = bool(original)
    if load:
        view.set_pins([])                       # the notes panel draws them again for its own page
    pg = ctl.hub.get(ref["prefix"], ref["n"])
    if original and p and p.get("original"):
        if load:
            view.set_image(photos().get(p["original"]))
        quad = None
        if p.get("quad"):
            W, H = upright_size(p["original"])
            quad = [(x / W, y / H) for x, y in p["quad"]]
        view.set_overlay(quad=quad, quad_color=theme.GOLD, status=(p["level"], "Original photo"))
        return
    rot = ref["rotation"]
    if load:
        view.set_image(photos().get(ref["path"], rot, ref.get("adjust")), keep_zoom=keep_zoom)
    boxes = text_boxes(ctl.cfg, pg, rot, focus, ctl.highlight()) \
        + [(rot_box(b, rot), theme.SEARCH_C, "search") for b in extra_boxes]
    for b, current in find_boxes:
        boxes.append((rot_box(b, rot), theme.SEARCH_C, "search"))
        if current:
            boxes.append((rot_box(b, rot), focus_colours()[0], "focus"))
    boxes += [(rot_box(b, rot), theme.PICK_C, "wait") for b in ctl.asked_boxes(ref["prefix"], ref["n"])]
    boxes += [(rot_box(b, rot), theme.PICK_C, "pick") for b in picked]
    if not p:
        view.set_overlay(boxes=boxes)
        return
    lv = ctl.tile_level(p)
    cut_codes = [c[4:] for c in p["codes"] if c.startswith("cut_")] if p["level"] == "problem" else []
    deg = ROT_DEG.get(rot, 0)
    vr = int(ctl.cfg.get("view_rotation", 0))
    arrow = MOVE[pd.rotate_side(cut_codes[0], vr)] if len(cut_codes) == 1 else ""
    label = {"problem": "Retake", "check": "Check"}.get(lv, "")          # a possible match is in the pills
    view.set_overlay(boxes=boxes, status=(lv, label if words else "") if label else None,
                     cut=[pd.rotate_side(s, deg) for s in cut_codes], arrow=arrow)


def page_status(ctl, p):
    """(level, sentence) for the line under a page."""
    lv = ctl.tile_level(p)
    if p["level"] in ("problem", "check"):
        return p["level"], p["advice"]
    if lv == "check":
        return "check", "Hard to read \u2014 check the text, retake if needed"
    if lv == "maybe":
        return "maybe", "Possible match"
    if lv == "hit":
        return "hit", "Word-list match" + (f": {p['summary']}" if p["summary"] else "")
    if p["approved"] and p["codes"]:
        return "ok", "Kept"
    how = {"box": "cropped loosely", "sheet": "cropped to one sheet"}.get(p.get("how"), "cropped")
    return "ok", "Saved" + (f" \u00b7 {how}" if p.get("cropped") else "")


# ---------------------------------------------------------------- the panel
class PagePanel(QFrame):
    """The page photo panel. aspect: keep a 4:3 box (Capture); interactive: zoom and pan (Review);
    text_checks: include the % read in the check row (where no text panel shows it); one_line: the check row goes beside the
    status sentence, where there is room; buttons_below: the buttons go under the photo, and the match pills above it."""
    rotate = Signal()

    def __init__(self, ctl, main, title="Page", tip="", aspect=True, interactive=False, text_checks=False, one_line=False, buttons_below=False):
        super().__init__()
        self.ctl, self.main = ctl, main
        self.pills_above = buttons_below
        self.text_checks = text_checks
        self.show_original = False
        self.n, self.focus = 0, -1
        self.extra = {}                  # (prefix, n) -> extra boxes (Search results)
        self.line = None                 # the box of the line being corrected in the page text
        self.picked = []                 # the boxes of the words selected in the page text
        self.find = None                 # a FindBar searching this panel's pages (Review)
        self.after_draw = lambda: None   # e.g. put the pins back
        self.banner = False              # the banner tells what is wrong with a page (Take photos): not here again
        self.setObjectName("panel")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(4)
        self.head = QHBoxLayout()
        self.head.setSpacing(6)
        self.title = QLabel(title)
        self.title.setObjectName("panelTitle")
        self.head.addWidget(self.title)
        self.head.addWidget(info_icon(tip or self._tip()))
        self.head.addStretch()
        self.areas_btn = highlight_button(ctl)
        ctl.highlight_changed.connect(lambda _s: self.redraw())
        self.head.addWidget(self.areas_btn)
        self.orig_btn = QPushButton("Original")
        self.orig_btn.setObjectName("chip")
        self.orig_btn.setCheckable(True)
        self.orig_btn.setToolTip("Show the photo as it was taken, with the page edges that were found")
        self.orig_btn.toggled.connect(self._toggle_original)
        self.head.addWidget(self.orig_btn)
        self.rot_btn = icon_button("rotate", "Turn the page a quarter turn clockwise. The text is read again the right way up.",
                                   lambda: ctl.rotate(self.n))
        self.head.addWidget(self.rot_btn)
        if not interactive:                      # the photo is big enough where it can be zoomed (Review)
            self.head.addWidget(icon_button("expand", "Show this page bigger, next to its text (or click the page)", self.open_dialog))
        lay.addLayout(self.head)
        self.body = QStackedWidget()
        self.view = ImageView("No page yet", interactive=interactive)
        if not interactive:
            self.view.setCursor(Qt.CursorShape.PointingHandCursor)
            self.view.clicked.connect(self.open_dialog)
        self.box = AspectBox(self.view) if aspect else self.view
        self.body.addWidget(self.box)
        lay.addWidget(self.body, 1)
        # status line, with where the page is in the reading queues on its right (no extra height, so nothing jumps)
        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.status = status_label()
        self.status.setWordWrap(True)              # a long sentence wraps rather than being cut off
        srow.addWidget(self.status, 0 if one_line else 4)
        self.queue_lbl = QLabel()
        self.queue_lbl.setObjectName("muted")
        self.queue_lbl.setStyleSheet("font-size: 11pt;")
        # takes only the room left over (clipped, full text in the tooltip): it must never push the panel wider
        self.queue_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.queue_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        srow.addWidget(self.queue_lbl, 2)
        self.next_btn = QPushButton("Priority read")
        self.next_btn.setObjectName("chip")
        self.next_btn.setIcon(icons.icon("next"))
        self.next_btn.setToolTip("Deep read this page next, ahead of the others waiting. A page being read now pauses "
                                 "after the area it is on and carries on afterwards.")
        self.next_btn.clicked.connect(lambda: (ctl.deep_fast_track(self.n), self._queue()))
        self.next_btn.setFixedHeight(26)           # no taller than the status line, so showing it moves nothing
        self.next_btn.hide()
        srow.addWidget(self.next_btn)
        lay.addLayout(srow)
        self.view.area_drawn.connect(lambda box: ctl.ask_area(ctl.eng.prefix, self.n, box) if ctl.page(self.n) else None)
        ctl.deep_queue.connect(lambda *_: self._queue())     # every second: keep the place in the queue up to date
        self.checks = QLabel()
        self.checks.setTextFormat(Qt.TextFormat.RichText)
        self.checks.setWordWrap(True)
        self.checks.setStyleSheet("font-size: 11pt;")
        self.checks.setMinimumHeight(22)
        if one_line:
            srow.insertWidget(1, self.checks, 5)
        else:
            lay.addWidget(self.checks)
        self.pills = QVBoxLayout()               # for a TextPanel's match pills
        if buttons_below:
            lay.removeItem(self.head)
            lay.addLayout(self.head)
            lay.insertLayout(0, self.pills)
        else:
            lay.addLayout(self.pills)

    def _tip(self):
        return ("<b>The page photo</b>, flattened and cropped to its edges.<br>"
                f"<b style='color:{theme.LEVELS['hit'][0]}'>Green boxes</b> are word-list matches. With "
                f"Highlight on All, <b style='color:{theme.READ_C}'>blue</b> = text read, "
                f"<b style='color:{theme.UNREAD_C}'>red</b> = text that could not be read.<br>"
                "The coloured tags underneath say what each check found, so you can see why a page is red or amber.<br>"
                "Click the page (or \u2922) to see it bigger next to its text.")

    AREA_TIP = ("Drag a box round writing on the photo to have the deep reader read it, for example faint writing or handwriting that was missed. "
                "It is read next, also when deep read is off, and put in its place in the page text. Esc: give up.")
    AREA_HINT = "Drag a box round the writing you want read. Scroll to zoom. Esc: give up."

    def start_area(self, on=True):
        """The next drag on the photo is an area to deep read."""
        if on:
            self.orig_btn.setChecked(False)
        self.view.draw_area(on)

    def _queue(self):
        """'Text: 3rd in line' / 'Deep read: 4 areas, 6th in line, about 5 min' for the page shown."""
        q = self.ctl.page_queue(self.n) if self.n and self.ctl.page(self.n) else {"fast": None, "deep": None}
        parts, tip = [], []
        if q["fast"] is not None:
            parts.append("Reading the text now" if q["fast"] == 0 else
                         f"Text: {ordinal(q['fast'] + 1)} in line \u00b7 {eta_text(q['fast_eta'])}")
            tip.append("The fast reader reads every page within seconds of it being saved, in order.")
        d = q["deep"]
        if d:
            if d["now"]:
                parts.append(f"\u25c6 Deep reading now: area {d['total'] - d['left'] + 1} of {d['total']}")
            else:
                # short: the "Deep read waiting (k areas)" tag is just below
                parts.append(f"\u25c6 {ordinal(d['index'] + 1)} in line \u00b7 {eta_text(d['eta'])}")
            tip.append("The deep read (better at handwriting) works through the hard parts of each page in the "
                       "background, while the fast reader is idle. The time is a rough estimate.")
        full = " \u00b7 ".join(parts)
        w = self.queue_lbl.width()
        # shorten with "…" at the end rather than letting the start be clipped off (full text in the tooltip)
        self.queue_lbl.setText(self.queue_lbl.fontMetrics().elidedText(full, Qt.TextElideMode.ElideRight, w)
                               if w > 40 else full)
        self.queue_lbl.setToolTip("<br>".join(([html.escape(" \u00b7 ".join(parts))] if parts else []) + tip))
        self.next_btn.setVisible(bool(d) and not d["now"] and d["index"] > 0)

    def set_buttons_enabled(self, on):
        for b in (self.orig_btn, self.rot_btn, self.areas_btn):
            b.setEnabled(on)

    # ------------------------------------------------------------ showing a page
    def show_page(self, n, keep_focus=False):
        if n != self.n or not keep_focus:
            self.focus = -1
        if n != self.n:
            self.picked = []
            self.view.draw_area(False)
        QTimer.singleShot(0, self._queue)
        self.n = n
        p = self.ctl.page(n)
        self.set_buttons_enabled(bool(p))
        if not p:
            self.view.clear()
            self.status.setText("")
            self.checks.setText("")
            return
        self.orig_btn.setEnabled(bool(p.get("original")))
        self._draw(load=True)
        lv, txt = page_status(self.ctl, p)
        said = self.banner and n == self.ctl.problem and lv == "problem"
        set_status(self.status, lv, txt)
        if said or self.pills_above and lv in ("hit", "maybe"):       # the pills say which words
            self.status.setText("")
        self.status.setToolTip(html.escape(p["notes"]) if p["notes"] else "")
        items = page_checks(self.ctl.cfg, p, self.ctl.ocr_page(n), with_text=self.text_checks,
                            deep_wait=self.ctl.deep.waiting(self.ctl.eng.prefix, n), reading=self.ctl.to_read(n))
        self.checks.setText(checks_html([i for i in items if i[0] in ("problem", "check")] if self.banner else items))        # while taking photos only what is wrong
        self.checks.setToolTip(checks_tip(items))
        if self.view.interactive:                    # pages are turned one by one here: have the next one ready
            photos().soon([self.ctl.page_ref(self.ctl.eng.prefix, k) for k in self.ctl.beside(n)])

    def _draw(self, load=False):
        ref = self.ctl.page_ref(self.ctl.eng.prefix, self.n)
        render_page(self.ctl, self.view, ref, original=self.show_original, focus=self.focus, load=load,
                    extra_boxes=[b["box"] for b in self.extra.get((self.ctl.eng.prefix, self.n), [])],
                    find_boxes=(self.find.boxes(self.ctl.eng.prefix, self.n) if self.find else []) + ([(self.line, True)] if self.line else []),
                    picked=self.picked, words=not self.banner)
        self.after_draw()

    def redraw(self):
        """Redraw the outlines (not the picture)."""
        if self.ctl.page(self.n):
            self._draw(load=False)

    def set_focus(self, i):
        """Outline match i (from the text panel) on the photo."""
        self.focus = i
        if self.ctl.page(self.n) and not self.show_original:
            self._draw(load=False)

    def join(self, text):
        """What is selected in this TextPanel is marked on the photo, and the other way round."""
        text.picked.connect(self._mark)
        self.view.can_pick = True
        self.view.picked.connect(lambda a, b: text.pick_at(a, b, self.ctl.page(self.n)["rotation"]) if self.ctl.page(self.n) and not self.show_original else None)

    def _mark(self, boxes):
        self.picked = boxes
        self.redraw()

    def set_line(self, box):
        """Outline the line being corrected and, where the photo can be zoomed, go to it. None: finished."""
        self.line = box
        if self.ctl.page(self.n) and not self.show_original:
            self._draw(load=False)
            self.view.show_box(rot_box(box, self.ctl.page(self.n)["rotation"]) if box else None)

    def _toggle_original(self, on):
        self.show_original = on
        if self.ctl.page(self.n):
            self._draw(load=True)

    def open_dialog(self):
        if not self.ctl.page(self.n):
            return
        keys = [(self.ctl.eng.prefix, k) for k in sorted(self.ctl.pages)]
        self.main.open_page(keys, keys.index((self.ctl.eng.prefix, self.n)), follow=True)


# ---------------------------------------------------------------- the pop-up viewer
class PageDialog(QDialog):
    """A page big, with its text beside it. Moves through a list of pages (a piece, or search / match results)."""

    def __init__(self, ctl, main):
        super().__init__(main)
        self.ctl, self.main = ctl, main
        self.keys, self.i, self.follow, self.focus, self.line = [], 0, False, -1, None
        self.extra = {}
        self.setWindowTitle("Page")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        top = QHBoxLayout()
        self.prev = QPushButton("Previous")
        self.prev.setIcon(icons.icon("back"))
        self.prev.setToolTip("Previous page (\u2190)")
        self.prev.clicked.connect(lambda: self.step(-1))
        self.next = QPushButton("Next")
        self.next.setIcon(icons.icon("next"))
        self.next.setToolTip("Next page (\u2192)")
        self.next.clicked.connect(lambda: self.step(1))
        self.title = QLabel()
        self.title.setObjectName("panelTitle")
        top.addWidget(self.prev)
        top.addWidget(self.next)
        top.addSpacing(8)
        top.addWidget(self.title)
        top.addStretch()
        top.addWidget(highlight_button(ctl))
        self.area_btn = icon_button("area", PagePanel.AREA_TIP, lambda: self.view.draw_area(self.area_btn.isChecked()))
        self.area_btn.setCheckable(True)
        self.area_btn.setAccessibleName("Read area")
        top.addWidget(self.area_btn)
        ctl.highlight_changed.connect(lambda _s: self.redraw() if self.isVisible() else None)
        self.review_btn = QPushButton("Open in Check photos")
        self.review_btn.setIcon(icons.icon("search"))
        self.review_btn.setToolTip("Fix this page's crop or rotation, keep or retake it")
        self.review_btn.clicked.connect(self._to_review)
        top.addWidget(self.review_btn)
        close = QPushButton("Close")
        for b in (self.prev, self.next, self.review_btn, close):
            small(b, 10)
        close.clicked.connect(self.close)
        top.addWidget(close)
        lay.addLayout(top)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(10)
        left = QFrame()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.view = ImageView("", interactive=True)
        ll.addWidget(self.view, 1)
        self.pills = QVBoxLayout()
        ll.addLayout(self.pills)
        self.checks = QLabel()
        self.checks.setTextFormat(Qt.TextFormat.RichText)
        self.checks.setWordWrap(True)
        ll.addWidget(self.checks)
        hint = QLabel("Click a line, or drag over words, to find them in the text. Scroll or double-click to zoom; then drag to move, Shift and "
                      "drag to select. \u2190 \u2192 change page.")
        hint.setWordWrap(True)
        hint.setObjectName("info")
        ll.addWidget(hint)
        usual = hint.text()
        self.view.area_mode.connect(lambda on: (self.area_btn.setChecked(on), hint.setText(PagePanel.AREA_HINT if on else usual)))
        self.view.area_drawn.connect(lambda box: ctl.ask_area(*self.keys[self.i], box) if self.keys else None)
        split.addWidget(left)
        right = QFrame()
        right.setObjectName("panel")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(10, 8, 10, 8)
        self.find = FindBar(ctl, lambda: self.keys[self.i] if self.keys else (ctl.eng.prefix, 0), scope="page", closes=True)
        self.find.go_to.connect(self._go_to)
        self.find.changed.connect(self._found)
        t = QLabel("Page text")
        t.setObjectName("panelTitle")
        rl.addWidget(t)
        self.text = TextPanel(ctl, stats=True, pills_in=self.pills)
        self.text.set_title(t)
        self.text.add_find(self.find)
        self.text.hit_focused.connect(self._focus)
        self.text.line_shown.connect(self._line)
        self.picked = []                          # the boxes of the words selected in the text
        self.text.picked.connect(self._mark)
        self.view.can_pick = True
        self.view.picked.connect(lambda a, b: self.text.pick_at(a, b, self.ctl.page_ref(*self.keys[self.i])["rotation"]) if self.keys else None)
        self.finished.connect(lambda _r: self.text.flush())
        self.notes = NotesPanel(ctl, self.view)
        self.tabs = text_and_notes(self.text, self.notes, (self.text.edit_button("Correct"), self.text.copy_button(), small_button(
            "cite", "", "Copy a citation for this page, ready to paste (Ctrl+Shift+C)", self.cite), small_button(
                "findings", "Add to findings", "Write down what you found on this page, about a person, a place or anything else.<br>"
                "Select words in the text first to quote them.", lambda: main.add_finding(self.keys[self.i], self.text.selected_word()) if self.keys else None)))
        rl.addWidget(self.tabs, 1)
        self.find.asked.connect(lambda: self.tabs.setCurrentIndex(0))
        split.addWidget(right)
        split.setSizes([700, 420])
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        lay.addWidget(split, 1)
        for seq, d in (("Left", -1), ("Right", 1)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(lambda d=d: self.step(d))
        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(self.find.focus)
        QShortcut(QKeySequence("H"), self).activated.connect(ctl.cycle_highlight)
        QShortcut(QKeySequence("I"), self).activated.connect(self.notes.start_item)
        QShortcut(QKeySequence("Ctrl+Shift+C"), self).activated.connect(self.cite)
        ctl.page_updated.connect(self._updated)
        ctl.text_changed.connect(lambda prefix, n: self._show(self.focus, keep_zoom=True) if self.isVisible() and self.keys and prefix != ctl.eng.prefix
                                 and self.keys[self.i] == (prefix, n) else None)      # a page of another piece
        ctl.pages_changed.connect(lambda: self._show(self.focus, keep_zoom=True) if self.isVisible() and self.keys else None)
        self.resize(1200, 820)

    def open(self, keys, index, focus=-1, follow=False, extra=None):
        self.keys, self.i, self.follow, self.extra = list(keys), max(0, min(index, len(keys) - 1)), follow, extra or {}
        self.find.set_scope("page")
        self._show(focus)
        self.show()
        self.raise_()
        self.activateWindow()

    def step(self, d):
        if not self.keys:
            return
        i = max(0, min(len(self.keys) - 1, self.i + d))
        if i != self.i:
            self.i = i
            self._show()

    def _show(self, focus=-1, keep_zoom=False):
        prefix, n = self.keys[self.i]
        self.focus = focus
        if not keep_zoom:                            # another page
            self.view.draw_area(False)
        ref = self.ctl.page_ref(prefix, n)
        many = len(self.keys) > 1
        piece = f"{prefix} \u00b7 " if prefix != self.ctl.eng.prefix else ""
        self.title.setText(f"{piece}Page {n}" + (f"   ({self.i + 1} of {len(self.keys)})" if many else ""))
        self.setWindowTitle(f"{prefix} \u2014 page {n}")
        self.prev.setEnabled(self.i > 0)
        self.next.setEnabled(self.i < len(self.keys) - 1)
        self.review_btn.setEnabled(prefix == self.ctl.eng.prefix and ref["state"] is not None)
        render_page(self.ctl, self.view, ref, focus=focus, keep_zoom=keep_zoom,
                    extra_boxes=[b["box"] for b in self.extra.get((prefix, n), [])])
        items = page_checks(self.ctl.cfg, ref["state"], self.ctl.hub.get(prefix, n), with_text=False,
                            deep_wait=self.ctl.deep.waiting(prefix, n))
        self.checks.setText(checks_html(items))
        self.checks.setToolTip(checks_tip(items))
        self.text.show(prefix, n)
        if focus >= 0:
            self.text.focus_hit(focus)
        self.find.page_changed()
        self._found()
        self.notes.show_page(prefix, n)
        photos().soon([self.ctl.page_ref(*self.keys[k]) for k in (self.i + 1, self.i - 1) if 0 <= k < len(self.keys)])
        if self.follow and prefix == self.ctl.eng.prefix and ref["state"] is not None and self.ctl.sel != n:
            self.ctl.select(n)

    def redraw(self):
        if self.keys:
            prefix, n = self.keys[self.i]
            render_page(self.ctl, self.view, self.ctl.page_ref(prefix, n), focus=self.focus, load=False,
                        extra_boxes=[b["box"] for b in self.extra.get((prefix, n), [])],
                        find_boxes=self.find.boxes(prefix, n) + ([(self.line, True)] if self.line else []),
                        picked=self.picked)

    def _mark(self, boxes):
        self.picked = boxes
        self.redraw()

    def _found(self):
        if self.keys:
            self.redraw()
            self.text.set_search(self.find.spans(*self.keys[self.i]))

    def _go_to(self, n):
        """The search moved to another page of the same piece."""
        prefix = self.keys[self.i][0]
        if (prefix, n) not in self.keys:
            self.keys = sorted(set(self.keys) | {(prefix, n)})
        self.i = self.keys.index((prefix, n))
        self._show()

    def cite(self):
        """Copy a citation for the page shown."""
        if self.keys:
            prefix, n = self.keys[self.i]
            text = self.ctl.citation_for([n], prefix)
            QApplication.clipboard().setText(text)
            QToolTip.showText(self.mapToGlobal(self.rect().center()), f"Copied: {text}", self)

    def _line(self, box):
        """The line being corrected: outlined, and the photo goes to it."""
        self.line = box
        self.redraw()
        self.view.show_box(rot_box(box, self.ctl.page_ref(*self.keys[self.i])["rotation"]) if box else None)

    def closeEvent(self, e):
        self.text.flush()
        self.notes.flush()
        super().closeEvent(e)

    def _focus(self, i):
        self.focus = i
        self.redraw()

    def _updated(self, n):
        if self.isVisible() and self.keys and self.keys[self.i] == (self.ctl.eng.prefix, n):
            self._show(self.focus, keep_zoom=True)

    def _to_review(self):
        prefix, n = self.keys[self.i]
        self.ctl.select(n)
        self.main.open_review()
        self.close()
