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
                               QVBoxLayout)

import page_detect as pd
from engine import PROBLEM_TEXT
from ocr import READ_CONF
from results import all_hits
from ui import icons, theme
from ui.widgets.aspect_box import AspectBox
from ui.widgets.common import badge, eta_text, icon_button, info_icon, ordinal, set_status, status_label
from ui.widgets.image_view import ROT_DEG, ImageView, load_image, rot_box, upright_size
from ui.widgets.text_panel import TextPanel, focus_colours

MOVE = {"left": "right", "right": "left", "top": "down", "bottom": "up"}


def min_readable(cfg):
    return float(cfg.get("min_readable", 0.5))


# ---------------------------------------------------------------- why is this page red / amber / green
def page_checks(cfg, p, pg, with_text=True, deep_wait=None):
    """The result of each check on a page, as [(level, short text, longer explanation)]. p: page state (or None
    for pages of another piece), pg: its OCR result (or None), deep_wait: hard areas waiting for the deep read."""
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
        for code in ("spread_cut", "copy_failed", "unreadable", "processing"):
            if code in c:
                bad.append(("problem", PROBLEM_TEXT[code].split(" - ")[0], PROBLEM_TEXT[code]))
        if "legacy" in c:
            bad.append(("problem", "Flagged", p.get("notes") or "Flagged for a retake"))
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
            out.append(("ok", "Edges found", "Page edges found; the page was flattened and cropped.") if p.get("cropped")
                       else ("idle", "Not cropped", "The whole photo was kept."))
        if "blurry" not in c and sh is not None:
            out.append(("ok", f"Sharp ({sh:.0f})", f"Sharpness {sh:.0f}; {need:.0f} or more counts as sharp."))
    if with_text:
        if pg:
            r = pg["ocr"].get("readable")
            if not pg["ocr"].get("rv"):
                out.append(("info", "Re-reading text…", "This page was read before the % read measure was improved; "
                            "it is being read again."))
            elif r is None:
                out.append(("idle", "No text found", "Nothing that looks like writing was found (a blank page?)."))
            else:
                lv = "ok" if r >= min_readable(cfg) else "check"
                if p and p["approved"] and lv == "check":
                    lv = "idle"
                out.append((lv, f"{int(r * 100)}% text read", "Of the areas that look like writing, how much was read "
                            f"confidently. Below {int(min_readable(cfg) * 100)}% is flagged to check. Drawings and ruled "
                            "lines are not counted."))
        elif p and not ("blurry" in p["codes"] and not p["approved"]):
            out.append(("info", "Reading text\u2026" if cfg.get("auto_ocr", True) else "Text not read",
                        "The text of this page has not been read yet."))
    if pg and "deep" in pg:
        k = len(pg["deep"]["chunks"])
        out.append(("ok", f"Deep read ({k})" if k else "Deep read: not needed",
                    f"{k} hard-to-read area(s) were read again by the deep reader, which is better at handwriting. "
                    "Its text is under the page text: check it against the photo." if k else
                    "The fast reader read everything confidently, so nothing needed reading again."))
    elif deep_wait:
        out.append(("idle", f"Deep read waiting ({deep_wait})", f"{deep_wait} hard-to-read area(s) of this page are "
                    "waiting for the deep reader, which works in the background when the fast reader is idle."))
    if pg:
        m = pg["match"]
        dm = pg.get("deep_match") or {}
        if dm.get("status") in ("HIT", "MAYBE"):
            extra = [t for t in dm["summary"].split(", ") if t and t not in m["summary"].split(", ")]
            if extra:
                out.append(("hit" if dm["status"] == "HIT" else "maybe", "Deep read found: " + ", ".join(extra)[:40],
                            "Found only by the deep read: " + ", ".join(extra) + ". Check it against the photo."))
        if m["status"] == "HIT":
            out.append(("hit", "Found: " + m["summary"][:40], "Word-list match: " + m["summary"]))
        elif m["status"] == "MAYBE":
            out.append(("maybe", "Maybe: " + m["summary"][:40], "A weaker or uncertain word-list match: " + m["summary"]))
    return out


def checks_html(items):
    return " ".join(badge(lv, t) for lv, t, _ in items)


def checks_tip(items):
    rows = "".join(f"<tr><td>{badge(lv, t)}</td><td>{html.escape(tip)}</td></tr>" for lv, t, tip in items)
    return f"<b>The checks on this page</b><table cellpadding=3>{rows}</table>"


