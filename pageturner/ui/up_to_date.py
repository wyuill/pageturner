"""Bringing pages up to date after PageTurner, or the models it uses, changed: which pages were cropped, read or deep read by an
older version, and doing those again. The first class is the controller's part, the second the window for it."""
import shutil

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from pageturner import backup
from pageturner import ocr
from pageturner import page_detect
from pageturner import sheets
from pageturner.page_rules import cropped_by_hand, keeps_whole
from pageturner.pages import load_meta, numbers, page_path
from pageturner.ui.widgets.switch import Switch

AGAIN = "Crop and read again"


class UpToDate:
    """Mixed into Controller."""

    def crop_outdated(self, m, by_hand=False):
        """Whether a page would now be cropped by a newer version, or looked at for the one sheet to crop to for the first time.
        by_hand: also if you made the crop by hand."""
        if by_hand and cropped_by_hand(m):
            m = {**m, "manual_quad": False, "whole_file": False, "whole": False}
        if not m.get("original") or m.get("manual_quad") or keeps_whole(m):
            return False
        return m.get("made", 1) < page_detect.VERSION or bool(
            self.cfg.get("crop_sheet") and not m.get("looked") and not m.get("pages") and not m.get("whole_file") and sheets.installed(self.cfg))

    def text_outdated(self, pg):
        """Whether a page was read by another reader, or another version of it (pages read before this was noted are not counted), or
        before writing showing through the paper was left out, if it has enough unread areas for that to matter."""
        o, now = pg["ocr"], self.cfg.get("ocr_engine", "rapidocr")
        if "through" not in o and len(o.get("unread", [])) >= ocr.THROUGH_LOOK and o.get("engine", now) == now == "rapidocr":
            return True
        return o["reader"] != ocr.reader_name(now) if o.get("reader") else o.get("engine", now) != now

    def never_read(self, all_pieces=False, idle=False):
        """[(piece, n)] of the pages that have no text. idle: only those that are not waiting to be read either."""
        base, here = self.cfg["base_dir"], self.eng.prefix
        pieces = {here: self.pages} if here else {}
        for piece in backup.all_pieces(base) if all_pieces else []:
            pieces.setdefault(piece, numbers(base, piece))
        keys = [(piece, n) for piece, ns in sorted(pieces.items()) for n in sorted(ns)]
        return [k for k in keys if not ((pg := self.hub.get(*k)) and pg["ocr"].get("rv")) and not (idle and k in self.queued)]

    def outdated(self, every=False, all_pieces=False, by_hand=False):
        """{"crop": [(piece, n)], "text": [(piece, n)], "deep": [(piece, n)]} made by an older version (every: all that can be
        done again, and pages not read or deep read yet). by_hand: also the crops you made by hand."""
        with self.hub.lock:
            read = [(k, pg) for k, pg in sorted(self.hub.pages.items()) if pg["ocr"].get("rv") and (all_pieces or k[0] == self.eng.prefix)]
        base, here = self.cfg["base_dir"], self.eng.prefix
        crop = {here: [n for n, p in self.pages.items() if every or p["old_crop"] or by_hand and self.crop_outdated(load_meta(base, here, n), True)]}
        for piece in backup.all_pieces(base) if all_pieces else []:
            if piece != self.eng.prefix:
                crop[piece] = [n for n in numbers(base, piece) if every or self.crop_outdated(load_meta(base, piece, n), by_hand)]
        return {"crop": [(piece, n) for piece, ns in sorted(crop.items()) for n in self.eng.redetect_candidates(ns, piece, by_hand)],
                "text": sorted([k for k, _pg in read] + self.never_read(all_pieces)) if every else [k for k, pg in read if self.text_outdated(pg)],
                "deep": [k for k, pg in read if self.deep_outdated(pg) or every and (self.not_deep_read(pg) or pg["deep"]["chunks"])] if not self.deep_state() else []}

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
            self._log(f"{what} by an older version of PageTurner or its models. You can do them again: settings menu, {AGAIN}.")

    def not_redone(self, all_pieces=False, by_hand=False):
        """The pages that could not be cropped again, as outdated()."""
        left = {}
        for piece, n in sorted(self.eng.not_redone.copy()):
            if all_pieces or piece == self.eng.prefix:
                left.setdefault(piece, []).append(n)
        return {"crop": [(piece, n) for piece, ns in left.items() for n in self.eng.redetect_candidates(ns, piece, by_hand)], "text": [], "deep": []}

    def bring_up_to_date(self, crop=(), text=(), deep=(), more=False, by_hand=False):
        """Do these pages again (as from outdated()). A page cropped again is read again too, and a page read again is deep read
        again, so they need not be asked for. more, by_hand: see redetect_all. The present text stays until the new one is there; your corrections are kept."""
        if self._wait_for_redetect():
            return
        base, crop = self.cfg["base_dir"], set(crop)
        need, free = self.crop_room(crop), shutil.disk_usage(base).free
        if crop and need + 1e9 > free:
            self._log(f"Not started: the old pages are kept, which needs {need / 1e9:.1f} GB, and only {free / 1e9:.1f} GB is free. Make room, or do "
                      "it for this piece only.", "problem")
            return
        again = {}
        for piece, n in text:
            if (piece, n) not in crop:
                m = load_meta(base, piece, n)
                again[(piece, n)] = m.get("rotation") if m.get("rotation_set") else None
        for piece, n in deep:
            pg = self.hub.get(piece, n)
            if pg and (piece, n) not in again and (piece, n) not in crop:
                self.deep.submit(piece, n, self.page_ref(piece, n)["path"], pg["ocr"], adjust=load_meta(base, piece, n).get("adjust"),
                                 must=self.maybe_boxes(pg))
        if again:
            self._log(f"Reading {len(again)} page{'s' if len(again) != 1 else ''} again.")
        if crop:
            self.redetect_all({piece: sorted(n for p, n in crop if p == piece) for piece in {p for p, _n in crop}}, **({"more": True} if more else {}),
                              **({"by_hand": True} if by_hand else {}))
        again = dict(sorted(again.items(), key=lambda t: self.hub.get(*t[0]) is not None))       # those without text first
        if again:                                              # once the cropping is done
            self.read_again(again)
            if not crop:
                self.redo_started.emit()
                self.work.emit(self.work_list())

    def crop_room(self, crop):
        """How much room (bytes, roughly) cropping these pages again takes: the old pages are kept until PageTurner is closed, to undo it with."""
        paths = [page_path(self.cfg["base_dir"], *k) for k in crop]
        return sum(p.stat().st_size for p in paths if p.exists())


