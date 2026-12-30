"""Settings: one list under headings, with what each one does written beside it. Under each heading come the ones most people
need; the others open with "More options". The list on the left goes to a heading, and the box at the top shows only the settings
that mention what is typed, wherever they are."""
import os
import shutil
import threading
from pathlib import Path

import cv2
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QVBoxLayout,
                               QWidget)

from pageturner import deep_read
from pageturner import language_models
from pageturner import sheets
from pageturner import secret
from pageturner import translate as tr
from pageturner.phone import PhoneError
from pageturner.settings import PRIVATE_KEYS, SHARED_PATH, export_cfg, save_cfg
from pageturner.ui import icons, theme

LABEL_W = 230
LISTS = "Word list and file list"
# settings under "More options"
MORE = {"crop_sheet", "look_for_updates", "straighten", "crop_margin", "camera_dir", "shutter_key", "shutter_tap", "adb_path", "serial", "phone_banner",
        "wait_for_whole_page", "wait_for_turn", "cooldown", "motion_threshold", "still_threshold", "live_same_percent", "photo_timeout", "motion_crop",
        "min_sharpness", "duplicate_threshold", "ocr_engine", "ocr_max_side", "ocr_rot180_conf", "deep_read_other", "deep_leave_out", "deep_read_graphics",
        "deep_read_share", "deep_read_threads", "deepl_key", "citation_format"}
TRANSLATE = (("manual", "When I ask"), ("auto", "By themselves"))
TWO_PAGES = (("warn", "Warn me"), ("auto", "Split them for me"), ("off", "Do nothing"))


def _path_row(edit, title, folder=True, filt=""):
    w = QWidget()
    l = QHBoxLayout(w)
    l.setContentsMargins(0, 0, 0, 0)
    l.addWidget(edit, 1)
    b = QPushButton("Browse\u2026")

    def pick():
        if folder:
            d = QFileDialog.getExistingDirectory(w, title, edit.text())
        else:
            d, _ = QFileDialog.getOpenFileName(w, title, edit.text(), filt)
        if d:
            edit.setText(d)
    b.clicked.connect(pick)
    l.addWidget(b)
    return w


class NoWheel:
    """Scrolling the list must not change the numbers and choices the mouse passes over."""

    def wheelEvent(self, e):
        super().wheelEvent(e) if self.hasFocus() else e.ignore()


class Combo(NoWheel, QComboBox):
    pass


class Spin(NoWheel, QSpinBox):
    pass


class DoubleSpin(NoWheel, QDoubleSpinBox):
    pass


