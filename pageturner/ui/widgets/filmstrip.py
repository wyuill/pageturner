"""Strip (or grid) of page thumbnails. Virtualised, so hundreds of pages stay quick; thumbnails are loaded
off the GUI thread and cached in memory."""
import html

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, QRect, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QInputDialog, QListView, QMenu, QStyle, QStyledItemDelegate

from pageturner.ui import theme
from pageturner.ui.widgets.image_view import load_image
from pageturner.ui.widgets.notes_panel import ask_item, split_tags

PAGE_ROLE = Qt.ItemDataRole.UserRole + 1
FLAGGED = ("problem", "check", "maybe")      # tiles drawn in their level's colour


class _Emitter(QObject):
    done = Signal(str, object)


class _Load(QRunnable):
    def __init__(self, key, path, rot, emitter):
        super().__init__()
        self.key, self.path, self.rot, self.em = key, path, rot, emitter

    def run(self):
        img = load_image(self.path, self.rot, max_side=220)
        self.em.done.emit(self.key, img)


class ThumbCache(QObject):
    ready = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cache, self.pending = {}, set()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.asked = 0
        self.em = _Emitter()
        self.em.done.connect(self._done)

    @staticmethod
    def key(p):
        return f"{p['path']}|{p.get('mtime', 0)}|{p.get('rotation', 'none')}"

    def get(self, p):
        k = self.key(p)
        if k in self.cache:
            return self.cache[k]
        if k not in self.pending:
            self.pending.add(k)
            self.asked += 1                      # the latest asked for first: it is what is on the screen now
            self.pool.start(_Load(k, p["path"], p.get("rotation", "none"), self.em), self.asked)
        return None

    def _done(self, k, img):
        self.pending.discard(k)
        self.cache[k] = QPixmap.fromImage(img) if img is not None and not img.isNull() else QPixmap()
        if len(self.cache) > 600:
            for old in list(self.cache)[:200]:
                self.cache.pop(old, None)
        self.ready.emit(k)


class PageModel(QAbstractListModel):
    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl, self.rows, self.filter = ctl, [], None
        self.tag, self.item = "", ""             # also only pages with this tag / in the item starting at this uid

    def set_filter(self, f):
        self.filter = f
        self.reset()

    def set_tag(self, tag):
        self.tag = tag or ""
        self.reset()

    def set_item(self, start_uid):
        self.item = start_uid or ""
        self.reset()

    def _visible(self, n):
        if self.tag and self.tag not in self.ctl.entry(n)["tags"]:
            return False
        if self.item and not any(i["start_uid"] == self.item and n in ns for i, ns in self.ctl.item_ranges()):
            return False
        if not self.filter:
            return True
        p = self.ctl.pages[n]
        lv = self.ctl.tile_level(p)
        return {"problem": lv == "problem", "check": lv == "check", "maybe": lv == "maybe", "unread": self.ctl.unread(p),
                "hit": p["ocr_status"] in ("HIT", "MAYBE")}.get(self.filter, True)

    def reset(self):
        self.beginResetModel()
        self.rows = [n for n in sorted(self.ctl.pages) if self._visible(n)]
        self.endResetModel()

    def update_page(self, n):
        if n in self.rows and n in self.ctl.pages and self._visible(n):
            i = self.index(self.rows.index(n))
            self.dataChanged.emit(i, i)
        else:
            self.reset()

    def update_all(self):
        """Many pages changed: draw them again, keeping the place in the list if the same ones are listed."""
        if self.rows and self.rows == [n for n in sorted(self.ctl.pages) if self._visible(n)]:
            self.dataChanged.emit(self.index(0), self.index(len(self.rows) - 1))
        else:
            self.reset()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, idx, role=Qt.ItemDataRole.DisplayRole):
        if not idx.isValid() or idx.row() >= len(self.rows):
            return None
        n = self.rows[idx.row()]
        p = self.ctl.pages.get(n)
        if role == PAGE_ROLE:
            return p
        if role == Qt.ItemDataRole.ToolTipRole and p:
            lv = self.ctl.tile_level(p)
            tip = f"<b>Page {n}</b><br>"
            if lv == "maybe":
                tip += "? Possible word-list match \u2014 worth a look, nothing to fix"
            elif lv in ("problem", "check"):
                tip += f"{theme.LEVELS[lv][2]} {html.escape(p['advice'] or 'Needs checking')}"
                if p["notes"]:
                    tip += f"<br><span style='color:{theme.MUTED}'>{html.escape(p['notes'])}</span>"
            else:
                tip += "\u2713 Saved"
            if p["summary"]:
                tip += f"<br>\u2605 {html.escape(p['summary'])}"
            item, e = self.ctl.item_of(n), self.ctl.entry(n)
            if item:
                tip += f"<br>Item: {html.escape(item['title'])}"
            if e["tags"]:
                tip += f"<br>Tags: {html.escape(', '.join(e['tags']))}"
            if e["note"].strip():
                tip += f"<br>Note: {html.escape(e['note'].strip()[:200])}"
            if p.get("suggest"):
                tip += "<br>Looks like a cover"
            return tip + "<br><i>Click to view · right-click for more</i>"
        return None


