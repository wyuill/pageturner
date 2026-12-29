"""The network picture: names and documents as shapes, joined by lines. Drag to move, scroll to zoom, click to choose."""
import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QGraphicsItem, QGraphicsScene, QGraphicsView

from pageturner.ui import theme

SMALL, BIG = 7.0, 30.0           # radius of the least and the most mentioned
THIN, THICK = 1.0, 11.0
MARGIN = (140, 105)              # around the picture, for the labels at its edge


def layout(ids, links, sizes, start=None, steps=160, labels=None, space=(600, 600)):
    """{id: (x, y)}: linked shapes pulled together, all shapes pushed apart (Fruchterman and Reingold's method), then
    spread until no shape or label covers another. labels: {id: (width, height)} and space: (width, height) are in pixels.
    start: positions to begin from, so a small change moves things only a little."""
    n = len(ids)
    if not n:
        return {}
    at = {k: i for i, k in enumerate(ids)}
    start = start or {}
    aspect = min(2.4, max(0.6, space[0] / max(1, space[1])))
    angle = np.arange(n) * 2.399963                          # a sunflower: evenly spread, and the same every time
    pos = np.stack([np.cos(angle), np.sin(angle)], 1) * (60 * np.sqrt(np.arange(n) + 1))[:, None]
    for k, i in at.items():
        if k in start:
            pos[i] = start[k][0] / aspect, start[k][1]
    if n == 1:
        return {ids[0]: (0.0, 0.0)}
    r = np.array([sizes[k] for k in ids])
    a = np.array([at[x] for x, _ in links], int)
    b = np.array([at[y] for _, y in links], int)
    w = np.array(list(links.values()), float)
    w = 0.35 + 0.65 * np.sqrt(w / w.max()) if len(w) else w
    ideal = 95.0
    room = r[:, None] + r[None, :] + 26
    heat = 60.0 if len(start) < n / 2 else 18.0
    for step in range(steps):
        d = pos[:, None] - pos[None]
        dist = np.sqrt((d ** 2).sum(-1)) + 1e-6
        push = ideal ** 2 / dist + np.where(dist < room, (room - dist) * 6, 0)
        np.fill_diagonal(push, 0)
        move = (d / dist[..., None] * push[..., None]).sum(1)
        if len(a):
            e = pos[a] - pos[b]
            long = np.sqrt((e ** 2).sum(-1)) + 1e-6
            pull = (e / long[:, None]) * (w * long ** 2 / ideal)[:, None]
            np.add.at(move, a, -pull)
            np.add.at(move, b, pull)
        move -= pos * 0.9                                    # keep loose parts from drifting away
        size = np.sqrt((move ** 2).sum(-1)) + 1e-6
        pos += move / size[:, None] * np.minimum(size, heat * (1 - step / steps) + 0.5)[:, None]
    pos[:, 0] *= aspect
    wide = np.array([(labels or {}).get(k, (0, 0)) for k in ids], float)
    for _ in range(4):                                       # labels keep their size on the screen, so they need more room the
        across, down = np.ptp(pos, axis=0) + MARGIN          # further out the picture is zoomed to fit
        k = 1 / min(1.6, max(0.6, min(space[0] / across, space[1] / down)))
        _spread(pos, np.maximum(r * 1.25, wide[:, 0] * k / 2) + 5, r * 1.25 + 4, r * 1.25 + (wide[:, 1] + 5) * k)
    pos -= pos.mean(0)
    return {k: (float(pos[i, 0]), float(pos[i, 1])) for k, i in at.items()}


def _spread(pos, half, above, below, rounds=300):
    """Move boxes (half a width to each side, above and below their point) apart, in place, until none overlap."""
    i, j = np.triu_indices(len(pos), 1)
    mid, tall = (below - above) / 2, (above + below) / 2
    for _ in range(rounds):
        dx, dy = pos[i, 0] - pos[j, 0], pos[i, 1] + mid[i] - pos[j, 1] - mid[j]
        ox, oy = half[i] + half[j] - np.abs(dx), tall[i] + tall[j] - np.abs(dy)
        hit = (ox > 0) & (oy > 0)
        if not hit.any():
            return
        side = hit & (ox < oy)
        up = hit & ~side
        for axis, on, gap, d in ((0, side, ox, dx), (1, up, oy, dy)):
            step = np.where(d >= 0, 1, -1) * (gap * 0.3 + 0.5) * on
            np.add.at(pos[:, axis], i, step)
            np.add.at(pos[:, axis], j, -step)


