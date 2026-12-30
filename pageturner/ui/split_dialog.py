"""Split a page into two by hand: how the pages lie, and where they meet (a line to drag)."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QPushButton, QRadioButton, QVBoxLayout, QWidget

from pageturner import page_detect
from pageturner.image_checks import imread
from pageturner.pages import half
from pageturner.ui.two_pages import second_first, shown_axis
from pageturner.ui.widgets.image_view import load_image


class _Photo(QWidget):
    """The page with the line on it. at: 0-1 of the page as shown."""
    moved = Signal()

    def __init__(self, picture):
        super().__init__()
        self.picture, self.axis, self.at = picture, "tb", .5
        self.setMinimumSize(420, 420)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Where the two pages meet: move the line with the arrow keys")

    def _rect(self):
        s = self.picture.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF((self.width() - s.width()) / 2, (self.height() - s.height()) / 2, s.width(), s.height())

    def paintEvent(self, e):
        p, r = QPainter(self), self._rect()
        p.drawImage(r, self.picture)
        if self.axis == "tb":
            y = r.top() + self.at * r.height()
            a, b, halves = (r.left(), y), (r.right(), y), (QRectF(r.left(), r.top(), r.width(), y - r.top()), QRectF(r.left(), y, r.width(), r.bottom() - y))
        else:
            x = r.left() + self.at * r.width()
            a, b, halves = (x, r.top()), (x, r.bottom()), (QRectF(r.left(), r.top(), x - r.left(), r.height()), QRectF(x, r.top(), r.right() - x, r.height()))
        for width, colour in ((7, "#0b0c0c"), (3, "#ffdd00")):
            p.setPen(QPen(QColor(colour), width))
            p.drawLine(int(a[0]), int(a[1]), int(b[0]), int(b[1]))
        f = p.font()
        f.setPointSize(13)
        f.setBold(True)
        p.setFont(f)
        for name, part in zip(("1", "2"), halves):
            box = QRectF(part.center().x() - 17, part.center().y() - 17, 34, 34)
            p.fillRect(box, QColor("#0b0c0c"))
            p.setPen(QColor("#ffffff"))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, name)

    def _to(self, pos):
        r = self._rect()
        self.set_at((pos.y() - r.top()) / r.height() if self.axis == "tb" else (pos.x() - r.left()) / r.width())

    def set_at(self, at):
        self.at = min(.9, max(.1, at))
        self.update()
        self.moved.emit()

    def mousePressEvent(self, e):
        self._to(e.position())

    def mouseMoveEvent(self, e):
        self._to(e.position())

    def keyPressEvent(self, e):
        d = {Qt.Key.Key_Up: -1, Qt.Key.Key_Left: -1, Qt.Key.Key_Down: 1, Qt.Key.Key_Right: 1}.get(e.key())
        if d is None:
            super().keyPressEvent(e)
        else:
            self.set_at(self.at + d * .005)


class SplitDialog(QDialog):
    def __init__(self, ctl, n, parent=None):
        super().__init__(parent)
        self.ctl, self.n = ctl, n
        p = ctl.page(n)
        self.rot, self.moved = p["rotation"], False
        self.setWindowTitle(f"Split page {n} into two")
        lay = QVBoxLayout(self)
        row = QHBoxLayout()
        self.how = QButtonGroup(self)
        for i, (axis, text) in enumerate((("lr", "Side by side"), ("tb", "One above the other"))):
            b = QRadioButton(text)
            b.setProperty("axis", axis)
            self.how.addButton(b, i)
            row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        hint = QLabel("Drag the line to where the two pages meet. The overlap set on the Take photos screen is kept on both.")
        hint.setObjectName("muted")
        lay.addWidget(hint)
        self.photo = _Photo(load_image(p["path"], self.rot, max_side=1400))
        lay.addWidget(self.photo, 1)
        about = QLabel(f"They become pages {half(n, 1)} and {half(n, 2)}. No other page changes its number."
                       + (" Corrections you made to this page's text stay with the first page." if ctl.notes.text_fixes(ctl.eng.prefix, ctl.uid(n)) else ""))
        about.setWordWrap(True)
        lay.addWidget(about)
        end = QHBoxLayout()
        end.addStretch()
        go = QPushButton("Split")
        go.setObjectName("primary")
        go.clicked.connect(self._go)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        end.addWidget(go)
        end.addWidget(cancel)
        lay.addLayout(end)
        self.resize(760, 780)
        # start with what was noticed, or else what looks likely
        img = imread(p["path"])
        self.folds = {a: page_detect.find_fold(img, a) for a in ("lr", "tb")} if img is not None else {}
        two = p.get("two")
        axis = two["axis"] if two else "tb" if img is not None and img.shape[0] > img.shape[1] else "lr"
        self.how.button(("lr", "tb").index(shown_axis(axis, self.rot))).setChecked(True)
        self.how.idClicked.connect(self._turned)
        self._turned()
        self.photo.moved.connect(lambda: setattr(self, "moved", True))

    def _axis(self):
        """On the photo as saved (the buttons are for the page as shown)."""
        return shown_axis(self.how.checkedButton().property("axis"), self.rot)

    def _turned(self, *_):
        axis = self._axis()
        at, clear = self.folds.get(axis, (.5, 0))
        if clear < page_detect.FOLD_CLEAR or not .2 <= at <= .8:
            at = .5
        self.photo.axis = self.how.checkedButton().property("axis")
        self.photo.set_at(1 - at if second_first(axis, self.rot) else at)
        self.moved = False

    def _go(self):
        axis = self._axis()
        at = 1 - self.photo.at if second_first(axis, self.rot) else self.photo.at
        if self.ctl.split_page(self.n, axis, at, by_hand=self.moved):
            self.accept()


def split(ctl, n, parent):
    if ctl.can_split(n):
        SplitDialog(ctl, n, parent).exec()