class TileDelegate(QStyledItemDelegate):
    def __init__(self, ctl, cache, size, parent=None):
        super().__init__(parent)
        self.ctl, self.cache, self.size = ctl, cache, size

    def sizeHint(self, opt, idx):
        return self.size

    def paint(self, p, opt, idx):
        page = idx.data(PAGE_ROLE)
        if not page:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = opt.rect.adjusted(4, 4, -4, -4)
        lv = self.ctl.tile_level(page)
        flagged = lv in FLAGGED
        sel = bool(opt.state & QStyle.StateFlag.State_Selected) or page["n"] == self.ctl.sel
        col = QColor(theme.level_color(lv)) if flagged else QColor(theme.GOLD if sel else theme.BORDER)
        img_r = QRect(r.left(), r.top(), r.width(), r.height() - 22)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.LEVELS[lv][1]) if flagged else QColor(theme.VIEW_BG))
        p.drawRoundedRect(img_r, theme.RADIUS, theme.RADIUS)
        pm = self.cache.get(page)
        if pm is not None and not pm.isNull():
            s = pm.scaled(img_r.size() - QSize(10, 10), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            p.drawPixmap(img_r.center().x() - s.width() // 2, img_r.center().y() - s.height() // 2, s)
        elif pm is None:                         # its picture is on the way: a blank sheet and a loading bar
            h = img_r.height() - 18
            sheet = QRect(img_r.center().x() - int(h * 0.36), img_r.top() + 9, int(h * 0.72), h)
            p.setPen(QPen(QColor(theme.BORDER), 1))
            p.setBrush(QColor(theme.PANEL))
            p.drawRect(sheet)
            bar = QRect(sheet.left() + 8, sheet.center().y() - 2, sheet.width() - 16, 5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.BTN_HI))
            p.drawRect(bar)
            p.setBrush(QColor(theme.GOLD_DK))
            p.drawRect(QRect(bar.left(), bar.top(), bar.width() // 3, bar.height()))
        # the reason, in a bar of the level's colour across the bottom of the picture (always readable, never cut short
        # by the page number underneath)
        reason = self.ctl.tile_reason(page)
        if reason:
            bar = QRect(img_r.left(), img_r.bottom() - 21, img_r.width(), 22)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.level_color(lv)))
            p.drawRect(bar)
            f = QFont(opt.font)
            f.setBold(True)
            f.setPointSize(9)
            p.setFont(f)
            p.setPen(QColor(theme.on(lv)))
            p.drawText(bar.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignCenter,
                       f"{theme.LEVELS[lv][2]}  {reason}")
        elif page["approved"] and page["codes"]:
            b = QRect(img_r.right() - 26, img_r.top() + 4, 22, 22)       # kept despite a warning: small tick
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.level_color("ok")))
            p.drawEllipse(b)
            p.setPen(QColor(theme.on("ok")))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, theme.LEVELS["ok"][2])
        if self.ctl.has_notes(page["n"]):          # pencil: this page has a note or pins
            b = QRect(img_r.left() + 4, img_r.top() + 4, 22, 22)
            p.setPen(QPen(QColor("#0b0c0c"), 1))
            p.setBrush(QColor("#ffdd00"))
            p.drawEllipse(b)
            p.setPen(QColor("#0b0c0c"))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, "\u270e")
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col, 3 if (sel or flagged) else 1))
        p.drawRoundedRect(img_r, theme.RADIUS, theme.RADIUS)
        f = QFont(opt.font)
        f.setPointSize(9)
        f.setBold(sel)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT if sel else theme.MUTED))
        caption, item = self.ctl.tile_caption(page), self.ctl.item_at(page["n"])
        if item:                                    # the first page of an item carries its title
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(theme.TEXT))
            caption = f"{page['n']} \u25b8 {item['title']}"
        elif page.get("suggest"):
            caption += " \u00b7 cover?"
        p.drawText(QRect(r.left(), r.bottom() - 20, r.width(), 20), Qt.AlignmentFlag.AlignCenter,
                   p.fontMetrics().elidedText(caption, Qt.TextElideMode.ElideRight, r.width()))
        p.restore()


