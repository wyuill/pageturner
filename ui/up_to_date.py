"""Bringing pages up to date after PageTurner, or the models it uses, changed: which pages were cropped, read or deep read by an
older version, and doing those again. The first class is the controller's part, the second the window for it."""
import shutil

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

import backup
import ocr
import page_detect
import sheets
from engine import keeps_whole
from pages import load_meta, numbers, page_path


class UpToDate:
    """Mixed into Controller."""

    def crop_outdated(self, m):
        """Whether a page would now be cropped by a newer version, or looked at for the one sheet to crop to for the first time."""
        if not m.get("original") or m.get("manual_quad") or keeps_whole(m):
            return False
        return m.get("made", 1) < page_detect.VERSION or bool(
            self.cfg.get("crop_sheet") and not m.get("looked") and not m.get("pages") and not m.get("whole_file") and sheets.installed(self.cfg))

    def text_outdated(self, pg):
        """Whether a page was read by another reader, or another version of it. Pages read before this was noted are not counted."""
        o, now = pg["ocr"], self.cfg.get("ocr_engine", "rapidocr")
        return o["reader"] != ocr.reader_name(now) if o.get("reader") else o.get("engine", now) != now

    def outdated(self, every=False, all_pieces=False):
        """{"crop": [(piece, n)], "text": [(piece, n)], "deep": [(piece, n)]} made by an older version (every: all that can be
        done again)."""
        with self.hub.lock:
            read = [(k, pg) for k, pg in sorted(self.hub.pages.items()) if pg["ocr"].get("rv") and (all_pieces or k[0] == self.eng.prefix)]
        base, crop = self.cfg["base_dir"], {self.eng.prefix: [n for n, p in self.pages.items() if p["old_crop"] or every]}
        for piece in backup.all_pieces(base) if all_pieces else []:
            if piece != self.eng.prefix:
                crop[piece] = [n for n in numbers(base, piece) if every or self.crop_outdated(load_meta(base, piece, n))]
        return {"crop": [(piece, n) for piece, ns in sorted(crop.items()) for n in self.eng.redetect_candidates(ns, piece)],
                "text": [k for k, pg in read if every or self.text_outdated(pg)],
                "deep": [k for k, pg in read if pg.get("deep") and (every and pg["deep"]["chunks"] or self.deep_outdated(pg))] if not self.deep_state() else []}

    def say_if_outdated(self):
        """Once for each piece opened, in the activity list."""
        prefix = self.eng.prefix
        if not prefix or prefix in self.said_outdated:
            return
        crop = sum(p["old_crop"] for p in self.pages.values())
        text = sum(1 for n in self.pages if (pg := self.hub.get(prefix, n)) and pg["ocr"].get("rv") and self.text_outdated(pg))
        if crop or text:
            self.said_outdated.add(prefix)
            what = " and ".join(w for w in (f"{crop} page{'s were' if crop != 1 else ' was'} cropped" if crop else "",
                                            f"{text} page{'s were' if text != 1 else ' was'} read" if text else "") if w)
            self._log(f"{what} by an older version of PageTurner or its models. You can do them again: Review, \u2026 beside Pages, Bring pages up to date.")

    def bring_up_to_date(self, crop=(), text=(), deep=()):
        """Do these pages again (as from outdated()). A page cropped again is read again too, and a page read again is deep read
        again, so they need not be asked for. The present text stays until the new one is there; your corrections are kept."""
        if self._wait_for_redetect():
            return
        base, crop = self.cfg["base_dir"], set(crop)
        need, free = self.crop_room(crop), shutil.disk_usage(base).free
        if crop and need + 1e9 > free:
            self._log(f"Not started: the old pages are kept, which needs {need / 1e9:.1f} GB, and only {free / 1e9:.1f} GB is free. Make room, or do "
                      "it for this piece only.", "problem")
            return
        again = [k for k in text if k not in crop]
        for piece, n in again:
            m, pg = load_meta(base, piece, n), self.hub.get(piece, n)
            if pg:
                self.submit_ocr(piece, n, self.page_ref(piece, n)["path"], force_rot=m.get("rotation") if m.get("rotation_set") else None, force=True)
        for piece, n in deep:
            pg = self.hub.get(piece, n)
            if pg and (piece, n) not in again and (piece, n) not in crop:
                self.deep.submit(piece, n, self.page_ref(piece, n)["path"], pg["ocr"], adjust=load_meta(base, piece, n).get("adjust"),
                                 must=self.maybe_boxes(pg))
        if again:
            self._log(f"Reading {len(again)} page{'s' if len(again) != 1 else ''} again.")
        if crop:
            self.redetect_all({piece: sorted(n for p, n in crop if p == piece) for piece in {p for p, _n in crop}})

    def crop_room(self, crop):
        """How much room (bytes, roughly) cropping these pages again takes: the old pages are kept twice, once to undo it with."""
        paths = [page_path(self.cfg["base_dir"], *k) for k in crop]
        return 2 * sum(p.stat().st_size for p in paths if p.exists())