# ---------------------------------------------------------------- drawing a page
def text_boxes(cfg, pg, rot, focus=-1, areas=True):
    """Overlay boxes for a page's text: read lines (blue), unread text (red), matches (green / amber) and the
    match being looked at (focus yellow)."""
    boxes = []
    if not pg:
        return boxes
    o = pg["ocr"]
    if areas and cfg.get("show_text_areas", True):
        boxes += [(rot_box(l["box"], rot), theme.READ_C, "read") for l in o.get("lines", []) if l["conf"] >= READ_CONF]
        boxes += [(rot_box(b, rot), theme.UNREAD_C, "unread") for b in o.get("unread", [])]
    for i, h in enumerate(all_hits(pg)):
        col = theme.LEVELS["hit"][0] if h["strength"] == "HIT" else theme.LEVELS["maybe"][0]
        boxes.append((rot_box(h["box"], rot), col, "hit"))
        if i == focus:
            boxes.append((rot_box(h["box"], rot), focus_colours()[0], "focus"))
    return boxes


def render_page(ctl, view, ref, original=False, focus=-1, load=True, extra_boxes=(), keep_zoom=False):
    """Draw a saved page (ref from ctl.page_ref) into an ImageView. load=False only redraws the overlays."""
    p = ref["state"]
    pg = ctl.hub.get(ref["prefix"], ref["n"])
    if original and p and p.get("original"):
        if load:
            view.set_image(load_image(p["original"], max_side=2400))
        quad = None
        if p.get("quad"):
            W, H = upright_size(p["original"])
            quad = [(x / W, y / H) for x, y in p["quad"]]
        view.set_overlay(quad=quad, quad_color=theme.GOLD, status=(p["level"], "Original photo"))
        return
    rot = ref["rotation"]
    if load:
        view.set_image(load_image(ref["path"], rot, max_side=2400, adjust=ref.get("adjust")), keep_zoom=keep_zoom)
    boxes = text_boxes(ctl.cfg, pg, rot, focus) + [(rot_box(b, rot), theme.SEARCH_C, "search") for b in extra_boxes]
    if not p:
        view.set_overlay(boxes=boxes)
        return
    lv = ctl.tile_level(p)
    cut_codes = [c[4:] for c in p["codes"] if c.startswith("cut_")] if p["level"] == "problem" else []
    deg = ROT_DEG.get(rot, 0)
    vr = int(ctl.cfg.get("view_rotation", 0))
    arrow = MOVE[pd.rotate_side(cut_codes[0], vr)] if len(cut_codes) == 1 else ""
    label = {"problem": "Retake", "check": "Check", "maybe": "Maybe match"}.get(lv, "")
    view.set_overlay(boxes=boxes, status=(lv, label) if label else None,
                     cut=[pd.rotate_side(s, deg) for s in cut_codes], arrow=arrow)


def page_status(ctl, p):
    """(level, sentence) for the line under a page."""
    lv = ctl.tile_level(p)
    if p["level"] in ("problem", "check"):
        return p["level"], p["advice"]
    if lv == "check":
        return "check", "Hard to read \u2014 check the text, retake if needed"
    if lv == "maybe":
        return "maybe", "Possible word-list match \u2014 have a look"
    if lv == "hit":
        return "hit", "Word-list match on this page"
    if p["approved"] and p["codes"]:
        return "ok", "Kept"
    return "ok", "Saved" + (" \u00b7 flattened and cropped" if p.get("cropped") else "")


