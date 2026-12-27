"""Settings for the current piece only, and "re-detect all pages" with a before-and-after look first."""
import cv2
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout)

from image_checks import imread

IGNORABLE = (("cut", "Page cut off"), ("edge", "Page reaches the edge of the photo"), ("covered", "Hand over the page"),
             ("uneven", "Ragged outline"), ("blurry", "Blurry"), ("duplicate", "Same as the page before"),
             ("not_found", "Edges not found"), ("two_pages", "Looks like two pages in one photo"))
CROPS = (("auto", "Flatten to the page edges (loosely if unsure)"), ("file", "The same, but never down to one sheet of the file"),
         ("rotate", "Straighten only (no perspective change)"),
         ("box", "Loose upright crop only"), ("off", "Keep the whole photo"))


class PieceDialog(QDialog):
    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        s = ctl.piece_settings()
        self.setWindowTitle(f"This piece: {ctl.eng.prefix}")
        lay = QVBoxLayout(self)
        self.loose = QCheckBox("Loose sheets: relaxed outline checks")
        self.loose.setChecked(bool(s["loose_sheets"]))
        self.loose.setToolTip("For bundles of uneven loose paper: no cut-off, edge or ragged-outline warnings. Real "
                              "problems (a hand over the page, a photo that failed) still pause.")
        lay.addWidget(self.loose)
        lay.addWidget(QLabel("Cropping new photos:"))
        self.crop = QComboBox()
        for key, label in CROPS:
            self.crop.addItem(label, key)
        self.crop.setCurrentIndex(max(0, self.crop.findData(s["crop"])))
        lay.addWidget(self.crop)
        lay.addSpacing(8)
        lay.addWidget(QLabel("These warnings are fine for this whole piece:"))
        self.ignore = {}
        for key, label in IGNORABLE:
            cb = QCheckBox(label)
            cb.setChecked(key in s["ignore"])
            self.ignore[key] = cb
            lay.addWidget(cb)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _save(self):
        self.ctl.set_piece_setting("loose_sheets", self.loose.isChecked())
        self.ctl.set_piece_setting("crop", self.crop.currentData())
        self.ctl.set_piece_setting("ignore", [k for k, cb in self.ignore.items() if cb.isChecked()])
        self.accept()


def _words(codes):
    return ", ".join(codes).replace("_", " ") or "no warnings"


def _pixmap(img, side=420):
    s = side / max(img.shape[:2])
    rgb = cv2.cvtColor(cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2RGB)
    q = QImage(rgb.data, rgb.shape[1], rgb.shape[0], 3 * rgb.shape[1], QImage.Format.Format_RGB888)
    return QPixmap.fromImage(q.copy())


class RedetectDialog(QDialog):
    """Look at some pages before and after, then redo the whole piece (which can be undone)."""

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setWindowTitle("Re-detect all pages")
        self.pages = ctl.eng.redetect_candidates(ctl.pages)
        self.i = self.pages.index(ctl.sel) if ctl.sel in self.pages else 0
        lay = QVBoxLayout(self)
        intro = QLabel("Find the page edges again on every photo in this piece. Notes, tags, pins, rotation, picture "
                       "settings, match decisions and hand-set crops are kept. You can undo it afterwards. To do every piece at once, use Bring pages "
                       "up to date, in the same menu."
                       + (" Looking for the one sheet with the writing on it takes several seconds a photo."
                          if ctl.cfg.get("crop_sheet") else " To crop an open file to the one sheet with the writing on it, turn that on "
                          "in Settings first."))
        intro.setWordWrap(True)
        lay.addWidget(intro)
        row = QHBoxLayout()
        self.before, self.after = QLabel(), QLabel()
        self.before_t, self.after_t = QLabel(), QLabel()
        for title, pic in ((self.before_t, self.before), (self.after_t, self.after)):
            col = QVBoxLayout()
            title.setWordWrap(True)
            col.addWidget(title)
            pic.setMinimumSize(420, 420)
            pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col.addWidget(pic)
            row.addLayout(col)
        lay.addLayout(row)
        nav = QHBoxLayout()
        for text, d in (("Previous page", -1), ("Next page", 1)):
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, d=d: self._step(d))
            nav.addWidget(b)
        nav.addStretch()
        go = QPushButton(f"Re-detect {len(self.pages)} photo(s)")
        go.setObjectName("primary")
        go.setEnabled(bool(self.pages))
        go.clicked.connect(lambda: (ctl.redetect_all(), self.accept()))
        nav.addWidget(go)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        nav.addWidget(cancel)
        lay.addLayout(nav)
        self._show()

    def _step(self, d):
        if self.pages:
            self.i = (self.i + d) % len(self.pages)
            self._show()

    def _show(self):
        preview = self.ctl.redetect_preview(self.pages[self.i]) if self.pages else None
        if not preview:
            self.before_t.setText("No pages with an original photo to work from.")
            return
        path, proposed, old, new = preview
        current = imread(path)
        if current is not None:
            self.before.setPixmap(_pixmap(current))
        self.after.setPixmap(_pixmap(proposed))
        self.before_t.setText(f"<b>Page {self.pages[self.i]} now</b><br>{_words(old)}")
        self.after_t.setText(f"<b>After re-detecting</b><br>{_words(new)}")