class Section(QWidget):
    """A heading and its settings: first those most people need, then a button that opens the others."""

    def __init__(self, title, about="", more=""):
        """more: what is among the others, in a few words, so that nothing useful is out of mind."""
        super().__init__()
        self.title, self.rows = title, []            # rows: (widget, words to look in)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 14, 18)
        self.lay.setSpacing(14)
        h = QLabel(title)
        h.setStyleSheet(f"font-size: 16pt; font-weight: 700; border-bottom: 2px solid {theme.GOLD}; padding-bottom: 4px;")
        self.lay.addWidget(h)
        if about:
            self.lay.addWidget(self.said(about))
        self.first = QVBoxLayout()
        self.first.setSpacing(14)
        self.lay.addLayout(self.first)
        self.more = QPushButton()                    # opens the others
        self.more.setCheckable(True)
        self.more.toggled.connect(self.open)
        self.also = self.said(f"Includes {more}.")
        self.bar = QWidget()
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(12)
        bar.addWidget(self.more)
        bar.addWidget(self.also, 1)
        self.bar.setVisible(bool(more))
        self.lay.addWidget(self.bar)
        self.others = QWidget()
        self.rest = QVBoxLayout(self.others)
        self.rest.setContentsMargins(0, 0, 0, 0)
        self.rest.setSpacing(14)
        self.lay.addWidget(self.others)
        self.has_more = bool(more)
        self.open(False)

    def open(self, on):
        self.others.setVisible(on)
        self.also.setVisible(not on)
        self.more.setText("Fewer options" if on else "More options")
        self.more.setIcon(icons.icon("up" if on else "down"))

    def put(self, row, words, more=False):
        """A row, among the first or the others, and the words it can be found by."""
        (self.rest if more else self.first).addWidget(row)
        self.rows.append((row, words.lower()))

    def find(self, words):
        """Show only the rows with all of these words, also those not opened. Returns how many there are; with no words, all is as it was."""
        found = 0
        for row, says in self.rows:
            hit = all(w in says for w in words)
            row.setVisible(hit)
            found += hit
        self.bar.setVisible(self.has_more and not words)
        self.others.setVisible(bool(words) or self.more.isChecked())
        return found

    @staticmethod
    def said(text):
        l = QLabel(text)
        l.setWordWrap(True)
        l.setTextFormat(Qt.TextFormat.RichText)
        l.setStyleSheet(f"color: {theme.MUTED}; font-size: 11pt;")
        return l

    def add(self, label, widget, tip, more=False):
        """A setting with its name on the left (or none, for a tick box) and what it does underneath."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        if label:
            name = QLabel(label)
            name.setWordWrap(True)
            name.setFixedWidth(LABEL_W)
            name.setAlignment(Qt.AlignmentFlag.AlignTop)
            name.setContentsMargins(0, 7, 0, 0)
            name.setBuddy(widget)
            lay.addWidget(name)
        side = QVBoxLayout()
        side.setSpacing(3)
        if isinstance(widget, (QSpinBox, QDoubleSpinBox, QComboBox)):
            widget.setMinimumWidth(150)
            side.addWidget(widget, 0, Qt.AlignmentFlag.AlignLeft)
        else:
            side.addWidget(widget)
        if tip:
            said = self.said(tip)
            if isinstance(widget, QCheckBox):
                said.setContentsMargins(32, 0, 0, 0)
            side.addWidget(said)
        lay.addLayout(side, 1)
        self.put(row, " ".join([label, tip, self.title] + ([widget.text()] if isinstance(widget, QCheckBox) else [])), more)
        return row


class SettingsDialog(QDialog):
    def __init__(self, ctl, parent=None, at=""):
        """at: the heading to open it at."""
        super().__init__(parent)
        self.ctl, self.cfg, self.at = ctl, ctl.cfg, at
        self.setWindowTitle("Settings")
        self.resize(940, 700)
        lay = QVBoxLayout(self)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Find a setting (Ctrl+F)\u2026")
        self.q.setClearButtonEnabled(True)
        lay.addWidget(self.q)
        self.w, self.sections = {}, []
        c = self.cfg
        middle = QHBoxLayout()
        middle.setSpacing(16)
        lay.addLayout(middle, 1)
        self.nav = QListWidget()
        self.nav.setFixedWidth(210)
        self.nav.setStyleSheet("QListWidget { border: none; } QListWidget::item { padding: 8px 6px; }")
        middle.addWidget(self.nav)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("root")
        self.body = QVBoxLayout(host)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.area.setWidget(host)
        middle.addWidget(self.area, 1)

        def section(title, about="", more=""):
            s = Section(title, about, more)
            self.sections.append(s)
            self.body.addWidget(s)
            self.nav.addItem(title)
            return s

        def add(s, key, label, widget, tip):
            s.add(label, widget, tip, more=key in MORE)
            self.w[key] = widget
            return widget

        def check(s, key, label, tip):
            cb = QCheckBox(label)
            cb.setChecked(bool(c.get(key)))
            return add(s, key, "", cb, tip)

        def num(key, lo, hi, step, dec=2):
            s = DoubleSpin() if dec else Spin()
            s.setRange(lo, hi)
            s.setSingleStep(step)
            if dec:
                s.setDecimals(dec)
            s.setValue(c.get(key) or 0)
            return s

        # ---- Saving
        s = section("Saving", more="cropping to one sheet of an open file, level lines, the border, looking for a new version, and settings for another computer")
        self.base = QLineEdit(c.get("base_dir", ""))
        s.add("Save pages in", _path_row(self.base, "Folder for saved pages"), "Each piece gets its own folder here.")
        self.backup = QLineEdit(c.get("backup_dir", ""))
        row = _path_row(self.backup, "Backup folder")
        now = QPushButton("Back up now")
        now.setToolTip("Copy every page that is not in the backup yet, or has another number there")
        now.setAutoDefault(False)
        now.setEnabled(bool(c.get("backup_dir")))              # the one that is saved, not what is being typed
        now.clicked.connect(lambda: (ctl.sync_backup(), now.setEnabled(False), now.setText("Copying\u2026")))
        row.layout().addWidget(now)
        s.add("Backup copy in", row, "Optional: a second copy of every page, e.g. on a USB drive. Leave empty for none.")
        check(s, "auto_crop", "Flatten and crop each photo to the page edges",
              "Straightens tilted pages and trims away the desk. The photo as taken is always kept in the _originals folder.")
        check(s, "crop_sheet", "In an open file, crop to the one sheet with the writing on it",
              "Leaves out the papers turned over above it, and the bigger sheet that a small one lies on. Done in the background once the page "
              "has been read. If another sheet may matter too, the whole file is kept." + ("" if sheets.installed(c) else
              f" The first time, {language_models.size_text(['sheets'])} is downloaded from Hugging Face; it then runs on this computer, and "
              "nothing about you or your pages is sent."))
        two = Combo()
        for key, label in TWO_PAGES:
            two.addItem(label, key)
        two.setCurrentIndex(max(0, two.findData(c.get("two_pages", "warn"))))
        add(s, "two_pages", "Two pages in one photo", two,
            "For photos taken with 1 page chosen that turn out to show two, side by side or one above the other. <b>Warn me</b>: an amber warning, and in "
            "Check photos a button to split it. <b>Split them for me</b>: a 1 or 2 button joins the page buttons on the Take photos screen; pressing one of the "
            "others says it yourself. PageTurner sees it once the page has been read, and only if there is print on both pages, so it misses some.")
        check(s, "straighten", "Level the lines of writing",
              "Writing is often not square to its paper. Once the page has been read it is turned so that the lines are level.")
        add(s, "crop_margin", "Border kept round the page", num("crop_margin", 0, 0.1, 0.005, 3),
            "A little extra around the page edge so nothing is trimmed off (0.015 = 1.5%).")

        check(s, "look_for_updates", "Look for a new version of PageTurner",
              "Once a day GitHub, where PageTurner is kept, is asked which version is the newest. Home says so if there is a newer one. Nothing about you or your pages is sent, "
              "and nothing is installed by itself.")

        exp = QPushButton("Save and export to config.json")
        exp.clicked.connect(lambda: self._save(export=True))
        s.add("For another computer", self._left(exp), f"Saves, then also writes these settings to <b>{SHARED_PATH.name}</b> in the PageTurner folder: the "
              "starting settings for a new copy of PageTurner. Folders, the word and file list, the phone serial and window sizes are left out.", more=True)

        # ---- Phone
        s = section("Phone and camera", more="the phone's photo folder, the shutter button, the camera picture, adb and the banner on the phone")
        cam = Combo()
        cam.addItems(["Pixel Camera", "Open Camera"])
        cam.setCurrentIndex(0 if c.get("camera_app") == "pixel" else 1)
        add(s, "camera_app", "Camera app", cam, "Which camera app is used on the phone.")
        self.camdir = add(s, "camera_dir", "Phone photo folder", QLineEdit(c.get("camera_dir", "")),
                          "Where the camera app saves photos on the phone.")
        cam.currentIndexChanged.connect(lambda i: self.camdir.setText("/sdcard/DCIM/Camera" if i == 0 else "/sdcard/DCIM/OpenCamera"))
        sh = Combo()
        sh.addItems(["Volume button (recommended)", "Tap the screen"])
        sh.setCurrentIndex(0 if c.get("shutter") != "tap" else 1)
        add(s, "shutter", "Take photos by", sh, "How PageTurner presses the shutter on the phone. To try another choice, save it first.")
        test = QPushButton("Try the shutter")
        test.setToolTip("Take one photo on the phone, to see that it works. What happened is at the bottom right of the Take photos screen.")
        test.setAutoDefault(False)
        test.clicked.connect(ctl.test_shutter)
        s.put(self._left(test), "try test the shutter " + s.title)
        add(s, "shutter_key", "Button key code", num("shutter_key", 0, 400, 1, 0), "24 = volume up, 27 = camera button.")
        tap = QLineEdit(", ".join(str(v) for v in c.get("shutter_tap", [540, 2400])))
        add(s, "shutter_tap", "Tap position (x, y)", tap, "Screen position of the shutter button, used with \u201cTap the screen\u201d.")
        vf = QWidget()                                    # the camera picture within the phone's screen
        vl = QHBoxLayout(vf)
        vl.setContentsMargins(0, 0, 0, 0)
        self.vf_label = QLabel(self._vf_text(c.get("viewfinder_rect")))
        fb = QPushButton("Find camera picture")
        fb.clicked.connect(self._find_vf)
        rb = QPushButton("Reset")
        rb.clicked.connect(lambda: self._set_vf(None))
        self.vf_label.setWordWrap(True)
        vl.addWidget(self.vf_label, 1)
        vl.addWidget(fb)
        vl.addWidget(rb)
        row = s.add("Camera picture", vf, "Looks at the phone's screen and finds the 4:3 camera picture, so only that is shown and watched.", more=True)
        self.vf_preview = QLabel()
        self.vf_preview.setFixedHeight(220)
        self.vf_preview.hide()
        row.layout().itemAt(1).layout().addWidget(self.vf_preview)
        self.vf_value = c.get("viewfinder_rect")
        add(s, "adb_path", "adb program", QLineEdit(c.get("adb_path", "adb")), "Path to adb.exe (Android platform-tools). Leave as \u201cadb\u201d "
            "to find it automatically: on the PATH, in the Android SDK, or an unzipped platform-tools folder in Downloads, Desktop or Documents.")
        add(s, "serial", "Phone serial (optional)", QLineEdit(c.get("serial", "")), "Only needed when more than one phone is plugged in.")
        check(s, "phone_banner", "Show the status banner on the phone too (needs Tasker)",
              "A coloured strip over the camera app with the same message as the banner here: green = turn the page, "
              "blue = ready, white = taking the photo, amber / red = look at the screen. Set up once in Tasker: see Help, Phone banner.")

        # ---- Automatic photos
        s = section("Automatic photos", "When photos are taken by themselves (Auto).",
                    more="waiting for the whole page or a turned page, and the numbers to change if photos are taken too early, too late or not at all")
        check(s, "wait_for_whole_page", "Wait until the whole page is in view before taking the photo",
              "Holds the shutter while the live picture shows the page cut off (up to 8 seconds).")
        check(s, "wait_for_turn", "Wait while the page has not been turned",
              "If the live picture still shows the page just photographed (you moved it but didn't turn it), waits up to 8 seconds "
              "instead of taking it again.")
        check(s, "pause_on_problem", "Pause after a red problem", "Stops so the page can be retaken straight away. Recommended.")
        check(s, "pause_on_warning", "Also pause after an amber warning", "Usually off, so amber warnings don't interrupt.")
        check(s, "audio_cues", "Play a sound for problems and word-list matches", "Keep off in quiet reading rooms.")
        add(s, "still_seconds", "Stay still for (seconds)", num("still_seconds", 0.2, 10, 0.1),
            "How long the page must be still before the photo is taken. Raise it if your hand is still in the photo.")
        add(s, "cooldown", "Wait after each photo (seconds)", num("cooldown", 0, 10, 0.1), "The camera picture is ignored for this long after a photo.")
        add(s, "motion_threshold", "Movement that counts as a page turn", num("motion_threshold", 0.5, 60, 0.5),
            "Raise it (10\u201315) if shadows or bumps cause extra photos.")
        add(s, "still_threshold", "Still when movement is below", num("still_threshold", 0.1, 20, 0.1),
            "How steady the picture must be. Raise it if photos are never taken.")
        add(s, "live_same_percent", "Same page when alike by (%)", num("live_same_percent", 20, 99, 5, 0),
            "The live picture is compared with the last page photographed. At this much alike or more, the outline turns amber: the page "
            "has not been turned. Raise it if turned pages still show amber; lower it if an unturned page shows green.")
        add(s, "photo_timeout", "Give up waiting for a photo after (seconds)", num("photo_timeout", 5, 120, 1, 0),
            "How long to wait for the phone to save a photo before saying it failed.")
        mc = QLineEdit(", ".join(f"{v:g}" for v in c.get("motion_crop", [0, 0, 0, 0])))
        add(s, "motion_crop", "Screen margins (left, top, right, bottom)", mc,
            "Used only when the camera picture cannot be found: parts of the phone's screen to ignore, as fractions from 0 to 0.45.")

        # ---- Checks
        s = section("Page checks", "What is looked for in each photo as it is saved.", more="how blurry, and how alike, a page has to be for a warning")
        check(s, "check_framing", "Warn when the page is cut off at an edge", "A red problem: the page runs off the photo.")
        check(s, "check_obstruction", "Warn when something covers the page", "A red problem: e.g. a hand left over the page.")
        check(s, "check_blur", "Warn when the text looks blurry", "An amber warning. The text is not read until the page is kept or retaken.")
        add(s, "min_sharpness", "Blurry below sharpness", num("min_sharpness", 0, 1000, 5, 0), "Lower it if sharp pages are called blurry.")
        check(s, "check_duplicate", "Warn when a page looks the same as the one before", "An amber warning: the page may not have been turned.")
        add(s, "duplicate_threshold", "Same page below difference", num("duplicate_threshold", 0, 10, 0.05),
            "Lower it if different pages are called duplicates.")

        # ---- Text reading
        s = section("Reading the text", more="which text reader, how much of the computer the deep read may use, the graphics chip, other pieces, and what is left out")
        eng = Combo()
        eng.addItems(["rapidocr", "windows"])
        eng.setCurrentText(c.get("ocr_engine", "rapidocr"))
        add(s, "ocr_engine", "Text reader", eng, "rapidocr works offline and is tested. \u201cwindows\u201d needs: pip install winocr.")
        add(s, "ocr_max_side", "Reading size (pixels)", num("ocr_max_side", 800, 4000, 100, 0),
            "Bigger reads small print better but is slower.")
        add(s, "ocr_rot180_conf", "Upside-down check below", num("ocr_rot180_conf", 0, 1, 0.05),
            "If the reader is less sure than this, the page is also tried upside down.")
        installed = deep_read.engine_paths(c) is not None
        dr = check(s, "deep_read", "Deep read the hard-to-read parts in the background (better for handwriting)",
                   "A slower reader reads again the parts the fast reader struggled with, mostly handwriting and form entries. "
                   "It only works when the fast reader is idle and at low priority, so pages are still read straight away. Finds it makes "
                   "that the fast reader missed pop up.")
        self.deep_model = Combo()
        for k, m in deep_read.MODELS.items():
            self.deep_model.addItem(m["name"], k)
        self.deep_model.setCurrentIndex(self.deep_model.findData(deep_read.chosen_model(c)))
        self.deep_model.currentIndexChanged.connect(self._deep_files)
        self.get_deep = QPushButton()
        self.get_deep.setObjectName("primary")
        self.get_deep.setAutoDefault(False)
        self.get_deep.clicked.connect(self._get_deep)
        both = QWidget()
        row = QHBoxLayout(both)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.deep_model)
        row.addWidget(self.get_deep)
        row.addStretch(1)
        self.w["deep_read_model"] = self.deep_model
        self._deep_files()
        s.add("Deep read with", both, "<b>These readers predict.</b> From the picture, and what they have written so far, they work out which words are likely to come next. "
              "So they all make mistakes, and a wrong name or date can look quite right: check it against the photo.<br>"
              "<b>GLM-OCR</b> was about twice as fast as <b>Qwen3-VL 2B</b> on our test pages and made up about a third less, but it sometimes leaves out handwriting "
              "beside print. Which is better depends on the writing, the paper and the photo, so yours may differ: try both on a few of your own pages.<br>"
              "A model is downloaded once, from Hugging Face and GitHub; nothing about you or your pages is sent. You can go on working, and it carries on "
              "where it stopped if it is cut short. Until it is there, the other one is used if you have it.")
        dr.setChecked(bool(c.get("deep_read", True)))
        other = check(s, "deep_read_other", "When the open piece is done, deep read other pieces",
                      "Uses the computer while it would otherwise be idle. The open piece always goes first.")
        other.setChecked(bool(c.get("deep_read_other", True)))
        out = check(s, "deep_leave_out", "Leave out what the deep read seems to have made up",
                    "Text it was only guessing at, or that cannot be of the time (websites, much later years). It is left out of the text, search and "
                    "matches. The page text says how many lines were left out, and can show them or put them back.")
        out.setChecked(bool(c.get("deep_leave_out", True)))
        gpu = check(s, "deep_read_graphics", "Use the graphics chip for the deep read",
                    "Often about twice as fast, and it leaves the processor freer. In a small test it read about as well. "
                    "If it does not work here, the processor is used as before." + ("" if deep_read.graphics_server(c) else f" The first time, {language_models.GRAPHICS_MB} MB is "
                                            "downloaded from the llama.cpp project on GitHub; nothing about you or your pages is sent."))
        gpu.setChecked(bool(c.get("deep_read_graphics")))
        share = Combo()
        for n, words in zip(deep_read.SHARES, ("All of it: fastest", "Three quarters", "Half: about twice as long", "A quarter: about four times as long")):
            share.addItem(words, n)
        share.setCurrentIndex(max(0, share.findData(int(deep_read.graphics_share(c) * 100))))
        add(s, "deep_read_share", "Graphics chip use", share,
            "Choose less if the computer stutters while pages are deep read. The reader then pauses many times a second, so that other "
            "programs can draw in between. It counts from the next area read, and only when the graphics chip is used.")
        cores = os.cpu_count() or 4
        thr = Spin()
        thr.setRange(1, max(1, cores))
        thr.setValue(int(c.get("deep_read_threads") or deep_read.default_threads()))
        thr.setSuffix(f" of {cores} processor threads")
        add(s, "deep_read_threads", "Deep read uses", thr,
            "How much of the computer the deep read may use. More is faster, up to about three or four, but leaves less for everything else; "
            "it always runs at the lowest priority. Cropping and reading pages again has a limit of its own, in the window it shows."
            + (f"<br><b>Measured on this computer</b>, for four lines of writing: {seen}." if (seen := deep_read.measured(c)) else
               " After it has read a few pages, the speed measured at each setting you have used is shown here."))
        if not installed:
            dr.setEnabled(False)
            gpu.setEnabled(False)
            thr.setEnabled(False)
            share.setEnabled(False)

        # ---- Lists
        s = section(LISTS, "All of this is optional.")
        self.own = ctl.own_list()
        self.typed = QPlainTextEdit("\n".join(ctl.typed_words() or []))
        self.typed.setPlaceholderText("One on each line, for example:\nSmith\nBari\n13 Corps")
        self.typed.setTabChangesFocus(True)
        self.typed.setFixedHeight(150)
        s.add("Words to look for", self.typed, "These are added to your own word list, chosen below, when you press Save." if self.own else
              "Names, places, units or anything else, one on each line. Every page is checked for them, and a page that has one is marked green. "
              "A word read with a letter or two wrong is still found, as a <b>Maybe</b>.")
        self.words = QLineEdit(self.own)
        s.add("Or a word list of your own (CSV)", _path_row(self.words, "Word list", False, "CSV (*.csv)"),
              "For long lists, other spellings, and words that should count for less. It is used instead of the words typed in above, which are kept. "
              "See word_list_template.csv for the columns.")
        self.files = QLineEdit(c.get("file_list", ""))
        s.add("File list (Excel)", _path_row(self.files, "Order plan spreadsheet", False, "Excel (*.xlsx)"),
              "The pieces you plan to photograph: a spreadsheet with a \u201cReference\u201d column. They then appear in the Piece box.")
        blank = QPushButton("Save blank lists to fill in\u2026")
        blank.setAutoDefault(False)
        blank.clicked.connect(self._save_templates)
        blank.setToolTip("A blank word list and file list. Fill them in with Excel, then choose them here with Browse.")
        s.put(self._left(blank), "blank empty template word list file list " + s.title)

        # ---- Entities and translation
        s = section("Entities and translation", more="other languages, with a DeepL key")
        fn = check(s, "find_names", "Find people, places, organisations and dates in the background",
                   "For Explore the text: Entities, Network and searching by meaning. Runs on this computer, when it has nothing else to read.")
        fn.setChecked(bool(c.get("find_names", True)))
        when = Combo()
        for key, label in TRANSLATE:
            when.addItem(label, key)
        when.setCurrentIndex(max(0, when.findData(c.get("translate", "manual"))))
        add(s, "translate", "Translate French and German pages", when,
            "Into English, on this computer (one download, about 225 MB). <b>When I ask</b>: with the button in Check photos, next to the page text, or in "
            "Explore the text. <b>By themselves</b>: in the background, once a page has been read and deep read, the open piece first.")
        self.deepl = QLineEdit()
        self.deepl.setEchoMode(QLineEdit.EchoMode.Password)
        self.had_key = bool(secret.load("deepl"))
        self.deepl.setPlaceholderText("A key is saved. Type a new one to replace it" if self.had_key else "Paste your key here")
        add(s, "deepl_key", "DeepL key", self.deepl, "French and German are translated on this computer. For other languages you can add a DeepL key "
            "(a free one is called DeepL API Free). A page's text is sent to DeepL only when you press <b>Send to DeepL</b>. The key is kept on "
            "this computer, encrypted for your Windows account, and is not in the settings files.")
        self.forget = QCheckBox("Forget the saved key")
        if self.had_key:
            s.add("", self.forget, "", more=True)

        # ---- Notes
        s = section("Notes, citations and PDF", more="how a citation is laid out")
        check(s, "suggest_items", "Suggest when a page looks like the cover of a new item",
              "Only a suggestion: you choose whether to start an item there.")
        add(s, "archive_name", "Archive name", QLineEdit(c.get("archive_name", "")),
            "Put at the start of copied citations, e.g. TNA. Leave empty for none.")
        add(s, "citation_format", "Citation layout", QLineEdit(c.get("citation_format", "")),
            "Comma-separated parts using {archive}, {reference}, {title}, {item} and {images}. Empty parts are left out.")
        check(s, "pdf_notes", "Put my notes and pins in the exported PDF",
              "Adds numbered markers to the pages and a page of notes. The photos are not changed.")

        self.none = QLabel("No setting mentions that.")
        self.none.hide()
        self.body.addWidget(self.none)
        self.body.addStretch()
        self.q.textChanged.connect(self._filter)
        self.nav.currentRowChanged.connect(self._go)
        self.nav.itemClicked.connect(lambda _i: self._go(self.nav.currentRow()))
        self.area.verticalScrollBar().valueChanged.connect(self._scrolled)
        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(lambda: (self.q.setFocus(), self.q.selectAll()))
        self._going = False
        self.nav.setCurrentRow(0)

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        for b in self.findChildren(QPushButton):          # Enter in the find box must not press anything
            b.setAutoDefault(False)
            b.setDefault(False)

    def showEvent(self, e):
        super().showEvent(e)
        at, self.at = self.at, ""
        if at:                                             # once everything has its place
            QTimer.singleShot(0, lambda: self.nav.setCurrentRow([s.title for s in self.sections].index(at)))

    @staticmethod
    def _left(button):
        """A button in a row of its own, no wider than it needs."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(button)
        lay.addStretch(1)
        return row

    # ------------------------------------------------------------ finding a setting
    def _filter(self, text):
        """Only the settings with all of these words in their name, heading or description."""
        words = text.lower().split()
        for i, s in enumerate(self.sections):
            found = s.find(words)
            s.setVisible(bool(found))
            self.nav.item(i).setHidden(not found)
        self.none.setVisible(not any(not s.isHidden() for s in self.sections))
        self.area.verticalScrollBar().setValue(0)

    def _go(self, i):
        if 0 <= i < len(self.sections) and not self._going:
            self._going = True
            self.area.verticalScrollBar().setValue(self.sections[i].y())
            self._going = False

    def _scrolled(self, y):
        """Mark the heading being read in the list on the left."""
        if not self._going:
            self._going = True
            here = [i for i, s in enumerate(self.sections) if not s.isHidden() and s.y() <= y + 60]
            self.nav.setCurrentRow(here[-1] if here else 0)
            self._going = False

    # ------------------------------------------------------------ viewfinder
    def _vf_text(self, r):
        return "Found automatically each session" if not r else f"Set: top {r[1]:.0%} / bottom {r[3]:.0%} of the screen trimmed"

    def _set_vf(self, r):
        self.vf_value = r
        self.vf_label.setText(self._vf_text(r))
        self.vf_preview.setVisible(r is not None and not self.vf_preview.pixmap().isNull())

    def _deep_files(self):
        """The button that downloads the chosen model, if it is not here yet."""
        m = self.deep_model.currentData()
        self.get_deep.setVisible(deep_read.model_paths(self.cfg, m) is None)
        self.get_deep.setEnabled(not self.ctl.installing)
        self.get_deep.setText("Something is being downloaded\u2026" if self.ctl.installing else f"Download it ({deep_read.MODELS[m]['mb'] / 1000:.1f} GB)")

    def _get_deep(self):
        self.ctl.install_deep(self.deep_model.currentData())
        self._deep_files()

    def _save_templates(self):
        """The blank word list and file list that come with PageTurner."""
        d = QFileDialog.getExistingDirectory(self, "Save the templates in which folder?")
        if not d:
            return
        app = Path(__file__).resolve().parents[2]
        done = []
        for name in ("word_list_template.csv", "file_list_template.xlsx"):
            src, dst = app / name, Path(d) / name
            if src.exists():
                if dst.exists() and dst.resolve() != src.resolve():
                    dst = dst.with_name(dst.stem + "_new" + dst.suffix)
                if dst.resolve() != src.resolve():
                    shutil.copy2(src, dst)
                done.append(dst.name)
        QMessageBox.information(self, "Blank lists", f"Saved {' and '.join(done)}. Fill them in, then choose them here with Browse.")

    def _find_vf(self):
        r, scr = self.ctl.find_viewfinder()
        if scr is None:
            return
        if r is None:
            QMessageBox.information(self, "Camera picture", "Could not find a 4:3 camera picture on the phone screen.\n"
                                    "Make sure the camera app is open and showing the page.")
            return
        h, w = scr.shape[:2]
        vis = scr.copy()
        cv2.rectangle(vis, (int(w * r[0]), int(h * r[1])), (int(w * (1 - r[2])), int(h * (1 - r[3]))), (74, 176, 232), 6)
        vis = cv2.cvtColor(cv2.resize(vis, (int(220 * w / h), 220)), cv2.COLOR_BGR2RGB)
        qi = QImage(vis.data, vis.shape[1], vis.shape[0], 3 * vis.shape[1], QImage.Format.Format_RGB888).copy()
        self.vf_preview.setPixmap(QPixmap.fromImage(qi))
        self._set_vf(r)

    # ------------------------------------------------------------ save
    def _save_words(self):
        """What to look for: the words typed in, or a list of your own."""
        ctl, path, words = self.ctl, self.words.text().strip(), self.typed.toPlainText().splitlines()
        if not path:
            if self.own:                                       # the list of your own is no longer wanted: back to the words typed in
                self.cfg["word_list"] = ""
                words = [*(ctl.typed_words() or []), *words]
            ctl.look_for(words)
            return
        if not self.own:                                       # kept, for when the list of your own is taken away again
            ctl.look_for(words)
        if path != self.own or not ctl.hub.terms:
            ctl.load_word_list(path)
        if self.own and any(w.strip() for w in words):
            ctl.look_for(words)

    def _save(self, export=False):
        c, w = self.cfg, self.w
        try:
            base = self.base.text().strip()
            if not base:
                raise ValueError("Choose a folder to save pages in.")
            tap = [int(float(v)) for v in w["shutter_tap"].text().replace(";", ",").split(",")]
            crop = [max(0.0, min(0.45, float(v))) for v in w["motion_crop"].text().replace(";", ",").split(",")]
            if len(tap) != 2 or len(crop) != 4:
                raise ValueError("Tap position needs 2 numbers and screen margins need 4.")
            if crop[0] + crop[2] >= 0.95 or crop[1] + crop[3] >= 0.95:
                raise ValueError("The screen margins leave nothing to watch.")
        except ValueError as e:
            QMessageBox.warning(self, "Settings", str(e) if str(e) and not str(e).startswith("could not") else "Please check the numbers.")
            return
        if base != c.get("base_dir") and self.ctl.eng.busy():
            QMessageBox.warning(self, "Settings", "Photos are still being saved. Wait a moment before choosing another folder for the pages.")
            return
        self.ctl.numbers_changing.emit()                       # what is still being typed is for the folder it was typed in
        if base != c.get("base_dir") and not self.ctl.save_waiting_notes():
            QMessageBox.warning(self, "Settings", "Your last notes are still being saved. Wait a moment before choosing another folder for the pages.")
            return
        old_base, old_dir, old_out = c.get("base_dir"), c.get("camera_dir"), bool(c.get("deep_leave_out", True))
        c["base_dir"], c["backup_dir"] = base, self.backup.text().strip()
        for k in ("auto_crop", "crop_sheet", "straighten", "audio_cues", "check_framing", "check_obstruction", "check_blur", "check_duplicate",
                  "pause_on_problem", "pause_on_warning", "wait_for_whole_page", "wait_for_turn", "phone_banner", "deep_read", "deep_read_other",
                  "deep_read_graphics", "deep_leave_out", "suggest_items", "pdf_notes", "find_names"):
            c[k] = w[k].isChecked()
        try:
            if self.deepl.text().strip() or self.forget.isChecked():
                secret.save("deepl", self.deepl.text().strip())
        except (OSError, AttributeError) as e:
            QMessageBox.warning(self, "Settings", f"The DeepL key could not be saved ({e}).")
        if c["deep_read"]:
            c.pop("deep_paused", None)
        model, was_model = self.deep_model.currentData(), deep_read.chosen_model(c)
        c["deep_read_model"] = model
        c["deep_read_threads"] = int(w["deep_read_threads"].value())
        c["deep_read_share"] = w["deep_read_share"].currentData()
        c["archive_name"], c["citation_format"] = w["archive_name"].text().strip(), w["citation_format"].text().strip()
        for k in ("crop_margin", "ocr_rot180_conf", "motion_threshold", "still_threshold", "still_seconds", "cooldown",
                  "duplicate_threshold"):
            c[k] = float(w[k].value())
        c["live_same_percent"] = int(w["live_same_percent"].value())
        for k in ("shutter_key", "ocr_max_side", "min_sharpness", "photo_timeout"):
            c[k] = int(w[k].value()) if k != "min_sharpness" else float(w[k].value())
        c["camera_app"] = "pixel" if w["camera_app"].currentIndex() == 0 else "opencamera"
        c["camera_dir"] = self.camdir.text().strip()
        c["shutter"] = "keyevent" if w["shutter"].currentIndex() == 0 else "tap"
        c["shutter_tap"] = tap
        c["motion_crop"] = crop
        c["motion_crop_" + ("pixel" if c["camera_app"] == "pixel" else "opencamera")] = list(crop)
        c["viewfinder_rect"] = self.vf_value
        c["ocr_engine"] = w["ocr_engine"].currentText()
        if c.get("two_pages") != w["two_pages"].currentData():
            c["two_pages"], c["layout_auto"] = w["two_pages"].currentData(), True
            self.ctl.two_pages_changed()
        c["adb_path"] = w["adb_path"].text().strip() or "adb"
        c["serial"] = w["serial"].text().strip()
        if model != was_model and not deep_read.model_paths(c, model) and not self.ctl.installing:
            self.ctl.install_deep()                            # and then what the graphics chip needs
        elif c["deep_read_graphics"] and not deep_read.graphics_server(c):
            self.ctl.install_graphics()
        fetch = ["sheets"] if c["crop_sheet"] and not sheets.installed(c) else []
        if c.get("translate", "manual") != w["translate"].currentData():
            c["translate"] = w["translate"].currentData()
            fetch += language_models.missing(c, tr.LOCAL) if c["translate"] == "auto" else []
        if fetch:
            self.ctl.install_models(fetch)
        if not save_cfg(c):
            QMessageBox.warning(self, "Settings", "The settings are used now, but could not be written to their file, so they may be gone next time. "
                                "Is the PageTurner folder being synced or read-only?")
        if c["deep_leave_out"] != old_out:
            self.ctl.leave_out_again()
        self.ctl.names.changed()
        self.ctl.eng.vf = None
        self._save_words()
        if self.files.text().strip() and self.files.text().strip() != (c.get("file_list") or ""):
            self.ctl.load_file_list(self.files.text().strip())
        if c["camera_dir"] != old_dir:
            def refresh():
                try:
                    self.ctl.eng.known = self.ctl.eng.phone.list_photos()
                except PhoneError:
                    pass
            threading.Thread(target=refresh, daemon=True).start()
        if base != old_base:
            self.ctl.findings_changed.emit("")
        if base != old_base and self.ctl.eng.prefix:
            self.ctl.eng.set_prefix(self.ctl.cfg.get("last_prefix", self.ctl.eng.prefix))
        if export:
            try:
                path = export_cfg(c)
            except OSError as e:
                QMessageBox.warning(self, "Export settings", f"The settings were saved, but {SHARED_PATH.name} could "
                                    f"not be written ({e}).")
            else:
                self.ctl._log(f"Settings saved and exported to {path.name}.", "ok")
                QMessageBox.information(self, "Export settings", f"Settings exported to:\n{path}\n\nLeft out (personal "
                                        "or for this computer only): " + ", ".join(PRIVATE_KEYS) + ".")
                self.accept()
                return
        self.ctl._log("Settings saved.", "ok")
        self.accept()