class UpToDateDialog(QDialog):
    """Settings menu, "Crop and read again": which pages, and what to do with them."""

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setWindowTitle(AGAIN)
        self.setMinimumWidth(640)
        lay = QVBoxLayout(self)
        about = QLabel("Your notes, tags, corrections and match decisions are kept.")
        about.setWordWrap(True)
        lay.addWidget(about)
        self.see_progress = False                                         # whoever opened this then shows how far it is
        self.now = QWidget()
        row = QHBoxLayout(self.now)
        row.setContentsMargins(0, 4, 0, 0)
        self.now_says = QLabel()
        self.now_says.setWordWrap(True)
        row.addWidget(self.now_says, 1)
        see = QPushButton("See progress")
        see.setToolTip("How far it is, a way to stop it, and how much of the computer it may use")
        see.clicked.connect(self._see)
        row.addWidget(see)
        lay.addWidget(self.now)
        lay.addSpacing(6)
        lay.addWidget(self._heading("Which pages?"))
        row = QHBoxLayout()
        self.where, self.which = QComboBox(), QComboBox()
        self.where.addItem(f"This piece ({ctl.eng.prefix})", False)
        self.where.addItem("All pieces", True)
        self.which.addItem("All pages", True)
        self.which.addItem("Only pages done by an older version", False)
        left = len(ctl.not_redone(True, ctl.redid_by_hand)["crop"])
        if left:                                                          # most likely why this was opened
            self.which.addItem(f"Only the {left} page{'s' if left != 1 else ''} that could not be cropped", "left")
            self.which.setCurrentIndex(2)
            self.where.setCurrentIndex(1)
        if not ctl.hub.loading:
            self._offer_unread()
        self.which.setToolTip("When PageTurner gets better at cropping, or uses newer models for reading, pages you saved earlier stay as they were.")
        for box, name in ((self.where, "Which piece"), (self.which, "Which pages")):
            box.setAccessibleName(name)
            box.currentIndexChanged.connect(self._count)
            row.addWidget(box, 1)
        lay.addLayout(row)
        lay.addSpacing(6)
        lay.addWidget(self._heading("What to do?"))
        self.boxes, self.tips = {}, {}
        for key in ("crop", "text", "deep"):
            self.boxes[key], self.tips[key] = QCheckBox(), QLabel()
            self.boxes[key].toggled.connect(lambda on, key=key: self._ticked(key, on))
            self.tips[key].setWordWrap(True)
            self.tips[key].setObjectName("muted")
            self.tips[key].setContentsMargins(28, 0, 0, 6)
            line = QHBoxLayout()
            line.addWidget(self.boxes[key], 1)
            if key == "deep":
                self.deep_switch = Switch("Deep read on or off, for new pages too. The same as Quick read and Deep read on Take photos.")
                self.deep_switch.clicked.connect(self._switch_deep)
                line.addWidget(QLabel("Deep read"))
                line.addWidget(self.deep_switch)
            lay.addLayout(line)
            lay.addWidget(self.tips[key])
            if key == "crop":
                self.by_hand = QCheckBox()
                self.by_hand.setToolTip("Corners you set yourself, and pages for which you chose the whole photo or the whole open file. Normally these are left as you made them.")
                self.by_hand.toggled.connect(self._hand)
                line = QHBoxLayout()
                line.setContentsMargins(28, 0, 0, 8)
                line.addWidget(self.by_hand)
                lay.addLayout(line)
        end = QHBoxLayout()
        self.look = QPushButton("See before and after\u2026")
        self.look.setToolTip("Look at how the pages of this piece would be cropped now, before anything is changed")
        self.look.setEnabled(bool(ctl.eng.redetect_candidates(ctl.pages, by_hand=True)))
        self.look.clicked.connect(self._look)
        self.undo = QPushButton("Undo the last cropping")
        self.undo.setToolTip("Put the pages back as they were before they were cropped again. Pages you have changed since are left as they are.")
        self.undo.setVisible(any(after for _keep, after in ctl.eng.redetect_undo.values()))
        self.undo.clicked.connect(lambda: (self.accept(), ctl.undo_redetect()))
        end.addWidget(self.look)
        end.addWidget(self.undo)
        end.addStretch()
        self.go = QPushButton("Start")
        self.go.setObjectName("primary")
        self.go.clicked.connect(self._go)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        end.addWidget(self.go)
        end.addWidget(cancel)
        lay.addLayout(end)
        self._count()
        ctl.work.connect(self._going_on)                                  # every second or so
        if left:
            self.by_hand.setChecked(ctl.redid_by_hand and self.by_hand.isEnabled())      # as when they could not be done
            self.boxes["crop"].setChecked(True)

    def _offer_unread(self):
        idle = len(self.ctl.never_read(True, idle=True))
        if idle:
            self.which.addItem(f"Only the {idle} page{'s' if idle != 1 else ''} with no text", "unread")

    def _see(self):
        self.see_progress = True
        self.reject()

    def _going_on(self, *_):
        """What is being read again just now, which what is chosen here is added to; and whether the saved text has been loaded."""
        from pageturner.ui.widgets.common import eta_text
        s = self.ctl.redo_state()
        if self.loading and not self.ctl.hub.loading:
            self._offer_unread()
            self._count_keeping(self._chosen())
            return
        self.now.setVisible(bool(s) or self.loading)
        self.now_says.setText("The text saved earlier is still being loaded. One moment\u2026" if self.loading else
                              f"<b>Reading again now:</b> {s['done']} of {s['total']} pages done, {eta_text(s['left'])} left. What you choose here is added to it." if s else "")

    @staticmethod
    def _heading(words):
        h = QLabel(words)
        h.setStyleSheet("font-weight: 700;")
        return h

    def _switch_deep(self, on):
        """As in Capture, and at once. What was ticked stays ticked."""
        ticked = self._chosen()
        self.ctl.set_deep(on)
        self._count_keeping(ticked or ["deep"] * on)

    def _chosen(self):
        return [k for k in ("crop", "text") if self.boxes[k].isChecked()]

    def _count_keeping(self, ticked):
        self._count()
        for k in ticked:
            if self.boxes[k].isEnabled():
                self.boxes[k].setChecked(True)

    def _hand(self, on):
        """Crops made by hand are to be replaced too, or not: other pages to crop."""
        self._count_keeping(["crop"] if on else self._chosen())

    def _count(self):
        from pageturner.ui.widgets.common import eta_text
        ctl = self.ctl
        self.loading = ctl.hub.loading                                    # until then pages with text look as if they have none
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)       # every piece's records are looked at
        try:
            which, where = self.which.currentData(), self.where.currentData()
            find = lambda by_hand: ctl.not_redone(where, by_hand) if which == "left" else \
                {"crop": [], "text": ctl.never_read(where, idle=True), "deep": []} if which == "unread" else ctl.outdated(which, where, by_hand)
            more = find(True)                                             # with those cropped by hand
            hand = sum(cropped_by_hand(load_meta(ctl.cfg["base_dir"], *k)) for k in more["crop"])
            if not hand and self.by_hand.isChecked():
                self.by_hand.blockSignals(True)
                self.by_hand.setChecked(False)
                self.by_hand.blockSignals(False)
            self.by_hand.setEnabled(bool(hand))
            self.by_hand.setText("Also replace crops you made by hand: " + (f"{hand} photo{'s' if hand != 1 else ''}" if hand else "there are none"))
            self.todo = more if self.by_hand.isChecked() or not hand else find(False)
            room = ctl.crop_room(self.todo["crop"]) / 1e9
        finally:
            QApplication.restoreOverrideCursor()
        state = ctl.deep_state()
        self.deep_switch.setEnabled(state != "not installed" and ctl._deep_installed())
        self.deep_switch.setChecked(state in ("", "stopped"))
        too = "read again too" if state else "read and deep read again too"
        looks = ctl.cfg.get("crop_sheet") and sheets.installed(ctl.cfg)
        self.n = n = {k: len(v) for k, v in self.todo.items()}
        for k, words, what in (("crop", "Crop again", "photo"), ("text", "Read the text again", "page"), ("deep", "Deep read (handwriting)", "page")):
            self.boxes[k].setText(words if k == "deep" and state else f"{words}: {n[k]} {what}{'s' if n[k] != 1 else ''}")
        self.tips["crop"].setText(f"From the photo as it was taken. The pages are then {too}. "
                                  f"Takes {eta_text(n['crop'] * ((10 if looks else 2) + ctl.ocr_avg))} and {max(room, .1):.1f} GB, as the old pages are kept: you can "
                                  "undo it here until you close PageTurner.<br><b>You cannot take photos or open another piece until the cropping is done</b>, "
                                  "but you can stop it at any time." if n["crop"] else self._none())
        none = sum(1 for k in self.todo["text"] if ctl.hub.get(*k) is None)
        first = "" if not none or none == n["text"] else f"{none} of them ha{'ve' if none != 1 else 's'} no text now, and {'are' if none != 1 else 'is'} read first. "
        self.tips["text"].setText(first + f"Takes {eta_text(n['text'] * ctl.ocr_avg)}, in the background, after any cropping. {'' if state else 'The pages are then deep read again too. '}This cannot be undone."
                                  if n["text"] else self._none())
        off = {"off": "Switch deep read on to do this. It is then on for new pages too.", "not installed": "The deep reader is not installed: see Settings, "
               "Reading the text."}.get(state, "The deep read is not working at the moment.")
        self.tips["deep"].setText(off if state else "Only the parts that are hard to read. Slow: often a minute or more a page, in the background, "
                                  "when there is nothing else to read." if n["deep"] else self._none())
        for k, box in self.boxes.items():
            box.setEnabled(bool(n[k]) and not self.loading)
            box.setChecked(False)
        self.go.setEnabled(False)
        self._going_on()
        self._fit()

    def _fit(self):
        """Room for all of the text: a window does not see to that by itself when the words change."""
        lay = self.layout()
        for tip in self.tips.values():
            tip.setMinimumHeight(tip.heightForWidth(max(self.width(), self.minimumWidth()) - lay.contentsMargins().left() - lay.contentsMargins().right()))
        lay.activate()
        self.resize(self.width(), lay.totalMinimumHeightForWidth(self.width()) if lay.hasHeightForWidth() else lay.minimumSize().height())

    def showEvent(self, e):
        super().showEvent(e)
        self._fit()                                                       # now that the letters have their size

    def _none(self):
        return "None to do." if self.which.currentData() is not False else "None were done by an older version."

    def _ticked(self, key, on):
        """What follows by itself is ticked too, and cannot be left out."""
        after = {"crop": "text", "text": "deep"}.get(key)
        if after:
            box = self.boxes[after]
            box.setChecked(on and not (after == "deep" and self.ctl.deep_state()))       # also pages that have not been read or deep read before
            box.setEnabled(bool(self.n[after]) and not on)
        if key == "crop" and self.n["crop"]:                              # those never read before are read too
            n = len(set(self.todo["text"]) | set(self.todo["crop"] if on else ()))
            self.boxes["text"].setText(f"Read the text again: {n} page{'s' if n != 1 else ''}")
        if key == "crop" and not self.n["text"]:
            self.tips["text"].setText("As soon as they have been cropped." if on else self._none())
        if key == "text" and not self.n["deep"] and not self.ctl.deep_state():
            self.tips["deep"].setText("The hard parts, as soon as they have been read." if on else self._none())
            self.boxes["deep"].setText("Deep read (handwriting)" + ("" if on else ": 0 pages"))
        self.go.setEnabled(any(b.isChecked() for b in self.boxes.values()))

    def _look(self):
        from pageturner.ui.piece_dialog import RedetectDialog
        if RedetectDialog(self.ctl, self, by_hand=self.by_hand.isChecked()).exec():                         # started from there
            self.accept()

    def _go(self):
        self.accept()
        self.ctl.bring_up_to_date(**{k: self.todo[k] for k, b in self.boxes.items() if b.isChecked()}, more=self.which.currentData() == "left",
                                  by_hand=self.by_hand.isChecked() and self.boxes["crop"].isChecked())