class UpToDateDialog(QDialog):
    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setWindowTitle("Bring pages up to date")
        self.setMinimumWidth(620)
        lay = QVBoxLayout(self)
        about = QLabel("When PageTurner gets better at cropping, or uses newer models for reading, pages you saved earlier stay as they were. Here you "
                       "can have them done again. Your notes, tags, corrections, match decisions and hand-set corners are kept.")
        about.setWordWrap(True)
        lay.addWidget(about)
        row = QHBoxLayout()
        self.which, self.where = QComboBox(), QComboBox()
        self.which.addItem("Pages done by an older version", False)
        self.which.addItem("Every page", True)
        self.where.addItem(f"In this piece ({ctl.eng.prefix})", False)
        self.where.addItem("In every piece", True)
        for box in (self.which, self.where):
            box.currentIndexChanged.connect(self._count)
            row.addWidget(box, 1)
        lay.addLayout(row)
        self.boxes, self.tips = {}, {}
        for key in ("crop", "text", "deep"):
            self.boxes[key], self.tips[key] = QCheckBox(), QLabel()
            self.boxes[key].toggled.connect(self._ready)
            self.tips[key].setWordWrap(True)
            self.tips[key].setObjectName("muted")
            self.tips[key].setContentsMargins(28, 0, 0, 6)
            lay.addWidget(self.boxes[key])
            lay.addWidget(self.tips[key])
        end = QHBoxLayout()
        end.addStretch()
        self.go = QPushButton("Do these again")
        self.go.setObjectName("primary")
        self.go.clicked.connect(self._go)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        end.addWidget(self.go)
        end.addWidget(cancel)
        lay.addLayout(end)
        self._count()

    def _count(self):
        from ui.widgets.common import eta_text
        ctl, every = self.ctl, self.which.currentData()
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)       # every piece's records are looked at
        try:
            self.todo = ctl.outdated(every, self.where.currentData())
            room = ctl.crop_room(self.todo["crop"]) / 1e9
        finally:
            QApplication.restoreOverrideCursor()
        looks = ctl.cfg.get("crop_sheet") and sheets.installed(ctl.cfg)
        n = {k: len(v) for k, v in self.todo.items()}
        old = "" if every else " by an older version"
        self.boxes["crop"].setText(f"Crop again: {n['crop']} photo{'s' if n['crop'] != 1 else ''}" + (f", cropped{old}" if old else ""))
        self.tips["crop"].setText(f"{eta_text(n['crop'] * ((10 if looks else 2) + ctl.ocr_avg))}, with reading them again; after that "
                                  "the hard parts are deep read again, which takes longer. Until it is done you cannot take photos or open another "
                                  "piece, but you can stop it (click the signs at the top right) and do the rest another time. "
                                  f"The old pages are kept, which takes about {max(room, .1):.1f} GB. You can undo it until you close PageTurner (Undo "
                                  "re-detect, in the same menu). To see the difference first, use Re-detect all pages.")
        self.boxes["text"].setText(f"Read again: {n['text']} page{'s' if n['text'] != 1 else ''}" + (f", read{old}" if old else ""))
        self.tips["text"].setText(f"{eta_text(n['text'] * ctl.ocr_avg)}, in the background. The hard parts are deep read again after that.")
        self.boxes["deep"].setText(f"Only deep read again: {n['deep']} page{'s' if n['deep'] != 1 else ''}" + (f", deep read{old}" if old else ""))
        self.tips["deep"].setText(f"The deep read is not at work now ({ctl.deep_state()})." if ctl.deep_state() else
                                  "Slow: often a minute or more a page, when the computer has nothing else to read. Pages done by an older version "
                                  "are done again by themselves in time; this puts them in the queue now.")
        for k, box in self.boxes.items():
            box.setEnabled(bool(n[k]))
            box.setChecked(bool(n[k]) and not every)
        self._ready()

    def _ready(self):
        self.go.setEnabled(any(b.isChecked() for b in self.boxes.values()))

    def _go(self):
        self.accept()
        self.ctl.bring_up_to_date(**{k: self.todo[k] for k, b in self.boxes.items() if b.isChecked()})