def shape(kind, r):
    """Each kind has its own shape, so colour is never the only sign: person round, place a diamond, organisation square,
    date a triangle, tag a luggage label, document a page."""
    p = QPainterPath()
    if kind == "place":
        s = r * 1.2
        p.addPolygon(QPolygonF([QPointF(0, -s), QPointF(s, 0), QPointF(0, s), QPointF(-s, 0), QPointF(0, -s)]))
    elif kind == "org":
        p.addRoundedRect(QRectF(-r * .9, -r * .9, r * 1.8, r * 1.8), 3, 3)
    elif kind == "date":
        s = r * 1.25
        p.addPolygon(QPolygonF([QPointF(0, -s), QPointF(s, s * .75), QPointF(-s, s * .75), QPointF(0, -s)]))
    elif kind == "tag":
        p.addPolygon(QPolygonF([QPointF(r * x, r * y) for x, y in ((-1.25, 0), (-.5, -.8), (1.15, -.8), (1.15, .8), (-.5, .8), (-1.25, 0))]))
    elif kind == "document":
        p.addRect(QRectF(-r * .75, -r, r * 1.5, r * 2))
    else:
        p.addEllipse(QPointF(0, 0), r, r)
    return p


class _Node(QGraphicsItem):
    def __init__(self, view, id_, node, r):
        super().__init__()
        self.view, self.id, self.node, self.r, self.links = view, id_, node, r, []
        self.path = shape(node["kind"], r)
        self.dim = self.show_label = False
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsMovable | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setZValue(2 if node["kind"] == "document" else 1)
        many = "" if node["count"] == 1 else "s"
        where = "" if node["kind"] == "document" else f"<br>in {node['documents']} document{'' if node['documents'] == 1 else 's'}"
        self.setToolTip(f"<b>{node['label']}</b><br>{node['count']} mention{many}{where}")
        self.font = QFont()
        self.font.setPixelSize(13)
        self.font.setBold(node["kind"] == "document")
        text = node["label"]
        self.text = text if len(text) <= 34 else text[:32].rstrip() + "\u2026"
        fm = QFontMetricsF(self.font)
        self.tw, self.th = fm.horizontalAdvance(self.text), fm.height()

    def boundingRect(self):
        k = 1 / max(self.view.zoom, 0.05)
        w = max(self.r * 1.3 + 4, self.tw * k / 2 + 6 * k)
        return QRectF(-w, -self.r * 1.3 - 4, 2 * w, self.r * 2.6 + 8 + (self.th + 6) * k)

    def shape(self):
        return shape("person", max(self.r, 11 / max(self.view.zoom, 0.05)))       # easy to hit, however small

    def label_rect(self):
        """Where the name is written, in window pixels around the shape's place."""
        return QRectF(-self.tw / 2 - 3, self.r * 1.25 * self.view.zoom + 2, self.tw + 6, self.th)

    def paint(self, p, _o, _w=None):
        p.setOpacity(0.16 if self.dim else 1)
        doc = self.node["kind"] == "document"
        chosen = self.view.chosen == self.id
        fill = theme.PANEL if doc else theme.KIND_C[self.node["kind"]]
        edge = QPen(QColor(theme.TEXT if doc or chosen else theme.VIEW_BG), 3 if chosen else 2)
        edge.setCosmetic(True)
        p.setPen(edge)
        p.setBrush(QBrush(QColor(fill)))
        p.drawPath(self.path)
        if self.show_label:
            p.save()
            p.scale(1 / self.view.zoom, 1 / self.view.zoom)          # names stay the same size at any zoom
            r = self.label_rect()
            back = QColor(theme.VIEW_BG)
            back.setAlpha(205)
            p.fillRect(r, back)
            p.setPen(QColor(theme.TEXT))
            p.setFont(self.font)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text)
            p.restore()

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            for l in self.links:
                l.follow()
        return super().itemChange(change, value)

    def hoverEnterEvent(self, _e):
        self.view.light(self.id)

    def hoverLeaveEvent(self, _e):
        self.view.light(self.view.chosen)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        moved = (e.screenPos() - e.buttonDownScreenPos(Qt.MouseButton.LeftButton)).manhattanLength()
        if moved < 4:
            self.view.choose(self.id)
        else:
            self.view.places[self.id] = (self.x(), self.y())
            self.view.arrange_labels()