# ---------------------------------------------------------------- the panel
class PagePanel(QFrame):
    """The page photo panel. aspect: keep a 4:3 box (Capture); interactive: zoom and pan (Review);
    text_checks: include the % read in the check row (where no text panel shows it)."""
    rotate = Signal()

    def __init__(self, ctl, main, title="Page", tip="", aspect=True, interactive=False, text_checks=False):
        super().__init__()
        self.ctl, self.main = ctl, main
        self.text_checks = text_checks
        self.show_original = False
        self.n, self.focus = 0, -1
        self.extra = {}                  # (prefix, n) -> extra boxes (Search results)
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
        self.areas_btn = icon_button("lines", "Outline the text: <b style='color:%s'>blue</b> = read, <b style='color:%s'>red</b> = "
                                     "could not be read. Word-list matches are always shown in green." % (theme.READ_C, theme.UNREAD_C),
                                     self._toggle_areas, checkable=True)
        self.areas_btn.setChecked(bool(ctl.cfg.get("show_text_areas", True)))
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
        srow.addWidget(self.status)
        self.queue_lbl = QLabel()
        self.queue_lbl.setObjectName("muted")
        self.queue_lbl.setStyleSheet("font-size: 10pt;")
        # takes only the room left over (clipped, full text in the tooltip): it must never push the panel wider
        self.queue_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.queue_lbl.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        srow.addWidget(self.queue_lbl, 1)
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
        ctl.deep_queue.connect(lambda *_: self._queue())     # every second: keep the place in the queue up to date
        self.checks = QLabel()
        self.checks.setTextFormat(Qt.TextFormat.RichText)
        self.checks.setWordWrap(True)
        self.checks.setStyleSheet("font-size: 10pt;")
        self.checks.setMinimumHeight(22)
        lay.addWidget(self.checks)

    def _tip(self):
        return ("<b>The page photo</b>, flattened and cropped to its edges.<br>"
                f"<b style='color:{theme.LEVELS['hit'][0]}'>Green boxes</b> are word-list matches. With the "
                f"\u2261 button on: <b style='color:{theme.READ_C}'>blue</b> = text read, "
                f"<b style='color:{theme.UNREAD_C}'>red</b> = text that could not be read.<br>"
                "The coloured tags underneath say what each check found, so you can see why a page is red or amber.<br>"
                "Click the page (or \u2922) to see it bigger next to its text.")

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
        set_status(self.status, lv, txt)
        self.status.setToolTip(html.escape(p["notes"]) if p["notes"] else "")
        items = page_checks(self.ctl.cfg, p, self.ctl.ocr_page(n), with_text=self.text_checks,
                            deep_wait=self.ctl.deep.waiting(self.ctl.eng.prefix, n))
        self.checks.setText(checks_html(items))
        self.checks.setToolTip(checks_tip(items))

    def _draw(self, load=False):
        ref = self.ctl.page_ref(self.ctl.eng.prefix, self.n)
        render_page(self.ctl, self.view, ref, original=self.show_original, focus=self.focus, load=load,
                    extra_boxes=[b["box"] for b in self.extra.get((self.ctl.eng.prefix, self.n), [])])

    def set_focus(self, i):
        """Outline match i (from the text panel) on the photo."""
        self.focus = i
        if self.ctl.page(self.n) and not self.show_original:
            self._draw(load=False)

    def _toggle_original(self, on):
        self.show_original = on
        if self.ctl.page(self.n):
            self._draw(load=True)

    def _toggle_areas(self, on):
        self.ctl.cfg["show_text_areas"] = bool(on)
        if self.ctl.page(self.n):
            self._draw(load=False)
        if self.main.page_dlg and self.main.page_dlg.isVisible():
            self.main.page_dlg.redraw()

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
        self.keys, self.i, self.follow, self.focus = [], 0, False, -1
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
        self.review_btn = QPushButton("Open in Review")
        self.review_btn.setIcon(icons.icon("search"))
        self.review_btn.setToolTip("Fix this page's crop or rotation, keep or retake it")
        self.review_btn.clicked.connect(self._to_review)
        top.addWidget(self.review_btn)
        close = QPushButton("Close")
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
        self.checks = QLabel()
        self.checks.setTextFormat(Qt.TextFormat.RichText)
        self.checks.setWordWrap(True)
        ll.addWidget(self.checks)
        hint = QLabel("Scroll or double-click to zoom, drag to move. \u2190 \u2192 change page. Esc closes.")
        hint.setObjectName("info")
        ll.addWidget(hint)
        split.addWidget(left)
        right = QFrame()
        right.setObjectName("panel")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(10, 8, 10, 8)
        t = QLabel("Page text")
        t.setObjectName("panelTitle")
        rl.addWidget(t)
        self.text = TextPanel(ctl, stats=True)
        self.text.set_title(t)
        self.text.hit_focused.connect(self._focus)
        rl.addWidget(self.text, 1)
        split.addWidget(right)
        split.setSizes([700, 420])
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        lay.addWidget(split, 1)
        for seq, d in (("Left", -1), ("Right", 1)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(lambda d=d: self.step(d))
        ctl.page_updated.connect(self._updated)
        self.resize(1200, 820)

    def open(self, keys, index, focus=-1, follow=False, extra=None):
        self.keys, self.i, self.follow, self.extra = list(keys), max(0, min(index, len(keys) - 1)), follow, extra or {}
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
        if self.follow and prefix == self.ctl.eng.prefix and ref["state"] is not None and self.ctl.sel != n:
            self.ctl.select(n)

    def redraw(self):
        if self.keys:
            prefix, n = self.keys[self.i]
            render_page(self.ctl, self.view, self.ctl.page_ref(prefix, n), focus=self.focus, load=False,
                        extra_boxes=[b["box"] for b in self.extra.get((prefix, n), [])])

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
