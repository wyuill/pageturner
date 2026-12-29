"""A picture viewer with status overlays (coloured frame, tinted cut-off side, 'move the page' arrow),
OCR/search boxes, optional zoom + pan, and a corner-dragging crop editor."""
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QImage, QImageReader, QPainter, QPainterPath, QPen, QPixmap,
                           QPolygonF, QTransform)
from PySide6.QtWidgets import QGraphicsEllipseItem, QGraphicsItem, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView

from pageturner.ui import theme

ROT_DEG = {"none": 0, "cw": 90, "180": 180, "ccw": 270}
MOVE = {"left": "right", "right": "left", "top": "down", "bottom": "up"}


def load_image(path, rotation="none", max_side=None, adjust=None):
    r = QImageReader(str(path))
    r.setAutoTransform(True)
    if max_side:
        sz = r.size()
        if sz.isValid() and max(sz.width(), sz.height()) > max_side:
            sz.scale(max_side, max_side, Qt.AspectRatioMode.KeepAspectRatio)
            r.setScaledSize(sz)
    img = r.read()
    if adjust and not img.isNull():
        img = adjusted(img, adjust)
    deg = ROT_DEG.get(rotation, 0)
    if deg and not img.isNull():
        img = img.transformed(QTransform().rotate(deg), Qt.TransformationMode.SmoothTransformation)
    return img


