"""Settings, in tabs. Everyday options first; technical numbers live on the Advanced tab."""
import os
import threading

import cv2
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox, QTabWidget, QVBoxLayout,
                               QWidget)

import deep_read
import secret
from phone import PhoneError
from settings import PRIVATE_KEYS, SHARED_PATH, export_cfg, save_cfg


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


class SettingsDialog(QDialog):
    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl, self.cfg = ctl, ctl.cfg
        self.setWindowTitle("Settings")
        self.resize(760, 640)
        lay = QVBoxLayout(self)
        tabs = QTabWidget()
        lay.addWidget(tabs)
        self.w = {}
        c = self.cfg

        def form():
            page = QWidget()
            f = QFormLayout(page)
            f.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
            f.setVerticalSpacing(12)
            f.setContentsMargins(18, 18, 18, 18)
            return page, f

        def add(f, key, label, widget, tip):
            widget.setToolTip(tip)
            lab = QLabel(label)
            lab.setToolTip(tip)
            f.addRow(lab, widget)
            self.w[key] = widget
            return widget

        def check(f, key, label, tip):
            cb = QCheckBox(label)
            cb.setChecked(bool(c.get(key)))
            cb.setToolTip(tip)
            f.addRow("", cb)
            self.w[key] = cb
            return cb

        def num(key, lo, hi, step, dec=2):
            s = QDoubleSpinBox() if dec else QSpinBox()
            s.setRange(lo, hi)
            s.setSingleStep(step)
            if dec:
                s.setDecimals(dec)
            s.setValue(c.get(key) or 0)
            return s

        # ---- General
        page, f = form()
        self.base = QLineEdit(c.get("base_dir", ""))
        f.addRow("Save pages in:", _path_row(self.base, "Folder for saved pages"))
        self.base.setToolTip("Each piece gets its own folder here.")
        self.backup = QLineEdit(c.get("backup_dir", ""))
        f.addRow("Backup copy in:", _path_row(self.backup, "Backup folder"))
        self.backup.setToolTip("Optional: a second copy of every page (e.g. a USB drive). Leave empty for none.")
        check(f, "auto_crop", "Flatten and crop each photo to the page edges",
              "Straightens tilted pages and trims away the desk. The photo as taken is always kept in the _originals folder.")
        add(f, "crop_margin", "Border kept round the page:", num("crop_margin", 0, 0.1, 0.005, 3),
            "A little extra around the page edge so nothing is trimmed off (0.015 = 1.5%).")
        look = QComboBox()
        from ui import theme
        for k, v in theme.NAMES.items():
            look.addItem(v, k)
        look.setCurrentIndex(max(0, look.findData(c.get("theme", "govuk"))))
        add(f, "theme", "Look:", look, "Light follows the GOV.UK Design System: high contrast, plain type. "
            "Dark is easier on the eyes in a dim room. Takes effect when PageTurner is next started.")
        check(f, "audio_cues", "Play a sound for problems and word-list matches", "Keep off in quiet reading rooms.")
        check(f, "suggest_items", "Suggest when a page looks like the cover of a new item",
              "Only a suggestion: you choose whether to start an item there.")
        check(f, "pdf_notes", "Put my notes and pins in the exported PDF",
              "Adds numbered markers to the pages and a page of notes. The photos are not changed.")
        add(f, "archive_name", "Archive name:", QLineEdit(c.get("archive_name", "")),
            "Put at the start of copied citations, e.g. TNA. Leave empty for none.")
        add(f, "citation_format", "Citation layout:", QLineEdit(c.get("citation_format", "")),
            "Comma-separated parts using {archive}, {reference}, {title}, {item} and {images}. Empty parts are left out.")
        tabs.addTab(page, "General")

        # ---- Phone
        page, f = form()
        cam = QComboBox()
        cam.addItems(["Pixel Camera", "Open Camera"])
        cam.setCurrentIndex(0 if c.get("camera_app") == "pixel" else 1)
        add(f, "camera_app", "Camera app:", cam, "Which camera app is used on the phone.")
        self.camdir = add(f, "camera_dir", "Phone photo folder:", QLineEdit(c.get("camera_dir", "")),
                          "Where the camera app saves photos on the phone.")
        cam.currentIndexChanged.connect(lambda i: self.camdir.setText("/sdcard/DCIM/Camera" if i == 0 else "/sdcard/DCIM/OpenCamera"))
        sh = QComboBox()
        sh.addItems(["Volume button (recommended)", "Tap the screen"])
        sh.setCurrentIndex(0 if c.get("shutter") != "tap" else 1)
        add(f, "shutter", "Take photos by:", sh, "How the app presses the shutter on the phone.")
        add(f, "shutter_key", "Button key code:", num("shutter_key", 0, 400, 1, 0), "24 = volume up, 27 = camera button.")
        tap = QLineEdit(", ".join(str(v) for v in c.get("shutter_tap", [540, 2400])))
        add(f, "shutter_tap", "Tap position (x, y):", tap, "Screen position of the shutter button, used with 'Tap the screen'.")
        # viewfinder
        vf = QWidget()
        vl = QHBoxLayout(vf)
        vl.setContentsMargins(0, 0, 0, 0)
        self.vf_label = QLabel(self._vf_text(c.get("viewfinder_rect")))
        self.vf_label.setObjectName("muted")
        fb = QPushButton("Find camera picture")
        fb.setToolTip("Look at the phone screen and find the 4:3 camera picture, so only that is shown and watched.")
        fb.clicked.connect(self._find_vf)
        rb = QPushButton("Reset")
        rb.clicked.connect(lambda: self._set_vf(None))
        vl.addWidget(self.vf_label, 1)
        vl.addWidget(fb)
        vl.addWidget(rb)
        f.addRow("Camera picture:", vf)
        self.vf_preview = QLabel()
        self.vf_preview.setFixedHeight(220)
        f.addRow("", self.vf_preview)
        self.vf_value = c.get("viewfinder_rect")
        add(f, "adb_path", "adb program:", QLineEdit(c.get("adb_path", "adb")), "Path to adb.exe (Android platform-tools). Leave as 'adb' to find it automatically: on the PATH, in the "
            "Android SDK, or an unzipped platform-tools folder in Downloads, Desktop or Documents.")
        add(f, "serial", "Phone serial (optional):", QLineEdit(c.get("serial", "")), "Only needed when more than one phone is plugged in.")
        check(f, "phone_banner", "Show the status banner on the phone too (needs Tasker)",
              "A coloured strip over the camera app with the same message as the banner here: green = turn the page, "
              "blue = ready, white = taking the photo, amber / red = look at the screen. Set up once in Tasker: see Help, Phone banner.")
        tabs.addTab(page, "Phone")

        # ---- Checks
        page, f = form()
        check(f, "check_framing", "Warn when the page is cut off at an edge", "A red problem: the page runs off the photo.")
        check(f, "check_obstruction", "Warn when something covers the page", "A red problem: e.g. a hand left over the page.")
        check(f, "check_blur", "Warn when the text looks blurry", "An amber warning; the text is not read until it is kept or retaken.")
        check(f, "check_duplicate", "Warn when a page looks the same as the one before", "An amber warning: the page may not have been turned.")
        f.addRow(QLabel(""))
        check(f, "pause_on_problem", "Pause automatic photos after a red problem",
              "Stops so the page can be retaken straight away. Recommended.")
        check(f, "pause_on_warning", "Also pause after an amber warning", "Usually off, so amber warnings don't interrupt.")
        check(f, "wait_for_whole_page", "Wait until the whole page is in view before taking the photo",
              "In automatic mode, hold the shutter while the live picture shows the page cut off (up to 8 seconds).")
        check(f, "wait_for_turn", "Wait while the page has not been turned (up to 8 seconds)",
              "In Auto, if the live picture still shows the page just photographed (you moved it but didn't turn it), "
              "wait instead of taking it again.")
        tabs.addTab(page, "Checks")

        # ---- Text reading
        page, f = form()
        eng = QComboBox()
        eng.addItems(["rapidocr", "windows"])
        eng.setCurrentText(c.get("ocr_engine", "rapidocr"))
        add(f, "ocr_engine", "Text reader:", eng, "rapidocr works offline and is tested. 'windows' needs: pip install winocr.")
        add(f, "ocr_max_side", "Reading size (pixels):", num("ocr_max_side", 800, 4000, 100, 0),
            "Bigger reads small print better but is slower.")
        add(f, "ocr_rot180_conf", "Upside-down check below:", num("ocr_rot180_conf", 0, 1, 0.05),
            "If the reading confidence is below this, the page is also tried upside down.")
        installed = deep_read.engine_paths(c) is not None
        dr = check(f, "deep_read", "Deep read the hard-to-read parts in the background (better for handwriting)",
                   "A slower reader (Qwen3-VL 2B) reads again the parts the fast reader struggled with — mostly "
                   "handwriting and form entries. It only works when the fast reader is idle and at low priority, so "
                   "pages are still read straight away. Finds it makes that the fast reader missed pop up.")
        dr.setChecked(bool(c.get("deep_read", True)))
        other = check(f, "deep_read_other", "When the open piece is done, deep read other pieces",
                      "Uses the computer while it would otherwise be idle. The open piece always goes first.")
        other.setChecked(bool(c.get("deep_read_other", True)))
        cores = os.cpu_count() or 4
        thr = QSpinBox()
        thr.setRange(1, max(1, cores))
        thr.setValue(int(c.get("deep_read_threads") or deep_read.default_threads()))
        thr.setSuffix(f" of {cores} processor threads")
        add(f, "deep_read_threads", "Deep read uses:", thr,
            "How much of the computer the deep read may use. More is faster but leaves less for everything else; "
            "it always runs at the lowest priority. Takes effect next time PageTurner starts.")
        if not installed:
            note = QLabel(f"<span style='color:{theme.LEVELS['check'][0]}'>The deep reader is not installed. Run "
                          "<b>python tools/get_deep_reader.py</b> (downloads about 2.3 GB) and restart.</span>")
            note.setWordWrap(True)
            f.addRow("", note)
            dr.setEnabled(False)
            thr.setEnabled(False)
        self.words = QLineEdit(c.get("word_list", ""))
        f.addRow("Word list (CSV):", _path_row(self.words, "Word list", False, "CSV (*.csv)"))
        self.words.setToolTip("Names and words to look for. See word_list_template.csv for the columns.")
        self.files = QLineEdit(c.get("file_list", ""))
        f.addRow("File list (Excel):", _path_row(self.files, "Order plan spreadsheet", False, "Excel (*.xlsx)"))
        self.files.setToolTip("Optional spreadsheet with a 'Reference' column; its entries appear in the Piece box.")
        tabs.addTab(page, "Text reading")

        # ---- Names and translation
        page, f = form()
        fn = check(f, "find_names", "Find people, places, organisations and dates in the background",
                   "For Analysis: Names, Network and searching by meaning. Runs on this computer, when it has nothing else to read.")
        fn.setChecked(bool(c.get("find_names", True)))
        note = QLabel("French and German are translated on this computer. For other languages you can add a <b>DeepL</b> key (a free one is "
                      "called DeepL API Free). A page's text is sent to DeepL only when you press <b>Send to DeepL</b>.")
        note.setWordWrap(True)
        f.addRow(note)
        self.deepl = QLineEdit()
        self.deepl.setEchoMode(QLineEdit.EchoMode.Password)
        self.had_key = bool(secret.load("deepl"))
        self.deepl.setPlaceholderText("A key is saved. Type a new one to replace it" if self.had_key else "Paste your key here")
        add(f, "deepl_key", "DeepL key:", self.deepl, "Kept on this computer, encrypted for your Windows account. It is not in the settings files.")
        self.forget = QCheckBox("Forget the saved key")
        self.forget.setVisible(self.had_key)
        f.addRow("", self.forget)
        tabs.addTab(page, "Names and translation")

        # ---- Advanced
        page, f = form()
        note = QLabel("These control automatic photos. Change them only if photos are taken too early, too late or not at all.")
        note.setWordWrap(True)
        note.setObjectName("muted")
        f.addRow(note)
        add(f, "motion_threshold", "Movement that counts as a page turn:", num("motion_threshold", 0.5, 60, 0.5),
            "Raise (10-15) if shadows or bumps cause extra photos.")
        add(f, "still_threshold", "Still when movement is below:", num("still_threshold", 0.1, 20, 0.1),
            "How steady the picture must be.")
        add(f, "still_seconds", "Stay still for (seconds):", num("still_seconds", 0.2, 10, 0.1),
            "Raise if your hand is still in the photo.")
        add(f, "cooldown", "Wait after each photo (seconds):", num("cooldown", 0, 10, 0.1), "Ignore the camera for this long after a photo.")
        add(f, "min_sharpness", "Blurry below sharpness:", num("min_sharpness", 0, 1000, 5, 0), "Lower if sharp pages are called blurry.")
        add(f, "duplicate_threshold", "Duplicate below difference:", num("duplicate_threshold", 0, 10, 0.05),
            "Lower if different pages are called duplicates.")
        add(f, "live_same_percent", "Live view: same page at (% alike):", num("live_same_percent", 20, 99, 5, 0),
            "The live picture is compared with the last page photographed. At this % alike or more the outline turns "
            "amber: the page has not been turned. Raise it if turned pages still show amber; lower it if an unturned "
            "page shows green.")
        mc = QLineEdit(", ".join(f"{v:g}" for v in c.get("motion_crop", [0, 0, 0, 0])))
        add(f, "motion_crop", "Screen margins L, T, R, B:", mc,
            "Used when the camera picture cannot be found: parts of the phone screen to ignore (fractions 0-0.45).")
        add(f, "photo_timeout", "Give up waiting for a photo after (s):", num("photo_timeout", 5, 120, 1, 0), "")
        tabs.addTab(page, "Advanced")

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        exp = bb.addButton("Save and export to config.json", QDialogButtonBox.ButtonRole.ActionRole)
        exp.setToolTip(f"Save, then also write these settings to <b>{SHARED_PATH.name}</b> in the PageTurner folder. "
                       "That file is the starting settings for a new copy of PageTurner (e.g. on another computer). "
                       "Folders, word and file list paths, the phone serial and window sizes are left out.")
        exp.clicked.connect(lambda: self._save(export=True))
        lay.addWidget(bb)

    # ------------------------------------------------------------ viewfinder
    def _vf_text(self, r):
        return "Found automatically each session" if not r else f"Set: top {r[1]:.0%} / bottom {r[3]:.0%} of the screen trimmed"

    def _set_vf(self, r):
        self.vf_value = r
        self.vf_label.setText(self._vf_text(r))
        if r is None:
            self.vf_preview.clear()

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
        old_base, old_dir = c.get("base_dir"), c.get("camera_dir")
        c["base_dir"], c["backup_dir"] = base, self.backup.text().strip()
        for k in ("auto_crop", "audio_cues", "check_framing", "check_obstruction", "check_blur", "check_duplicate",
                  "pause_on_problem", "pause_on_warning", "wait_for_whole_page", "wait_for_turn", "phone_banner", "deep_read", "deep_read_other",
                  "suggest_items", "pdf_notes", "find_names"):
            c[k] = w[k].isChecked()
        try:
            if self.deepl.text().strip() or self.forget.isChecked():
                secret.save("deepl", self.deepl.text().strip())
        except (OSError, AttributeError) as e:
            QMessageBox.warning(self, "Settings", f"The DeepL key could not be saved ({e}).")
        c["deep_read_threads"] = int(w["deep_read_threads"].value())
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
        new_theme = w["theme"].currentData()
        if new_theme != c.get("theme", "govuk"):
            c["theme"] = new_theme
            QMessageBox.information(self, "Look", "The new look will be used next time PageTurner is started.")
        c["adb_path"] = w["adb_path"].text().strip() or "adb"
        c["serial"] = w["serial"].text().strip()
        save_cfg(c)
        self.ctl.names.changed()
        self.ctl.eng.vf = None
        if self.words.text().strip() and self.words.text().strip() != (c.get("word_list") or "") or \
           (self.words.text().strip() and not self.ctl.hub.terms):
            self.ctl.load_word_list(self.words.text().strip())
        if self.files.text().strip() and self.files.text().strip() != (c.get("file_list") or ""):
            self.ctl.load_file_list(self.files.text().strip())
        if c["camera_dir"] != old_dir:
            def refresh():
                try:
                    self.ctl.eng.known = self.ctl.eng.phone.list_photos()
                except PhoneError:
                    pass
            threading.Thread(target=refresh, daemon=True).start()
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