class Filmstrip(QListView):
    page_clicked = Signal(object)

    def __init__(self, ctl, cache, grid=False, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.model_ = PageModel(ctl, self)
        self.setModel(self.model_)
        size = QSize(150, 150) if grid else QSize(132, 120)
        self.setItemDelegate(TileDelegate(ctl, cache, size, self))
        self.setUniformItemSizes(True)
        self.setViewMode(QListView.ViewMode.IconMode if grid else QListView.ViewMode.ListMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(grid)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setMovement(QListView.Movement.Static)
        self.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setSelectionMode(QListView.SelectionMode.ExtendedSelection if grid else     # Ctrl / Shift + click
                              QListView.SelectionMode.SingleSelection)
        self.setMouseTracking(True)
        self.shown = 0                            # the page last scrolled to
        self.own_drag = not grid                  # see touch_scroll.py
        self._from = None                         # [mouse x, scroll position, dragging yet] while the button is down on the strip
        if not grid:
            self.setFixedHeight(size.height() + 16)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QListView { background: transparent; border: none; }")
        cache.ready.connect(lambda _k: self.viewport().update())
        self.clicked.connect(lambda i: self.page_clicked.emit(self.model_.rows[i.row()]))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        ctl.pages_reset.connect(self._reset)
        ctl.pages_changed.connect(self.model_.update_all)
        ctl.page_updated.connect(self._updated)
        ctl.page_removed.connect(lambda _n: self.model_.reset())
        ctl.selected.connect(self._show)
        ctl.notes_changed.connect(self._notes_changed)

    def paintEvent(self, e):
        super().paintEvent(e)
        if not self.model_.rows:
            from PySide6.QtGui import QPainter
            p = QPainter(self.viewport())
            p.setPen(QColor(theme.MUTED))
            msg = "Saved pages appear here" if not self.model_.filter else "No pages match"
            p.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, msg)

    def wheelEvent(self, e):
        if not self.isWrapping():                 # horizontal strip: the mouse wheel scrolls sideways
            sb = self.horizontalScrollBar()
            d = e.pixelDelta() if not e.pixelDelta().isNull() else e.angleDelta()       # touchpads swipe sideways too
            sb.setValue(sb.value() - (d.x() if abs(d.x()) > abs(d.y()) else d.y()))
            e.accept()
            return
        super().wheelEvent(e)

    # the strip can also be dragged along with the mouse or a finger
    def mousePressEvent(self, e):
        self._from = [e.position().x(), self.horizontalScrollBar().value(), False] \
            if e.button() == Qt.MouseButton.LeftButton and not self.isWrapping() else None
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._from and e.buttons() & Qt.MouseButton.LeftButton:
            moved = e.position().x() - self._from[0]
            if self._from[2] or abs(moved) > 10:
                self._from[2] = True
                self.horizontalScrollBar().setValue(int(self._from[1] - moved))
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        dragged = bool(self._from and self._from[2])
        self._from = None
        if dragged:                               # a drag is not a click on the page under it
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def _reset(self):
        self.shown = 0
        self.model_.reset()

    def _notes_changed(self, _n):
        if self.model_.tag or self.model_.item:
            self.model_.reset()
        else:
            self.viewport().update()

    def selected_pages(self):
        return sorted(self.model_.rows[i.row()] for i in self.selectionModel().selectedIndexes())

    def keep_selected(self):
        self.ctl.keep_many(self.selected_pages())

    def tag_selected(self):
        pages = self.selected_pages()
        if not pages:
            return
        tags = self.ctl.all_tags()
        text, ok = QInputDialog.getItem(self, "Tag pages", f"Tag for {len(pages)} page(s):", tags, 0, True)
        if ok and text.strip():
            self.ctl.tag_pages(pages, split_tags(text))

    def _updated(self, n):
        new = n not in self.model_.rows
        self.model_.update_page(n)
        if new:
            self._show(n)

    def _show(self, n):
        if n in self.model_.rows and n != self.shown:        # not each time the same page changes: you may have scrolled away
            self.shown = n
            self.scrollTo(self.model_.index(self.model_.rows.index(n)), QListView.ScrollHint.PositionAtCenter)
        self.viewport().update()

    def _menu(self, pos):
        i = self.indexAt(pos)
        if not i.isValid():
            return
        n = self.model_.rows[i.row()]
        many = self.selected_pages()
        m = QMenu(self)
        from pageturner.ui import icons
        from pageturner.ui.split_dialog import split
        if len(many) > 1 and n in many:
            m.addAction(icons.icon("keep"), f"Keep all {len(many)} selected", self.keep_selected)
            m.addAction(f"Tag {len(many)} selected\u2026", self.tag_selected)
            m.exec(self.viewport().mapToGlobal(pos))
            return
        self.ctl.select(n)
        m.addAction(icons.icon("retake"), "Retake this page", lambda: self.ctl.retake(n))
        m.addAction(icons.icon("keep"), "Keep as it is", lambda: self.ctl.keep(n))
        m.addAction(icons.icon("rotate"), "Rotate 90\u00b0", lambda: self.ctl.rotate(n))
        m.addAction(icons.icon("sync"), "Find the edges again", lambda: self.ctl.recrop(n))
        m.addAction(icons.icon("expand"), "Crop to the whole open file", lambda: self.ctl.recrop(n, whole_file=True))
        m.addAction(icons.icon("photo"), "Use the whole photo (no crop)", lambda: self.ctl.recrop(n, crop=False))
        if self.ctl.can_split(n):
            m.addAction(icons.icon("page_tb"), "Split into two pages\u2026", lambda: split(self.ctl, n, self))
        if self.ctl.can_join(n):
            m.addAction(icons.icon("page1"), "Make it one page again", lambda: self.ctl.join_page(n))
        m.addAction(icons.icon("text"), "Read the text again", lambda: self.ctl.reread(n))
        m.addSeparator()
        m.addAction("Rename item\u2026" if self.ctl.item_at(n) else "Start item here\u2026",
                    lambda: ask_item(self.ctl, n, self))
        if self.ctl.item_at(n):
            m.addAction("Remove item", lambda: self.ctl.remove_item(n))
        m.addSeparator()
        m.addAction(icons.icon("delete"), "Discard page", lambda: self.ctl.discard(n))
        m.addAction(icons.icon("folder"), "Open folder", self.ctl.open_folder)
        m.exec(self.viewport().mapToGlobal(pos))
