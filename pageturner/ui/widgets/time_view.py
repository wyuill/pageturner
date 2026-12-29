"""A timeline in rows, as a theograph: one row for each tag, subject or place, a mark or bar for each finding.

A bar covers all the days its date can mean, so a year is wide and a day is a dot. It is solid when the date is exact,
paler with a dashed edge when it is rough, and fades away to the left or right for "before" and "after". Findings without a
place are in rows of their own at the bottom. Drag to move, scroll to zoom in time, Shift and scroll for more rows."""
from datetime import date

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from pageturner.ui import theme
from pageturner.ui.widgets.zooming import Zooming

NAMES, AXIS, ROW, MARK = 150, 26, 22, 12          # widths and heights in pixels
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


class TimeView(Zooming, QWidget):
    picked = Signal(list)

    own_drag = True

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(90)
        self.setMouseTracking(True)
        self.setAccessibleName("Timeline of the findings. The Findings tab has the same as a table.")
        self.lanes = []              # [(name, colour, below, [items])], below: of the findings without a place
        self.chosen = set()
        self.first, self.days = date(1940, 1, 1).toordinal(), 2000.0          # the left edge, and how many days are across
        self.down, self._drag, self._moved, self._fit_due = 0, None, False, True
        self.window_ = None          # (first, last) day of the stretch of time looked at; None: all of it
        self._zoom_setup()

    def set_window(self, days):
        self.window_ = days
        if days:                                             # bring its end into view
            at = (days[1] - self.first) / self.days
            if not 0.02 <= at <= 0.98:
                self.first = days[1] - self.days * (0.9 if at > 0.98 else 0.1)
        self.update()

    def set_lanes(self, lanes, fit=False):
        """An item: (first day, last day, rough, key, words, [colours of its tags])."""
        self.lanes = lanes
        if fit or self._fit_due:
            self.fit()
        self.down = min(self.down, self._most_down())
        self.update()

    def choose(self, keys):
        self.chosen = set(keys)
        self.update()

    def fit(self):
        items = [i for lane in self.lanes for i in lane[3]]
        self._fit_due = not items or not self.isVisible()
        if not items:
            return
        a, b = min(i[0] for i in items), max(i[1] for i in items)
        wide = max(b - a + 1, 20)
        self.first, self.days, self.down = (a + b) / 2 - wide * 0.56, wide * 1.12, 0

    # ------------------------------------------------------------ where things are
    def _x(self, day):
        return NAMES + (day - self.first) / self.days * max(1, self.width() - NAMES)

    def _bar(self, item):
        """(left, right) in pixels."""
        a, b = self._x(item[0]), self._x(item[1] + 1)
        if b - a < MARK:
            a, b = (a + b - MARK) / 2, (a + b + MARK) / 2
        return a, b

    def layout_(self):
        """([(rect, item)], [(name, colour, below, top, height)]), with bars that would cover each other on lines of their own."""
        bars, rows, y, was_below = [], [], AXIS - self.down, False
        for name, colour, below, items in self.lanes:
            if below and not was_below:
                y += ROW                                   # room for the words "Without a place"
                was_below = True
            ends, top = [], y
            for item in sorted(items, key=lambda i: (i[0], i[1])):
                a, b = self._bar(item)
                line = next((k for k, end in enumerate(ends) if end + 2 < a), len(ends))
                ends[line:line + 1] = [b]
                bars.append((QRectF(a, top + line * ROW + (ROW - MARK) / 2, b - a, MARK), item))
            height = max(1, len(ends)) * ROW + 4
            rows.append((name, colour, below, top, height))
            y += height
        return bars, rows

    def _most_down(self):
        _bars, rows = self.layout_()
        if not rows:
            return 0
        return max(0, rows[-1][3] + rows[-1][4] + self.down - self.height())

    # ------------------------------------------------------------ drawing
    def _ticks(self):
        """[(day, words)] for the scale: years, months or days, whichever fits."""
        room = max(2, (self.width() - NAMES) // 80)
        a, b = max(1, int(self.first)), min(date.max.toordinal() - 400, int(self.first + self.days))
        if b <= a:
            return []
        x, y = date.fromordinal(a), date.fromordinal(b)
        if self.days / room > 200:
            step = next((s for s in (1, 2, 5, 10, 20, 50, 100, 200, 500) if (y.year - x.year) / s <= room), 1000)
            return [(date(n, 1, 1).toordinal(), str(n)) for n in range(max(1, x.year // step * step), y.year + 1, step)]
        if self.days / room > 12:
            step = next((s for s in (1, 2, 3, 6) if self.days / 30.4 / s <= room), 12)
            out = []
            for k in range(x.year * 12 + (x.month - 1) // step * step, y.year * 12 + y.month, step):
                n, m = divmod(k, 12)
                out.append((date(n, m + 1, 1).toordinal(), f"{MONTHS[m]} {n}"))
            return out
        step = next((s for s in (1, 2, 5, 7, 14) if self.days / s <= room), 14)
        return [(d, f"{date.fromordinal(d).day} {MONTHS[date.fromordinal(d).month - 1]} {date.fromordinal(d).year}") for d in range(a - a % step, b + 1, step) if d >= 1]

    def paintEvent(self, _e):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.fillRect(self.rect(), QColor(theme.PANEL))
        font = QFont(self.font())
        font.setPixelSize(12)
        g.setFont(font)
        fm = QFontMetricsF(font)
        bars, rows = self.layout_()
        ticks = self._ticks()
        g.setClipRect(QRectF(NAMES, AXIS, self.width() - NAMES, self.height() - AXIS))
        g.setPen(QPen(QColor(theme.BTN_HI), 1))
        for day, _words in ticks:
            g.drawLine(QPointF(self._x(day), AXIS), QPointF(self._x(day), self.height()))
        g.setClipRect(QRectF(0, AXIS, self.width(), self.height() - AXIS))
        heading = False
        for name, colour, below, top, height in rows:
            if below and not heading:
                heading = True
                g.setPen(QPen(QColor(theme.MUTED), 2))
                g.drawLine(QPointF(0, top - ROW + 3), QPointF(self.width(), top - ROW + 3))
                g.drawText(QRectF(8, top - ROW + 4, self.width(), ROW - 4), Qt.AlignmentFlag.AlignVCenter, "Without a place (not on the map)")
            g.setPen(QPen(QColor(theme.BTN_HI), 1))
            g.drawLine(QPointF(0, top + height), QPointF(self.width(), top + height))
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(QColor(colour))
            g.drawRect(QRectF(0, top + 3, 4, height - 6))
            g.setPen(QColor(theme.TEXT))
            g.drawText(QRectF(10, top + 2, NAMES - 14, ROW), Qt.AlignmentFlag.AlignVCenter, fm.elidedText(name, Qt.TextElideMode.ElideRight, NAMES - 14))
        g.setClipRect(QRectF(NAMES, AXIS, self.width() - NAMES, self.height() - AXIS))
        for r, item in bars:
            g.setOpacity(1 if not self.window_ or item[0] <= self.window_[1] and item[1] >= self.window_[0] else 0.18)
            self._draw_bar(g, r, item)
        g.setOpacity(1)
        if self.window_:                                     # what is outside the stretch looked at is greyed
            shade = QColor(theme.TEXT)
            shade.setAlphaF(0.07)
            a, b = self._x(self.window_[0]), self._x(self.window_[1] + 1)
            g.fillRect(QRectF(NAMES, AXIS, max(0.0, a - NAMES), self.height()), shade)
            g.fillRect(QRectF(max(b, NAMES), AXIS, self.width(), self.height()), shade)
            g.setPen(QPen(QColor(theme.TEXT), 1.5))
            for x in (a, b):
                g.drawLine(QPointF(x, AXIS), QPointF(x, self.height()))
        most = self._most_down()
        if most:                                             # there are more rows: a mark of where you are among them
            room = self.height() - AXIS
            long = max(30.0, room * room / (room + most))
            g.setPen(Qt.PenStyle.NoPen)
            g.setBrush(QColor(theme.BTN_SHADOW))
            g.drawRoundedRect(QRectF(self.width() - 6, AXIS + (room - long) * self.down / most, 5, long), 2.5, 2.5)
        g.setClipping(False)
        g.fillRect(QRectF(0, 0, self.width(), AXIS), QColor(theme.VIEW_BG))
        g.setClipRect(QRectF(NAMES, 0, self.width() - NAMES, AXIS))
        right = -1e9
        for day, words in ticks:
            x = self._x(day)
            if x > right:
                g.setPen(QColor(theme.MUTED))
                g.drawText(QPointF(x + 3, AXIS - 8), words)
                right = x + fm.horizontalAdvance(words) + 12

    def _draw_bar(self, g, r, item):
        _a, _b, rough, key, _words, colours = item
        colour, lit = QColor(colours[0]), key in self.chosen
        pale = QColor(colour)
        pale.setAlphaF(0.35)
        if rough in ("before", "after"):
            fade, clear = QLinearGradient(r.left(), 0, r.right(), 0), QColor(colour)
            clear.setAlphaF(0.0)
            fade.setColorAt(0, clear if rough == "before" else colour)
            fade.setColorAt(1, colour if rough == "before" else clear)
            g.setBrush(fade)
            g.setPen(Qt.PenStyle.NoPen)
        else:
            g.setBrush(pale if rough else colour)
            g.setPen(QPen(colour, 1.5, Qt.PenStyle.DashLine) if rough else Qt.PenStyle.NoPen)
        g.drawRoundedRect(r, MARK / 2, MARK / 2)
        for i, other in enumerate(colours[1:4]):             # its other tags
            g.setPen(QPen(QColor("#ffffff"), 1))
            g.setBrush(QColor(other))
            g.drawEllipse(QPointF(r.left() + 6 + i * 7, r.bottom()), 3.5, 3.5)
        if lit:
            g.setBrush(Qt.BrushStyle.NoBrush)
            g.setPen(QPen(QColor(theme.TEXT), 2))
            g.drawRoundedRect(r.adjusted(-2.5, -2.5, 2.5, 2.5), MARK / 2 + 2, MARK / 2 + 2)

    # ------------------------------------------------------------ moving about
    def _item_at(self, pos):
        if pos.y() < AXIS or pos.x() < NAMES:
            return None
        return next((i for r, i in reversed(self.layout_()[0]) if r.adjusted(-2, -5, 2, 5).contains(pos)), None)

    def zoom_by(self, factor, pos):
        """In time, keeping the day at pos where it is."""
        share = min(1.0, max(0.0, (pos.x() - NAMES) / max(1, self.width() - NAMES)))
        under = self.first + share * self.days
        self.days = max(7.0, min(365.0 * 800, self.days / factor))
        self.first = under - share * self.days
        self.update()

    def wheelEvent(self, e):
        """Up and down the rows, as in any list, when there are more than fit; with Ctrl, or over the dates, or when they all fit,
        the wheel zooms in time."""
        turn = e.angleDelta().y() or e.angleDelta().x()
        most = self._most_down()
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier or not most or e.position().y() < AXIS:
            self.zoom_by(1.0015 ** turn, e.position())
        else:
            self.down = max(0, min(most, self.down - turn / 2))
            self.update()

    def mousePressEvent(self, e):
        self._drag, self._moved = e.position(), False

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            d = e.position() - self._drag
            if self._moved or d.manhattanLength() > 4:
                self._moved, self._drag = True, e.position()
                self.first -= d.x() / max(1, self.width() - NAMES) * self.days
                self.down = max(0, min(self._most_down(), self.down - d.y()))
                self.update()
            return
        item = self._item_at(e.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if item else Qt.CursorShape.OpenHandCursor)
        if item:
            QToolTip.showText(e.globalPosition().toPoint(), item[4], self)
        else:
            QToolTip.hideText()

    def mouseReleaseEvent(self, e):
        if self._drag is not None and not self._moved:
            item = self._item_at(e.position())
            self.picked.emit([item[3]] if item else [])
        self._drag = None

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_buttons(AXIS + 6)
        if self._fit_due:
            self.fit()

    def showEvent(self, e):
        super().showEvent(e)
        if self._fit_due:
            self.fit()
