"""A map drawn from the outlines in assets/world.json.gz (Natural Earth, public domain), with a mark for each place of the
findings. Drag to move it, scroll to zoom, click a mark. A town is a dot; an area is a dashed circle as big as the area; a
mark that is not certain is hollow."""
import gzip
import json
import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QToolTip, QWidget

from pageturner.ui import theme
from pageturner.ui.widgets.zooming import Zooming

SEA, LAND, COAST = "#d8e6f1", "#f7f6f2", "#9aa3a8"
R = 6378.137            # km


def project(lat, lon):
    """Web Mercator, the map about 360 units wide, north up."""
    lat = max(-84.0, min(84.0, lat))
    return QPointF(lon, -math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))))


@lru_cache(maxsize=1)
def world():
    """[(name, label point, rank, [outlines])]"""
    with gzip.open(theme.ASSETS / "world.json.gz", "rt", encoding="utf-8") as f:
        countries = json.load(f)
    return [(c["name"], project(c["at"][1], c["at"][0]), c["rank"],
             [QPolygonF([project(r[i + 1], r[i]) for i in range(0, len(r), 2)]) for r in c["rings"]]) for c in countries]


class MapView(Zooming, QWidget):
    picked = Signal(list)            # the keys of the findings at the mark clicked

    own_drag = True

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(90)
        self.setMouseTracking(True)
        self.setAccessibleName("Map of the places in the findings. The Findings tab has the same as a table.")
        self.spots = []              # [(Where, key, words, colour)]
        self.chosen = set()
        self.centre, self.zoom = project(45, 12), 8.0       # pixels per degree
        self._drag, self._moved, self._fit_due = None, False, True
        self._land = None
        self._zoom_setup()

    # ------------------------------------------------------------ what is shown
    def set_spots(self, spots, fit=False):
        self.spots = spots
        if fit or self._fit_due:
            self.fit()
        self.update()

    def choose(self, keys):
        self.chosen = set(keys)
        self.update()

    def fit(self):
        self._fit_due = not self.isVisible() or not self.spots
        if not self.spots:
            return
        boxes = []
        for w, *_ in self.spots:
            p = project(w.lat, w.lon)
            d = math.degrees(w.km / R) / max(0.1, math.cos(math.radians(w.lat)))
            boxes.append(QRectF(p.x() - d, p.y() - d, 2 * d, 2 * d))
        left, right = min(b.left() for b in boxes), max(b.right() for b in boxes)
        top, bottom = min(b.top() for b in boxes), max(b.bottom() for b in boxes)
        self.centre = QPointF((left + right) / 2, (top + bottom) / 2)
        self.zoom = min(120.0, max(1.0, min(self.width() * 0.8 / max(right - left, 0.01), self.height() * 0.8 / max(bottom - top, 0.01))))

    def at(self, p):
        """Where a point of the map is in the window."""
        return QPointF((p.x() - self.centre.x()) * self.zoom + self.width() / 2, (p.y() - self.centre.y()) * self.zoom + self.height() / 2)

    def marks(self):
        """[(window point, radius of the area in pixels, [spots there])]: findings at one place share a mark."""
        here = {}
        for s in self.spots:
            w = s[0]
            here.setdefault((round(w.lat, 3), round(w.lon, 3), round(w.km)), []).append(s)
        out = []
        for (lat, lon, km), group in here.items():
            area = math.degrees(km / R) / max(0.1, math.cos(math.radians(lat))) * self.zoom
            out.append((self.at(project(lat, lon)), area, group))
        return sorted(out, key=lambda m: -m[1])              # small areas and towns on top of big ones

    # ------------------------------------------------------------ drawing
    def paintEvent(self, _e):
        g = QPainter(self)
        g.setRenderHint(QPainter.RenderHint.Antialiasing)
        g.fillRect(self.rect(), QColor(SEA))
        g.save()
        g.translate(self.width() / 2, self.height() / 2)
        g.scale(self.zoom, self.zoom)
        g.translate(-self.centre)
        if self._land is None:
            self._land = QPainterPath()
            for _n, _at, _r, rings in world():
                for ring in rings:
                    self._land.addPolygon(ring)
                    self._land.closeSubpath()
        pen = QPen(QColor(COAST), 1)
        pen.setCosmetic(True)
        g.setPen(pen)
        g.setBrush(QColor(LAND))
        g.drawPath(self._land)
        g.restore()
        font = QFont(self.font())
        font.setPixelSize(12)
        g.setFont(font)
        fm, used = QFontMetricsF(font), []
        marks = self.marks()

        def write(point, text, colour, offset=0):
            r = QRectF(point.x() - fm.horizontalAdvance(text) / 2 - 3, point.y() + offset, fm.horizontalAdvance(text) + 6, fm.height())
            if r.intersects(QRectF(self.rect())) and not any(r.intersects(u) for u in used):
                used.append(r)
                g.setPen(QColor(colour))
                g.drawText(r, Qt.AlignmentFlag.AlignCenter, text)

        for point, area, group in marks:
            w, colour = group[0][0], QColor(group[0][3])
            lit = any(s[1] in self.chosen for s in group)
            if area > 9:
                fill = QColor(colour)
                fill.setAlphaF(0.22 if lit else 0.09)
                g.setBrush(fill)
                g.setPen(QPen(colour, 3 if lit else 1.5, Qt.PenStyle.DashLine))
                g.drawEllipse(point, area, area)
            hollow = bool(w.rough)
            size = 6 + min(6, len(group) - 1) + (3 if lit else 0)
            g.setBrush(QColor("#ffffff") if hollow else colour)
            g.setPen(QPen(colour if hollow else QColor("#ffffff"), 3 if hollow else 2))
            g.drawEllipse(point, size, size)
            if lit:
                g.setBrush(Qt.BrushStyle.NoBrush)
                g.setPen(QPen(QColor(theme.TEXT), 2))
                g.drawEllipse(point, size + 3, size + 3)
        named = set()
        for point, _area, group in sorted(marks, key=lambda m: -len(m[2])):
            name = group[0][0].label.split(",")[0]
            named.add(name)
            write(point, name + (f" ({len(group)})" if len(group) > 1 else ""), theme.TEXT, 11)
        for _name, at, rank, _rings in world():                # country names where there is room
            if _name not in named and rank <= 2 + math.log2(max(1.0, self.zoom / 3)):
                write(self.at(at), _name, "#7a858c")

    # ------------------------------------------------------------ moving about
    def _mark_at(self, pos):
        for point, _area, group in reversed(self.marks()):
            if (point - pos).manhattanLength() < 18:
                return group
        return None

    def zoom_by(self, factor, pos):
        """Keeping what is at pos where it is."""
        middle = QPointF(self.width() / 2, self.height() / 2)
        under = self.centre + (QPointF(pos) - middle) / self.zoom
        self.zoom = min(400.0, max(1.0, self.zoom * factor))
        self.centre = under - (QPointF(pos) - middle) / self.zoom
        self.update()

    def wheelEvent(self, e):
        self.zoom_by(1.0015 ** e.angleDelta().y(), e.position())

    def mouseDoubleClickEvent(self, e):
        self.zoom_by(2.0, e.position())

    def mousePressEvent(self, e):
        self._drag, self._moved = e.position(), False

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            d = e.position() - self._drag
            if self._moved or d.manhattanLength() > 4:
                self._moved, self._drag = True, e.position()
                self.centre -= d / self.zoom
                self.update()
            return
        group = self._mark_at(e.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if group else Qt.CursorShape.OpenHandCursor)
        if group:
            QToolTip.showText(e.globalPosition().toPoint(), "\n".join([group[0][0].label, *(s[2] for s in group[:8])]
                                                                      + ([f"and {len(group) - 8} more"] if len(group) > 8 else [])), self)
        else:
            QToolTip.hideText()

    def mouseReleaseEvent(self, e):
        if self._drag is not None and not self._moved:
            group = self._mark_at(e.position())
            self.picked.emit([s[1] for s in group] if group else [])
        self._drag = None

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place_buttons(8)
        if self._fit_due:
            self.fit()

    def showEvent(self, e):
        super().showEvent(e)
        if self._fit_due:
            self.fit()