class _Link(QGraphicsItem):
    def __init__(self, a, b, count, width):
        super().__init__()
        self.a, self.b, self.width, self.dim, self.lit = a, b, width, False, False
        a.links.append(self)
        b.links.append(self)
        self.setZValue(0)
        self.setToolTip(f"<b>{a.node['label']}</b> \u2013 <b>{b.node['label']}</b><br>{count}")

    def follow(self):
        self.prepareGeometryChange()

    def boundingRect(self):
        return QRectF(self.a.pos(), self.b.pos()).normalized().adjusted(-self.width, -self.width, self.width, self.width)

    def shape(self):
        p = QPainterPath(self.a.pos())
        d = self.b.pos() - self.a.pos()
        long = math.hypot(d.x(), d.y()) or 1
        k = max(self.width / 2, 4)
        o = QPointF(-d.y() / long * k, d.x() / long * k)
        p.addPolygon(QPolygonF([self.a.pos() + o, self.b.pos() + o, self.b.pos() - o, self.a.pos() - o]))
        return p

    def paint(self, p, _o, _w=None):
        name = self.b if self.a.node["kind"] == "document" else self.a
        col = QColor(theme.KIND_C.get(name.node["kind"], theme.MUTED) if self.lit else theme.MUTED)
        col.setAlphaF(0.05 if self.dim else 0.75 if self.lit else 0.32)
        p.setPen(QPen(col, self.width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawLine(self.a.pos(), self.b.pos())


class NetworkView(QGraphicsView):
    picked = Signal(str)             # id of the shape clicked ("" = none)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setBackgroundBrush(QColor(theme.VIEW_BG))
        self.setAccessibleName("Network of names and documents. The Entities tab has the same information as a list.")
        self.items_, self.lines, self.places, self.chosen, self.zoom, self._down = {}, [], {}, "", 1.0, None
        self._fitted = False

    def set_network(self, nodes, links, unit="mentions"):
        """nodes, links: from entities.network()."""
        most = {doc: max((v["count"] for v in nodes.values() if (v["kind"] == "document") == doc), default=1) for doc in (True, False)}
        size = {k: 15 + 13 * math.sqrt(v["count"] / most[True]) if v["kind"] == "document"
                else SMALL + (BIG - SMALL) * math.sqrt(v["count"] / most[False]) for k, v in nodes.items()}
        self.scene().clear()
        self.items_ = {k: _Node(self, k, v, size[k]) for k, v in nodes.items()}
        self.lines = []
        self.places = layout(list(nodes), links, size, {k: p for k, p in self.places.items() if k in nodes},
                             labels={k: (i.tw + 6, i.th) for k, i in self.items_.items()}, space=(self.viewport().width(), self.viewport().height()))
        for k, it in self.items_.items():
            it.setPos(*self.places[k])
            self.scene().addItem(it)
        top = max(links.values(), default=1)
        for (a, b), c in links.items():
            one = c == 1 and unit.endswith("s")
            line = _Link(self.items_[a], self.items_[b], f"{c} {unit[:-1] if one else unit}", THIN + (THICK - THIN) * math.sqrt((c - 1) / max(top - 1, 1)))
            self.lines.append(line)
            self.scene().addItem(line)
        self.scene().setSceneRect(self.scene().itemsBoundingRect().adjusted(-400, -400, 400, 400))
        if self.chosen not in self.items_:
            self.chosen = ""
        self.light(self.chosen)
        self.fit()

    def fit(self):
        if not self.items_:
            return
        xs, ys = [i.x() for i in self.items_.values()], [i.y() for i in self.items_.values()]
        r = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)).adjusted(-MARGIN[0] / 2, -45, MARGIN[0] / 2, MARGIN[1] - 45)
        self.fitInView(r, Qt.AspectRatioMode.KeepAspectRatio)
        self._zoomed(min(self.transform().m11(), 1.6))

    def _zoomed(self, zoom):
        zoom = min(6.0, max(0.08, zoom))
        k = zoom / self.transform().m11()
        self.scale(k, k)
        self.zoom = zoom
        for i in self.items_.values():
            i.prepareGeometryChange()
        self.arrange_labels()

    def arrange_labels(self):
        """Write as many names as fit without covering each other or a shape: documents first, then the most mentioned."""
        near = {self.chosen}
        for l in self.lines:
            if self.chosen in (l.a.id, l.b.id):
                near |= {l.a.id, l.b.id}
        order = sorted(self.items_.values(), key=lambda i: (i.id != self.chosen, i.id not in near, i.node["kind"] != "document", -i.node["count"]))
        shapes = {}
        for i in order:
            s = i.r * self.zoom
            shapes[i.id] = QRectF(i.x() * self.zoom - s, i.y() * self.zoom - s, 2 * s, 2 * s)
        used = []
        for i in order:
            r = i.label_rect().translated(i.x() * self.zoom, i.y() * self.zoom)
            sure = i.id == self.chosen or i.node["kind"] == "document"
            i.show_label = not any(r.intersects(u) for u in used) and (sure or not any(r.intersects(u) for k, u in shapes.items() if k != i.id))
            if i.show_label:
                used.append(r)
        self.viewport().update()

    def light(self, id_):
        """Pick out one shape and what it is joined to; the rest fades."""
        near = {id_}
        for l in self.lines:
            l.lit = bool(id_) and id_ in (l.a.id, l.b.id)
            l.dim = bool(id_) and not l.lit
            if l.lit:
                near |= {l.a.id, l.b.id}
        for k, i in self.items_.items():
            i.dim = bool(id_) and k not in near
        self.viewport().update()

    def choose(self, id_):
        self.chosen = id_ if id_ in self.items_ else ""
        self.light(self.chosen)
        self.arrange_labels()
        self.picked.emit(self.chosen)

    def show_name(self, id_):
        if id_ in self.items_:
            self.centerOn(self.items_[id_])
            self.choose(id_)

    def wheelEvent(self, e):
        self._zoomed(self.zoom * 1.0015 ** e.angleDelta().y())

    def mousePressEvent(self, e):
        self._down = e.position() if self.itemAt(e.position().toPoint()) is None else None
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if self._down is not None and (e.position() - self._down).manhattanLength() < 4:
            self.choose("")                                  # a click on nothing
        self._down = None

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.items_ and not self._fitted:
            self.fit()

    def showEvent(self, e):
        super().showEvent(e)
        self.fit()
        self._fitted = True