def adjusted(img, adjust):
    """A copy of a QImage with brightness / contrast / clean-background applied (see adjust.py)."""
    import numpy as np
    from pageturner import adjust as adj
    if adj.is_default(adjust):
        return img
    src = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h, bpl = src.width(), src.height(), src.bytesPerLine()
    arr = np.frombuffer(src.constBits(), np.uint8, bpl * h).reshape(h, bpl)[:, :w * 3].reshape(h, w, 3)
    out = np.ascontiguousarray(adj.apply_rgb(arr, adjust))
    return QImage(out.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()


def upright_size(path):
    """(w, h) of a photo after its EXIF orientation is applied, without decoding it."""
    from PySide6.QtGui import QImageIOHandler
    r = QImageReader(str(path))
    sz = r.size()
    w, h = sz.width(), sz.height()
    if r.transformation() & QImageIOHandler.Transformation.TransformationRotate90:
        w, h = h, w
    return max(w, 1), max(h, 1)


def rot_box(box, rot):
    """An OCR box (fractions of the unrotated page) in the rotated view."""
    x0, y0, x1, y1 = box
    if rot == "cw":
        return 1 - y1, x0, 1 - y0, x1
    if rot == "ccw":
        return y0, 1 - x1, y1, 1 - x0
    if rot == "180":
        return 1 - x1, 1 - y1, 1 - x0, 1 - y0
    return x0, y0, x1, y1


class Handle(QGraphicsEllipseItem):
    def __init__(self, view, r):
        super().__init__(-r, -r, 2 * r, 2 * r)
        self.view = view
        self.setBrush(QBrush(QColor("#ffdd00")))    # high-visibility on any photo
        self.setPen(QPen(QColor("#0b0c0c"), 2))
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setZValue(10)

    def itemChange(self, change, value):
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            r = self.view.pix.boundingRect()
            value = QPointF(min(max(value.x(), 0), r.width()), min(max(value.y(), 0), r.height()))
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self.view.viewport().update()
        return super().itemChange(change, value)


class ImageView(QGraphicsView):
    clicked = Signal()
    pin_added = Signal(float, float)             # fractions of the picture
    pin_moved = Signal(str, float, float)        # id, new position
    pin_clicked = Signal(str)
    area_drawn = Signal(object)                  # (x0, y0, x1, y1): the box drawn after draw_area()
    area_mode = Signal(bool)                     # waiting for a box to be drawn, or not any more
    picked = Signal(object, object)              # with can_pick: a click at (x, y), None; or a drag from (x, y) to (x, y)

    def __init__(self, placeholder="", interactive=True, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.pix = QGraphicsPixmapItem()
        self.pix.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.scene().addItem(self.pix)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.setBackgroundBrush(QColor(theme.VIEW_BG))
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.interactive = interactive
        self.placeholder = placeholder
        self.zoomed = False
        self.boxes = []            # [((x0, y0, x1, y1) fractions, colour, kind)] kind: read/unread/hit/search/wait/pick/focus
        self.quad = None           # [(x, y) fractions] outline, e.g. live page edges
        self.quad_color = theme.LEVELS["ok"][0]
        self.status = None         # (level, label)
        self.caption = ""          # which page it is, in the top left corner
        self.cut = []              # sides to tint, in view orientation
        self.arrow = ""            # "left"/"right"/"up"/"down"
        self.band = None           # ("lr"|"tb", overlap) spread split guide
        self.handles = []
        self.pins = []             # [(id, number, x, y, selected)] x, y as fractions
        self.pin_mode = False      # the next click places a pin
        self._drag = None          # [id, x, y, moved] of the pin being dragged
        self._press = None
        self.can_pick = False      # writing can be selected: click a line or, unless zoomed in (then with Shift), drag over words
        self._pick = None          # where a drag over words began
        self._area = None          # while a box is to be drawn: [] until the mouse is pressed, then [x, y, x, y]

    # ---------------------------------------------------------------- drawing a box
    def draw_area(self, on=True):
        """The next drag draws a box on the picture, also when it is zoomed in (see area_drawn). Esc, or on=False, gives up."""
        on = bool(on) and self.has_image() and not self.handles
        if on == (self._area is not None):
            return
        self._area = [] if on else None
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.ArrowCursor)
        if on:
            self.setFocus()
        elif self.zoomed:                            # the hand to move the picture with
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.viewport().update()
        self.area_mode.emit(on)

    def _corner(self, pos):
        return [min(max(v, 0.0), 1.0) for v in self._fraction(pos)]

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self._area is not None:
            self.draw_area(False)
            e.accept()
            return
        super().keyPressEvent(e)

    # ---------------------------------------------------------------- content
    def has_image(self):
        return not self.pix.pixmap().isNull()

    def set_image(self, img, keep_zoom=False):
        if isinstance(img, QImage):
            pm = QPixmap.fromImage(img)
        elif isinstance(img, QPixmap):
            pm = img
        else:
            pm = QPixmap()
        if not pm.isNull() and pm.cacheKey() == self.pix.pixmap().cacheKey():
            return                                   # already shown: leave the zoom as it is
        same = not pm.isNull() and pm.size() == self.pix.pixmap().size()
        self.pix.setPixmap(pm)
        self.scene().setSceneRect(QRectF(pm.rect()))
        if not (keep_zoom and same and self.zoomed):
            self.fit()
        self.viewport().update()

    def clear(self):
        self.draw_area(False)
        self.cancel_crop()
        self.set_image(None)
        self.boxes, self.quad, self.status, self.cut, self.arrow, self.pins = [], None, None, [], "", []

    def set_overlay(self, boxes=None, quad=None, quad_color=None, status=None, cut=None, arrow=None, band=None):
        self.boxes = boxes or []
        self.quad = quad
        if quad_color:
            self.quad_color = quad_color
        self.status = status
        self.cut = cut or []
        self.arrow = arrow or ""
        self.band = band
        self.viewport().update()

    def fit(self):
        self.resetTransform()
        if self.has_image():
            self.fitInView(self.pix, Qt.AspectRatioMode.KeepAspectRatio)
        self.zoomed = False

    def show_box(self, box):
        """Zoom to a line of writing (as fractions of the picture), with some of what is around it. None: the whole picture."""
        if not (self.interactive and self.has_image()):
            return
        if box is None:
            self.fit()
            return
        r = self.pix.boundingRect()
        w = min(1.0, max(1.15 * (box[2] - box[0]), 0.35))
        x = min(max((box[0] + box[2] - w) / 2, 0.0), 1.0 - w)
        self.zoomed = True
        self.fitInView(QRectF(r.width() * x, r.height() * (box[1] + box[3]) / 2, r.width() * w, 1), Qt.AspectRatioMode.KeepAspectRatio)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if not self.zoomed:
            self.fit()

    # ---------------------------------------------------------------- zoom / pan
    def wheelEvent(self, e):
        if not (self.interactive and self.has_image()):
            return super().wheelEvent(e)
        f = 1.25 if e.angleDelta().y() > 0 else 0.8
        self.scale(f, f)
        if self.transform().m11() <= self._fit_scale() * 1.001:
            self.fit()
        else:
            self.zoomed = True
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)

    def _fit_scale(self):
        r = self.pix.boundingRect()
        if r.isEmpty():
            return 1.0
        return min(self.viewport().width() / r.width(), self.viewport().height() / r.height())

    def mouseDoubleClickEvent(self, e):
        if self._area is not None:
            return
        if self.interactive and not self.handles and not self.pin_mode and not self._pin_at(e.position()):
            if self.zoomed:
                self.fit()
                self.setDragMode(QGraphicsView.DragMode.NoDrag)
            else:
                self.scale(2.5, 2.5)
                self.centerOn(self.mapToScene(e.position().toPoint()))
                self.zoomed = True
                self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        super().mouseDoubleClickEvent(e)

    # ---------------------------------------------------------------- pins
    def set_pins(self, pins):
        self.pins = list(pins)
        self.viewport().update()

    def set_pin_mode(self, on):
        self.pin_mode = bool(on)
        self.viewport().setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.ArrowCursor)

    def _fraction(self, pos):
        r = QRectF(self._img_rect())
        return (pos.x() - r.left()) / max(r.width(), 1), (pos.y() - r.top()) / max(r.height(), 1)

    def _pin_at(self, pos):
        r = QRectF(self._img_rect())
        for pin_id, _k, x, y, _sel in reversed(self.pins):
            if (QPointF(r.left() + x * r.width(), r.top() + y * r.height()) - pos).manhattanLength() <= 18:
                return pin_id
        return None

    def mousePressEvent(self, e):
        if self._area is not None:
            if e.button() == Qt.MouseButton.LeftButton:
                self._area = self._corner(e.position()) * 2
            e.accept()
            return
        self._press = e.position()
        if e.button() == Qt.MouseButton.LeftButton and self.has_image() and not self.handles:
            hit = self._pin_at(e.position())
            if hit:                                  # drag the pin, not the picture
                self._drag = [hit, *self._fraction(e.position()), False]
                self.pin_clicked.emit(hit)
                e.accept()
                return
            if self.can_pick and not self.pin_mode and (not self.zoomed or e.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                self._pick = self._fraction(e.position())
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._area is not None:
            if self._area:
                self._area[2:] = self._corner(e.position())
                self.viewport().update()
            return
        if self._pick:
            if (e.position() - self._press).manhattanLength() >= 5:
                self.picked.emit(self._pick, self._fraction(e.position()))
            return
        if self._drag is None:
            return super().mouseMoveEvent(e)
        if self._drag[3] or (e.position() - self._press).manhattanLength() >= 5:
            x, y = (min(max(v, 0.0), 1.0) for v in self._fraction(e.position()))
            self._drag[1:] = [x, y, True]
            self.pins = [(i, k, x, y, s) if i == self._drag[0] else (i, k, px, py, s) for i, k, px, py, s in self.pins]
            self.viewport().update()

    def mouseReleaseEvent(self, e):
        if self._area is not None:
            if self._area:
                a, b, c, d = self._area
                box, r = (min(a, c), min(b, d), max(a, c), max(b, d)), self._img_rect()
                if (box[2] - box[0]) * r.width() >= 12 and (box[3] - box[1]) * r.height() >= 8:
                    self.draw_area(False)
                    self.area_drawn.emit(box)
                else:                                # a click: still waiting for a box
                    self._area = []
                    self.viewport().update()
            return
        if self._drag is not None:
            pin_id, x, y, moved = self._drag
            self._drag, self._press = None, None
            if moved:
                self.pin_moved.emit(pin_id, x, y)
            return
        if self._pick:
            self._pick = None
        else:
            super().mouseReleaseEvent(e)
        if self.pin_mode and self._press is not None and (e.position() - self._press).manhattanLength() < 5:
            x, y = self._fraction(e.position())      # a drag still pans: only a click places the pin
            self._press = None
            if 0 <= x <= 1 and 0 <= y <= 1:
                self.pin_added.emit(x, y)
            return
        if self._press is not None and (e.position() - self._press).manhattanLength() < 5 and not self.handles:
            if self.can_pick and self.interactive and e.button() == Qt.MouseButton.LeftButton:
                self.picked.emit(self._fraction(e.position()), None)
            self.clicked.emit()
        self._press = None

    # ---------------------------------------------------------------- crop editing
    def start_crop(self, quad=None):
        """Show 4 draggable corners. quad: [(x, y) fractions] or None for the whole picture inset a little."""
        self.cancel_crop()
        if not self.has_image():
            return
        r = self.pix.boundingRect()
        quad = quad or [(0.05, 0.05), (0.95, 0.05), (0.95, 0.95), (0.05, 0.95)]
        for x, y in quad:
            h = Handle(self, 11)
            h.setPos(x * r.width(), y * r.height())
            self.scene().addItem(h)
            self.handles.append(h)
        self.fit()
        self.viewport().update()

    def crop_quad(self):
        """Corner points as fractions of the picture, or None when not editing."""
        if not self.handles:
            return None
        r = self.pix.boundingRect()
        return [(h.pos().x() / r.width(), h.pos().y() / r.height()) for h in self.handles]

    def cancel_crop(self):
        for h in self.handles:
            self.scene().removeItem(h)
        self.handles = []
        self.viewport().update()

    # ---------------------------------------------------------------- painting
    def _img_rect(self):
        return self.mapFromScene(self.pix.boundingRect()).boundingRect()

    def drawForeground(self, p, rect):
        p.save()
        p.resetTransform()
        vr = self.viewport().rect()
        if not self.has_image():
            p.setPen(QColor(theme.MUTED))
            f = QFont(self.font())
            f.setPointSize(12)
            p.setFont(f)
            p.drawText(vr.adjusted(20, 20, -20, -20), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.placeholder)
            p.restore()
            return
        ir = QRectF(self._img_rect())
        W, H = ir.width(), ir.height()
        # spread split guide
        if self.band:
            axis, ov = self.band
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(76, 154, 255, 45))
            if axis == "tb":
                p.drawRect(QRectF(ir.left(), ir.top() + H * (0.5 - ov), W, H * 2 * ov))
            else:
                p.drawRect(QRectF(ir.left() + W * (0.5 - ov), ir.top(), W * 2 * ov, H))
            p.setPen(QPen(QColor(76, 154, 255, 200), 1, Qt.PenStyle.DashLine))
            if axis == "tb":
                p.drawLine(QPointF(ir.left(), ir.top() + H / 2), QPointF(ir.right(), ir.top() + H / 2))
            else:
                p.drawLine(QPointF(ir.left() + W / 2, ir.top()), QPointF(ir.left() + W / 2, ir.bottom()))
        # tint the side(s) that are cut off
        red = QColor(theme.LEVELS["problem"][0])
        for side in self.cut:
            band = 0.14
            r = {"left": QRectF(ir.left(), ir.top(), W * band, H), "right": QRectF(ir.right() - W * band, ir.top(), W * band, H),
                 "top": QRectF(ir.left(), ir.top(), W, H * band), "bottom": QRectF(ir.left(), ir.bottom() - H * band, W, H * band)}[side]
            c = QColor(red)
            c.setAlpha(110)
            p.fillRect(r, c)
            p.setPen(QPen(red, 4))
            edge = {"left": (r.topLeft(), r.bottomLeft()), "right": (r.topRight(), r.bottomRight()),
                    "top": (r.topLeft(), r.topRight()), "bottom": (r.bottomLeft(), r.bottomRight())}[side]
            p.drawLine(*edge)
        # text boxes: read (thin blue) and unread (red, dashed) first, so matches drawn on top stand out
        order = {"read": 0, "unread": 1, "search": 2, "wait": 2, "hit": 3, "pick": 4, "focus": 5}
        for b in sorted(self.boxes, key=lambda b: order.get(b[2] if len(b) > 2 else "hit", 3)):
            (x0, y0, x1, y1), col = b[0], b[1]
            kind = b[2] if len(b) > 2 else "hit"
            r = QRectF(ir.left() + x0 * W, ir.top() + y0 * H, (x1 - x0) * W, (y1 - y0) * H)
            c = QColor(col)
            if kind == "wait":                                    # asked for, and not read yet
                p.setPen(QPen(QColor(255, 255, 255, 220), 4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(r)
                p.setPen(QPen(c, 2, Qt.PenStyle.DashLine))
                p.drawRect(r)
                continue
            if kind in ("read", "unread"):
                fill = QColor(c)
                fill.setAlpha(34 if kind == "read" else 60)
                p.setBrush(fill)
                p.setPen(QPen(c, 1, Qt.PenStyle.SolidLine if kind == "read" else Qt.PenStyle.DashLine))
                p.drawRect(r)
                continue
            if kind == "pick":                                    # as a highlighter pen: lines beside each other stay readable
                fill = QColor(c)
                fill.setAlpha(80)
                p.setBrush(fill)
                p.setPen(QPen(c, 2))
                p.drawRect(r.adjusted(-1, -1, 1, 1))
                continue
            r = r.adjusted(-3, -3, 3, 3)
            fill = QColor(c)
            fill.setAlpha(70)
            if kind == "focus":
                p.setPen(QPen(QColor("#0b0c0c"), 7))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(r.adjusted(-3, -3, 3, 3))
                p.setPen(QPen(c, 4))
                p.drawRect(r.adjusted(-3, -3, 3, 3))
                continue
            p.setPen(QPen(QColor(255, 255, 255, 220), 5))         # white halo: visible on dark and light paper
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r)
            p.setPen(QPen(c, 3))
            p.setBrush(fill)
            p.drawRect(r)
        # the box being drawn
        if self._area:
            a, b, c, d = self._area
            p.setPen(QPen(QColor(255, 255, 255, 220), 4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            r = QRectF(QPointF(ir.left() + a * W, ir.top() + b * H), QPointF(ir.left() + c * W, ir.top() + d * H)).normalized()
            p.drawRect(r)
            fill = QColor(theme.PICK_C)
            fill.setAlpha(45)
            p.setBrush(fill)
            p.setPen(QPen(QColor(theme.PICK_C), 2, Qt.PenStyle.DashLine))
            p.drawRect(r)
        # page outline (live detection)
        if self.quad:
            poly = QPolygonF([QPointF(ir.left() + x * W, ir.top() + y * H) for x, y in self.quad])
            p.setPen(QPen(QColor(self.quad_color), 3))
            c = QColor(self.quad_color)
            c.setAlpha(28)
            p.setBrush(c)
            p.drawPolygon(poly)
        # crop handles outline
        if self.handles:
            poly = QPolygonF([self.mapFromScene(h.pos()).toPointF() for h in self.handles])
            path = QPainterPath()
            path.addRect(QRectF(vr))
            inner = QPainterPath()
            inner.addPolygon(poly)
            inner.closeSubpath()
            p.fillPath(path.subtracted(inner), QColor(0, 0, 0, 120))
            p.setPen(QPen(QColor(theme.GOLD), 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolygon(poly)
        # numbered pins
        for _id, k, x, y, selected in self.pins:
            c = QPointF(ir.left() + x * W, ir.top() + y * H)
            p.setPen(QPen(QColor("#0b0c0c"), 4 if selected else 2))
            p.setBrush(QColor("#ffffff" if selected else "#ffdd00"))
            p.drawEllipse(c, 13 if selected else 11, 13 if selected else 11)
            f = QFont(self.font())
            f.setPointSize(9)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor("#0b0c0c"))
            p.drawText(QRectF(c.x() - 13, c.y() - 13, 26, 26), Qt.AlignmentFlag.AlignCenter, str(k))
        # big "move the page" arrow
        if self.arrow:
            self._draw_arrow(p, ir, self.arrow)
        # which page, status frame + badge
        tag = self._tag(p, 12, self.caption, QColor(11, 12, 12, 190), "white") if self.caption and not self.pix.pixmap().isNull() else 0
        if self.status:
            level, label = self.status
            col = QColor(theme.level_color(level))
            if level in ("problem", "check"):
                p.setPen(QPen(col, 6 if level == "problem" else 4))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(QRectF(vr).adjusted(3, 3, -3, -3))
            if label:
                txt = f"{theme.LEVELS.get(level, theme.LEVELS['idle'])[2]}  {label}"
                self._tag(p, 12 + (tag + 8 if tag else 0), txt, col, theme.on(level))
        p.restore()

    def _tag(self, p, x, txt, colour, ink):
        """Words on a coloured ground at the top of the picture. Returns how wide it is."""
        f = QFont(self.font())
        f.setPointSize(11)
        f.setBold(True)
        p.setFont(f)
        br = QRectF(x, 12, p.fontMetrics().horizontalAdvance(txt) + 24, 32)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(colour))
        p.drawRoundedRect(br, 6, 6)
        p.setPen(QColor(ink))
        p.drawText(br, Qt.AlignmentFlag.AlignCenter, txt)
        return br.width()

    def _draw_arrow(self, p, ir, direction):
        c = ir.center()
        L = min(ir.width(), ir.height()) * 0.28
        vec = {"right": (1, 0), "left": (-1, 0), "down": (0, 1), "up": (0, -1)}[direction]
        perp = (-vec[1], vec[0])
        tip = QPointF(c.x() + vec[0] * L, c.y() + vec[1] * L)
        tail = QPointF(c.x() - vec[0] * L, c.y() - vec[1] * L)
        hw, sw = L * 0.45, L * 0.16
        base = QPointF(tip.x() - vec[0] * L * 0.6, tip.y() - vec[1] * L * 0.6)
        pts = [tail.__class__(tail.x() + perp[0] * sw, tail.y() + perp[1] * sw),
               QPointF(base.x() + perp[0] * sw, base.y() + perp[1] * sw),
               QPointF(base.x() + perp[0] * hw, base.y() + perp[1] * hw), tip,
               QPointF(base.x() - perp[0] * hw, base.y() - perp[1] * hw),
               QPointF(base.x() - perp[0] * sw, base.y() - perp[1] * sw),
               QPointF(tail.x() - perp[0] * sw, tail.y() - perp[1] * sw)]
        p.setPen(QPen(QColor(255, 255, 255, 230), 3))
        p.setBrush(QColor(229, 72, 77, 200))
        p.drawPolygon(QPolygonF(pts))
        f = QFont(self.font())
        f.setPointSize(14)
        f.setBold(True)
        p.setFont(f)
        txt = f"Move the page {direction}"
        tw = p.fontMetrics().horizontalAdvance(txt) + 28
        r = QRectF(c.x() - tw / 2, ir.bottom() - 56, tw, 40)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 20, 22, 220))
        p.drawRoundedRect(r, 8, 8)
        p.setPen(QColor("white"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)
