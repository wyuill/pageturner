"""Activity: what happened last (ActivityLine), and the list of everything (ActivityLog), which is only shown if you ask for it.
The list: each event with a coloured icon badge above its time, and a tinted row for anything that matters.
Up to two lines of text show; click an entry to see all of it (and to show the page it names).
Filters: All / Needs check / Text."""
import html
import re
import time

from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (QButtonGroup, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem, QPushButton,
                               QSizePolicy, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from pageturner.pages import page_no
from pageturner.ui import icons, theme
from pageturner.ui.widgets.common import small

LEVEL_ROLE = Qt.ItemDataRole.UserRole
TIME_ROLE = Qt.ItemDataRole.UserRole + 1
PAGE_ROLE = Qt.ItemDataRole.UserRole + 2
OPEN_ROLE = Qt.ItemDataRole.UserRole + 3
PIECE_ROLE = Qt.ItemDataRole.UserRole + 4      # the piece an entry is about
CLOCK = re.compile(r"^(\d\d:\d\d)(:\d\d)?\s+")           # engine messages carry their own time
NUMBERED = re.compile(r"\S*\d\S*")
OTHER_PIECE = re.compile(r"^In (\S+), page (\d+(?:_[12])?)\b")
LINES = 2                     # lines of text shown before an entry is clicked open
GLYPH = {"problem": "error", "check": "warn", "maybe": "", "ok": "done", "hit": "star", "info": "info"}
FALLBACK = {"problem": "\u00d7", "check": "!", "maybe": "?", "ok": "\u2713", "hit": "\u2605", "info": "i"}


def wrap(fm, text, width, max_lines=None):
    """Word-wrap text to width; with max_lines, the last line is cut short with '...' if there is more."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = f"{cur} {w}" if cur else w
        if fm.horizontalAdvance(t) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if max_lines and len(lines) > max_lines:
        rest = " ".join(lines[max_lines - 1:])
        lines = lines[:max_lines - 1] + [fm.elidedText(rest, Qt.TextElideMode.ElideRight, width)]
    return lines or [""]


class RowDelegate(QStyledItemDelegate):
    PAD = 6
    BADGE = 18

    def _side(self, opt):
        """(where the text begins, how high the badge and the time under it are)."""
        fm = QFontMetrics(self._time_font(opt))
        return 9 + fm.horizontalAdvance("00:00") + 9, self.BADGE + fm.height()

    def _text_width(self, opt):
        return opt.rect.width() - self._side(opt)[0] - 8

    @staticmethod
    def _time_font(opt):
        f = QFont(opt.font)
        f.setPointSizeF(9)
        return f

    def _lines(self, opt, idx):
        f = QFont(opt.font)
        f.setBold((idx.data(LEVEL_ROLE) or "info") in ("problem", "hit"))
        fm = QFontMetrics(f)
        width = max(self._text_width(opt), 60)
        return f, fm, wrap(fm, idx.data(Qt.ItemDataRole.DisplayRole) or "", width, None if idx.data(OPEN_ROLE) else LINES)

    def sizeHint(self, opt, idx):
        w = opt.widget.viewport().width() if opt.widget else opt.rect.width()
        opt.rect.setWidth(w)
        _, fm, lines = self._lines(opt, idx)
        return QSize(w, max(self._side(opt)[1], len(lines) * fm.lineSpacing()) + 2 * self.PAD)

    def paint(self, p, opt, idx):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        lv = idx.data(LEVEL_ROLE) or "info"
        r = opt.rect.adjusted(0, 1, 0, -1)
        strong = QColor(theme.level_color(lv) if lv != "info" else theme.BORDER)
        # only what needs a look is tinted; ordinary events are plain rows with a rule between them
        if lv in ("problem", "check", "maybe", "hit"):
            p.fillRect(r, QColor(theme.level_tint(lv)))
            p.fillRect(QRect(r.left(), r.top(), 4, r.height()), strong)
        p.fillRect(QRect(r.left(), r.bottom(), r.width(), 1), QColor(theme.PANEL2))
        if opt.state & QStyle.StateFlag.State_MouseOver:
            hl = QColor(theme.GOLD)
            hl.setAlpha(40)
            p.fillRect(r, hl)
        # badge, and the time under it
        f = self._time_font(opt)
        p.setFont(f)
        p.setPen(QColor(theme.MUTED))
        x, side = self._side(opt)
        tw = QFontMetrics(f).horizontalAdvance("00:00")
        y = r.top() + self.PAD - 1
        p.drawText(QRect(r.left() + 9, y + self.BADGE, tw + 2, side - self.BADGE), Qt.AlignmentFlag.AlignVCenter, idx.data(TIME_ROLE) or "")
        b = QRect(r.left() + 9 + (tw - self.BADGE) // 2, y, self.BADGE, self.BADGE)
        badge = QColor(theme.level_color(lv)) if lv != "info" else QColor(theme.MUTED)
        g = icons.glyph(GLYPH.get(lv, "info"))
        if lv == "info":
            p.setPen(badge)
            bf = QFont(icons.font_family() or opt.font.family())
            bf.setPixelSize(15)
            p.setFont(bf)
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, g or FALLBACK["info"])
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(badge)
            p.drawEllipse(b)
            p.setPen(QColor(theme.on(lv)))
            bf = QFont(icons.font_family() or opt.font.family())
            bf.setPixelSize(12)
            bf.setBold(not g)
            p.setFont(bf)
            # the font glyphs for error/warn/done are outlined circles: use the inner mark only
            mark = {"problem": icons.glyph("cancel"), "check": "!", "ok": icons.glyph("keep"), "hit": icons.glyph("star")}.get(lv) or FALLBACK[lv]
            if mark in ("!", "?"):
                bf = QFont(opt.font)
                bf.setPixelSize(14)
                bf.setBold(True)
                p.setFont(bf)
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, mark)
        # text: up to two lines, all of it once clicked open
        f, fm, lines = self._lines(opt, idx)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        x += r.left()
        lh = fm.lineSpacing()
        y = r.top() + (r.height() - len(lines) * lh) // 2 if len(lines) <= 2 else r.top() + self.PAD - 1
        for ln in lines:
            p.drawText(QRect(x, y, r.right() - x - 4, lh), Qt.AlignmentFlag.AlignVCenter, ln)
            y += lh
        p.restore()


class ActivityLine(QWidget):
    """What happened last, in two lines. A warning that is not about a page (the backup failed, the phone is nearly full) stays until you have
    pressed OK: nothing else on the screen says it."""
    pressed = Signal()

    def __init__(self):
        super().__init__()
        self.last, self.stays = [], []
        self.setObjectName("activity")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMinimumWidth(270)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 8, 4)
        self.says = QLabel()
        self.says.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.says.setCursor(Qt.CursorShape.PointingHandCursor)
        self.says.mouseReleaseEvent = lambda _e: self.pressed.emit()      # to read what does not fit
        self.all = small(QPushButton("All messages"), 10)
        self.all.setCheckable(True)
        self.all.setToolTip("Show or hide the list of everything that has happened")
        self.all.clicked.connect(lambda _on: self.pressed.emit())
        self.ok = small(QPushButton("OK"), 14)
        self.ok.setToolTip("I have seen this. It can still be found under All messages.")
        self.ok.clicked.connect(self.seen)
        side = QVBoxLayout()
        side.setSpacing(4)
        side.addStretch()
        side.addWidget(self.ok)
        side.addWidget(self.all)
        side.addStretch()
        lay.addWidget(self.says, 1)
        lay.addLayout(side)
        self._show()

    def add(self, text, level="info"):
        self.last = [(CLOCK.sub("", text), level), *self.last[:1]]
        self._show()

    def stay(self, text, level):
        text = CLOCK.sub("", text)
        kind = NUMBERED.sub("", text)                    # the same about another page takes its place
        self.stays = [s for s in self.stays if NUMBERED.sub("", s[0]) != kind] + [(text, level)]
        self._show()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._show()

    def seen(self):
        self.stays = self.stays[:-1]                     # then the one before it, if there is one
        self._show()

    def _show(self):
        self.ok.setVisible(bool(self.stays))
        self.ok.setText("OK" if len(self.stays) < 2 else f"OK, next ({len(self.stays) - 1})")
        shown = self.stays[-1:] or self.last
        fm, room = self.says.fontMetrics(), max(self.width() - 60 - max(self.all.sizeHint().width(), self.ok.sizeHint().width() if self.stays else 0), 80)
        out, left = [], LINES
        for i, (text, level) in enumerate(shown):
            if left < 1:
                break
            lines = wrap(fm, text, room, left)
            left -= len(lines)
            colour = theme.level_color(level) if level not in ("info", "idle", "maybe") else theme.MUTED
            mark = theme.LEVELS.get(level, theme.LEVELS["info"])[2]
            out.append(f"<tr><td style='color:{colour}; font-weight:700; padding-right:7px'>{mark}</td>"
                       f"<td style='color:{theme.MUTED if i else theme.TEXT}'>{'<br>'.join(html.escape(x) for x in lines)}</td></tr>")       # the one before it is grey
        self.says.setText("<table cellspacing='0' cellpadding='0'>" + "".join(out) + "</table>")
        self.says.setToolTip(html.escape(shown[0][0]) if shown else "")
        self.setStyleSheet(f"QWidget#activity {{ background: {theme.level_tint(shown[0][1]) if self.stays else theme.PANEL2}; }}")


class ActivityLog(QWidget):
    FILTERS = (("All", None), ("Needs check", ("problem", "check")), ("Text", ("hit", "maybe")))
    page_clicked = Signal(object)
    other_page_clicked = Signal(str, object)      # a page of a piece that is not open

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(4)
        t = QLabel("Activity")
        t.setObjectName("panelTitle")
        t.setToolTip("Everything that has happened, newest at the bottom.<br>Red = needs a retake, amber = worth checking,"
                     "<br>star = a word-list match.<br><b>Click an entry</b> to see all of it and to show the page it names.")
        top.addWidget(t)
        top.addStretch()
        self.group = QButtonGroup(self)
        for i, (label, _) in enumerate(self.FILTERS):
            b = QPushButton(label)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.setToolTip({0: "Show everything", 1: "Only problems and warnings", 2: "Only word-list matches"}[i])
            self.group.addButton(b, i)
            top.addWidget(b)
        self.group.idClicked.connect(self._filter)
        lay.addLayout(top)
        self.list = QListWidget()
        self.list.setItemDelegate(RowDelegate(self.list))
        self.list.setUniformItemSizes(False)
        self.list.setResizeMode(QListView.ResizeMode.Adjust)            # re-wrap when the panel is resized
        self.list.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.list.setWordWrap(True)
        self.list.setMouseTracking(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.list.setStyleSheet("QListWidget { padding: 0; }")
        self.list.itemClicked.connect(self._clicked)
        lay.addWidget(self.list, 1)
        self.allowed = None
        self.open_piece = lambda: ""

    def add(self, text, level="info"):
        stamp = CLOCK.match(text)
        if stamp:
            text = text[stamp.end():]
        it = QListWidgetItem(text)
        it.setData(LEVEL_ROLE, level)
        it.setData(TIME_ROLE, stamp.group(1) if stamp else time.strftime("%H:%M"))
        other = OTHER_PIECE.match(text)
        it.setData(PIECE_ROLE, other.group(1) if other else self.open_piece())       # "Page 5" is of the piece open now
        m = re.search(r"\b[Pp]ages? (\d+(?:_[12])?)\b", text)
        it.setData(PAGE_ROLE, page_no(m.group(1)) if m else 0)
        word = theme.LEVELS.get(level, ("", "", "", ""))[3]
        it.setToolTip(f"<b>{word}</b><br>{html.escape(text)}" if word else html.escape(text))
        self.list.addItem(it)
        it.setHidden(self.allowed is not None and level not in self.allowed)
        while self.list.count() > 500:
            self.list.takeItem(0)
        self.list.scrollToBottom()

    def _clicked(self, it):
        it.setData(OPEN_ROLE, not it.data(OPEN_ROLE))          # open / close the full message
        self.list.scheduleDelayedItemsLayout()
        n = it.data(PAGE_ROLE)
        if n and it.data(PIECE_ROLE) != self.open_piece():         # another piece may have been opened since
            self.other_page_clicked.emit(it.data(PIECE_ROLE), n)
        elif n:
            self.page_clicked.emit(n)

    def _filter(self, i):
        self.allowed = self.FILTERS[i][1]
        for k in range(self.list.count()):
            it = self.list.item(k)
            it.setHidden(self.allowed is not None and it.data(LEVEL_ROLE) not in self.allowed)
        self.list.scrollToBottom()
