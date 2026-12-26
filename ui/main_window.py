"""Main window: header (logo, piece, tabs, menu), the status banner, and the workspaces."""
from PySide6.QtCore import QByteArray, QSize, Qt, QTimer
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QCompleter, QDialog, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QMainWindow, QMenu, QProgressBar, QPushButton, QStackedWidget, QTextBrowser,
                               QToolButton, QVBoxLayout, QWidget)

from settings import VERSION, save_cfg
from ui import icons, theme
from ui.help import help_html
from ui.settings_dialog import SettingsDialog
from ui.widgets.banner import Banner
from ui.widgets.filmstrip import ThumbCache
from ui.widgets.notes_panel import ask_item
from ui.widgets.toast import Toast
from ui.workspaces import WORKSPACES


class MainWindow(QMainWindow):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setWindowTitle(f"PageTurner {VERSION}" + ("  (demo)" if ctl.demo else ""))
        self.setWindowIcon(QApplication.windowIcon())
        self.setMinimumSize(1280, 720)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)          # so the window itself can take focus from text boxes
        self.thumbs = ThumbCache(self)
        self.page_dlg = None
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        # ---------------- header
        head = QFrame()
        head.setObjectName("header")
        head.setFixedHeight(56)
        hl = QHBoxLayout(head)
        hl.setContentsMargins(14, 4, 14, 4)
        hl.setSpacing(12)
        logo = QLabel()
        if theme.LOGO.exists():
            logo.setPixmap(QPixmap(str(theme.LOGO)).scaled(42, 42, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        hl.addWidget(logo)
        name = QLabel("page<span style='color:%s'>turner</span>" % theme.BRAND)
        name.setStyleSheet("font-size: 15pt; font-weight: 800;")
        hl.addWidget(name)
        hl.addSpacing(16)
        bl = QLabel("Piece:")
        bl.setObjectName("muted")
        hl.addWidget(bl)
        self.book = QComboBox()
        self.book.setObjectName("book")
        self.book.setEditable(True)
        self.book.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.book.lineEdit().setPlaceholderText("Type the piece reference\u2026")
        self.book.setToolTip("<b>The piece you are photographing</b> (the reference you ordered, e.g. ABC 12/345; the items "
                             "are the documents inside it).<br>Type its reference and press Enter, or pick one from the list. "
                             "Pages are saved as REFERENCE_0001.jpg in a folder of the same name.")
        self.book.lineEdit().returnPressed.connect(self._book_entered)
        self.book.activated.connect(self._book_picked)
        self.book.lineEdit().editingFinished.connect(self._book_entered)
        # long labels (reference + title): always show the start (e.g. "ABC 12..."), in the box and in the list
        self.book.view().setTextElideMode(Qt.TextElideMode.ElideRight)
        self.book.currentIndexChanged.connect(lambda _i: self._book_to_start())
        self.book.lineEdit().editingFinished.connect(self._book_to_start)
        hl.addWidget(self.book)
        hl.addSpacing(18)
        self.tabs = QButtonGroup(self)
        self.workspaces = []
        self.stack = QStackedWidget()
        for i, cls in enumerate(WORKSPACES):
            b = QPushButton(cls.title)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setToolTip(cls.tooltip)
            self.tabs.addButton(b, i)
            hl.addWidget(b)
        self.tabs.idClicked.connect(self.show_workspace)
        hl.addStretch()
        # outside Capture, "the phone is not connected" is only a small chip here, not a banner over the pages
        self.phone_hdr = QPushButton()
        self.phone_hdr.setObjectName("chip")
        self.phone_hdr.setToolTip("Click to check the phone again")
        self.phone_hdr.clicked.connect(self._phone_clicked)
        self.phone_hdr.hide()
        hl.addWidget(self.phone_hdr)
        self._last_step = None
        self.busy_lbl = QLabel()
        self.busy_lbl.setObjectName("muted")
        self.busy_bar = QProgressBar()
        self.busy_bar.setFixedWidth(120)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.hide()
        hl.addWidget(self.busy_lbl)
        hl.addWidget(self.busy_bar)
        self.ocr_lbl = QLabel()
        self.ocr_lbl.setObjectName("muted")
        self.ocr_lbl.setToolTip("Pages waiting to have their text read, and the word list in use")
        hl.addWidget(self.ocr_lbl)
        self.deep_lbl = QLabel()
        self.deep_lbl.setObjectName("muted")
        hl.addWidget(self.deep_lbl)
        menu_btn = QToolButton()
        menu_btn.setIcon(icons.icon("settings", theme.HEADER_TEXT, 22))
        menu_btn.setObjectName("headerbtn")
        menu_btn.setIconSize(QSize(22, 22))
        menu_btn.setMinimumSize(44, 38)
        menu_btn.setToolTip("Settings and tools")
        menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(menu_btn)
        m.addAction("Settings\u2026", self.open_settings)
        self.piece_action = m.addAction("This piece\u2026", self._piece_settings)
        self.redetect_action = m.addAction("Re-detect all pages\u2026", self._redetect)
        self.undo_redetect_action = m.addAction("Undo re-detect", ctl.undo_redetect)
        m.aboutToShow.connect(lambda: [a.setEnabled(bool(ctl.eng.prefix) and not ctl.redetecting) for a in
                                       (self.piece_action, self.redetect_action, self.undo_redetect_action)])
        m.addSeparator()
        m.addAction("Load word list (CSV)\u2026", self._load_words)
        m.addAction("Load file list (Excel)\u2026", self._load_files)
        m.addAction("Save blank word list and file list templates\u2026", self._save_templates)
        m.addSeparator()
        m.addAction("Open camera on phone", ctl.launch_camera)
        m.addAction("Test the shutter", ctl.test_shutter)
        m.addAction("Read text on unread pages", lambda: ctl.ocr_backlog())
        m.addAction("Back up now", ctl.sync_backup)
        self.leaving_action = m.addAction("Before you leave\u2026", self._leaving_check)
        m.aboutToShow.connect(lambda: self.leaving_action.setEnabled(bool(ctl.eng.prefix) and not ctl.redetecting))
        m.addAction("Copy citation\tCtrl+Shift+C", self.copy_citation)
        m.addAction("Open the piece's folder", ctl.open_folder)
        menu_btn.setMenu(m)
        hl.addWidget(menu_btn)
        help_btn = QPushButton()
        help_btn.setIcon(icons.icon("help", theme.HEADER_TEXT, 22))
        help_btn.setObjectName("headerbtn")
        help_btn.setIconSize(QSize(22, 22))
        help_btn.setMinimumSize(44, 38)
        help_btn.setToolTip("Help: how to use PageTurner, what the colours mean, keyboard keys (F1)")
        help_btn.clicked.connect(self.quick_start)
        hl.addWidget(help_btn)
        lay.addWidget(head)

        # ---------------- banner + workspaces
        self.banner = Banner()
        lay.addWidget(self.banner)
        for cls in WORKSPACES:
            w = cls(ctl, self)
            self.workspaces.append(w)
            self.stack.addWidget(w)
        lay.addWidget(self.stack, 1)
        self.toast = Toast(root)
        self.tabs.button(0).setChecked(True)
        self.current = 0

        # ---------------- signals
        ctl.step.connect(self._step)
        ctl.book_changed.connect(self._book_changed)
        ctl.files_loaded.connect(lambda _f: self._fill_books())
        ctl.ocr_queue.connect(self._ocr_info)
        ctl.deep_queue.connect(self._deep_info)
        self.deep_finds = None
        ctl.deep_found.connect(self._deep_found)
        ctl.busy.connect(self._busy)
        ctl.toast.connect(lambda msg, cb: self.toast.show_message(msg, cb, "Undo" if "discarded" in msg else "Open folder"))
        self._shortcuts()
        g = ctl.cfg.get("window_geometry")
        if g:
            self.restoreGeometry(QByteArray.fromBase64(g.encode()))

    # ------------------------------------------------------------ workspaces
    def workspace(self, title):
        return next(w for w in self.workspaces if w.title == title)

    def show_workspace(self, i):
        if i == self.current:
            return
        self.workspaces[self.current].deactivated()
        self.current = i
        self.ctl.follow_latest = i == 0           # Capture follows new pages; Review/Analysis stay where you are
        if i == 0 and self.ctl.missed_latest and self.ctl.pages:
            self.ctl.missed_latest = False
            self.ctl.select(max(self.ctl.pages))
        self.stack.setCurrentIndex(i)
        self.tabs.button(i).setChecked(True)
        self.workspaces[i].activated()
        if self._last_step:
            self._step(self._last_step)

    def open_page(self, keys, index, focus=-1, follow=False, extra=None):
        """The big page viewer: photo and text side by side, moving through `keys` [(piece, page)]."""
        from ui.widgets.page_panel import PageDialog
        if self.page_dlg is None:
            self.page_dlg = PageDialog(self.ctl, self)
        self.page_dlg.open(keys, index, focus=focus, follow=follow, extra=extra)

    def open_review(self, crop=False):
        self.show_workspace(1)
        if crop:
            QTimer.singleShot(50, self.workspace("Review").start_crop)

    # ------------------------------------------------------------ book box
    def focus_book(self):
        self.show_workspace(0)
        self.book.setFocus()
        self.book.lineEdit().selectAll()
        self.toast.show_message("Type the piece's reference, then press Enter")

    def _book_to_start(self):
        """Scroll the piece box back to the beginning of its text (Qt leaves it at the end, hiding the reference)."""
        def go():
            le = self.book.lineEdit()
            if not (le.hasFocus() and le.isModified()):      # never while the person is typing in it
                le.setCursorPosition(0)
        QTimer.singleShot(0, go)

    def _fill_books(self):
        cur = self.book.currentText()
        self.book.blockSignals(True)
        self.book.clear()
        for label, ref in self.ctl.file_entries():
            self.book.addItem(label, ref)
        self.book.setEditText(self.ctl.eng.prefix or cur)
        comp = QCompleter([self.book.itemText(i) for i in range(self.book.count())], self.book)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        self.book.setCompleter(comp)
        self.book.blockSignals(False)
        self._book_to_start()

    def _book_entered(self):
        t = self.book.currentText().strip()
        idx = self.book.findText(t)
        ref = self.book.itemData(idx) if idx >= 0 else t
        if ref:
            self.ctl.set_book(ref)

    def _book_picked(self, i):
        ref = self.book.itemData(i)
        if ref:
            self.ctl.set_book(ref)
            self.setFocus()

    def _book_changed(self, prefix):
        if self.book.findText(self.book.currentText()) < 0:      # keep a picked file-list label as it is
            self.book.setEditText(prefix)
        if self.book.lineEdit().hasFocus():
            self.setFocus()
        self._book_to_start()             # done typing: Space, P, R... now work at once instead of typing into the box
        self.setWindowTitle(f"PageTurner {VERSION} \u2014 {prefix}" + ("  (demo)" if self.ctl.demo else ""))

    def _phone_clicked(self):
        import threading
        threading.Thread(target=self.ctl.eng.preflight, daemon=True).start()
        self.toast.show_message("Checking the phone\u2026", ms=2500)

    # ------------------------------------------------------------ banner
    def _step(self, s):
        ctl = self.ctl
        self._last_step = s
        k, level = s["key"], s["level"]
        small = k in ("phone", "camera") and self.current != 0
        self.phone_hdr.setText("Phone not connected" if k == "phone" else "Camera app closed")
        self.phone_hdr.setVisible(small)
        self.banner.setVisible(not small)
        acts = []
        if k == "problem":
            n = s["page"]
            acts = [("Keep anyway", lambda: ctl.keep(n), ""), (f"\u21ba  Retake page {n}", lambda: ctl.retake(n), "strong")]
        elif level == "check" and s.get("page"):
            n = s["page"]
            acts = [("It's fine", lambda: ctl.keep(n), ""), ("Retake", lambda: ctl.retake(n), "")]
        elif k == "retake":
            acts = [("Cancel retake", ctl.eng.cancel_retake, "")]
        elif k == "phone":
            acts = [("Check again", self._phone_clicked, "")]
        elif k == "camera":
            acts = [("Open camera", ctl.launch_camera, "")]
        elif k == "no_book":
            acts = [("Type the piece reference", self.focus_book, "")]
        self.banner.set_state(level, s["banner"], acts, s.get("detail", ""))
        if k == "problem" and not self.isActiveWindow():
            QApplication.alert(self, 0)

    def _ocr_info(self, pending, terms):
        # just a busy sign: what was read and matched is in the page text and the Analysis tab
        self.ocr_lbl.setText(f"Reading text\u2026 {pending}" if pending else "")
        self.ocr_lbl.setToolTip(f"{pending} page(s) waiting to have their text read. "
                                + (f"Word list: {terms} terms." if terms else "No word list loaded."))

    def _deep_info(self, pending, state):
        from ui.widgets.deep_finds import deep_status_text
        self.deep_lbl.setText(deep_status_text(pending, state))
        self.deep_lbl.setToolTip(
            "The deep read has stopped; see the activity list. Restart PageTurner to try again." if state == "stopped" else
            f"{pending} hard-to-read area(s) waiting for the deep read: a slower reader that is better at handwriting. "
            "It works in the background when the fast reader is idle, using a capped share of the computer "
            "(Settings → Text reading).")

    def _deep_found(self, prefix, n, terms):
        from ui.widgets.deep_finds import DeepFinds
        if self.deep_finds is None:
            self.deep_finds = DeepFinds(self.ctl, self)
        self.deep_finds.add(prefix, n, terms)

    def _busy(self, text, done, total):
        if total:
            self.busy_lbl.setText(text)
            self.busy_bar.setMaximum(total)
            self.busy_bar.setValue(done)
            self.busy_bar.show()
        else:
            self.busy_lbl.setText("")
            self.busy_bar.hide()

    # ------------------------------------------------------------ dialogs
    def open_settings(self):
        SettingsDialog(self.ctl, self).exec()
        for ws in self.workspaces:                  # e.g. text reading turned on/off there
            if hasattr(ws, "actions"):
                ws.actions._load()

    def _load_words(self):
        p, _ = QFileDialog.getOpenFileName(self, "Word list", "", "CSV (*.csv);;All files (*.*)")
        if p:
            self.ctl.load_word_list(p)

    def _load_files(self):
        p, _ = QFileDialog.getOpenFileName(self, "Order plan spreadsheet", "", "Excel (*.xlsx);;All files (*.*)")
        if p:
            self.ctl.load_file_list(p)

    def _save_templates(self):
        import shutil
        from pathlib import Path
        d = QFileDialog.getExistingDirectory(self, "Save the templates in which folder?")
        if not d:
            return
        app = Path(__file__).resolve().parent.parent
        done = []
        for name in ("word_list_template.csv", "file_list_template.xlsx"):
            src, dst = app / name, Path(d) / name
            if src.exists():
                if dst.exists() and dst.resolve() != src.resolve():
                    dst = dst.with_name(dst.stem + "_new" + dst.suffix)
                if dst.resolve() != src.resolve():
                    shutil.copy2(src, dst)
                done.append(dst.name)
        self.toast.show_message(f"Saved {' and '.join(done)}. Fill them in, then use Load from this menu.")

    def quick_start(self):
        d = QDialog(self)
        d.setWindowTitle("PageTurner - help")
        d.resize(780, 760)
        l = QVBoxLayout(d)
        t = QTextBrowser()
        t.setOpenExternalLinks(True)
        t.setHtml(help_html())
        t.setStyleSheet("border: none;")
        l.addWidget(t)
        b = QPushButton("Close")
        b.setObjectName("primary")
        b.clicked.connect(d.accept)
        l.addWidget(b)
        d.exec()

    # ------------------------------------------------------------ this piece
    def _piece_settings(self):
        from ui.piece_dialog import PieceDialog
        PieceDialog(self.ctl, self).exec()

    def _redetect(self):
        from ui.piece_dialog import RedetectDialog
        RedetectDialog(self.ctl, self).exec()

    def _leaving_check(self):
        from ui.leaving_dialog import LeavingDialog
        self.workspace("Review").notes.flush()
        LeavingDialog(self.ctl, self).exec()

    def copy_citation(self):
        """Copy a reference for the selected page (in Review, for all the pages selected there)."""
        numbers = self.workspace("Review").grid.selected_pages() if self.current == 1 else []
        text = self.ctl.citation_for(numbers if len(numbers) > 1 else [self.ctl.sel])
        if text:
            QApplication.clipboard().setText(text)
            self.toast.show_message(f"Copied: {text}")

    def _find(self):
        if self.current == 1:
            self.workspace("Review").find.focus()
        else:
            self.show_workspace(2)
            self.workspace("Analysis").find()

    def _start_item(self):
        if self.current == 1:
            self.workspace("Review").notes.start_item()
        elif self.ctl.page(self.ctl.sel):
            ask_item(self.ctl, self.ctl.sel, self)

    def _delete(self):
        """Delete removes the selected pin when you are working with pins, otherwise discards the page."""
        if self.current == 1:
            review = self.workspace("Review")
            if QApplication.focusWidget() in (review.notes.pins, review.view) and review.notes.delete_current_pin():
                return
        self.ctl.discard(self.ctl.sel)

    # ------------------------------------------------------------ keys
    def _typing(self):
        w = QApplication.focusWidget()
        from PySide6.QtWidgets import QAbstractSpinBox, QLineEdit, QTextEdit
        return isinstance(w, (QLineEdit, QTextEdit, QAbstractSpinBox))

    def _shortcuts(self):
        ctl = self.ctl

        def key(seq, fn, typing_ok=False):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.activated.connect(lambda: None if (not typing_ok and self._typing()) else fn())

        def space():
            s = ctl.compute_step()["key"]
            if s == "paused":
                ctl.resume()
            elif s == "problem":
                ctl.retake(ctl.problem)
            else:
                ctl.take_photo()
        key("Space", space)
        key("P", lambda: ctl.toggle_pause() if ctl.eng.running else ctl.start_capture())
        key("R", lambda: (ctl.eng.cancel_retake(), ctl._emit_step(force=True)) if ctl.eng.retake and not ctl.problem
            else ctl.retake(ctl.problem or ctl.sel))
        key("K", lambda: ctl.keep(ctl.problem or ctl.sel))
        key("Delete", self._delete)
        key("N", lambda: ctl.next_issue())
        key("Left", lambda: ctl.step_page(-1))
        key("Right", lambda: ctl.step_page(1))
        key("Ctrl+F", self._find, typing_ok=True)
        key("H", ctl.cycle_highlight)
        key("I", self._start_item)
        key("Ctrl+Shift+C", self.copy_citation, typing_ok=True)
        key("Ctrl+E", ctl.export, typing_ok=True)
        key("F1", self.quick_start, typing_ok=True)
        key("Escape", lambda: (self.setFocus(), self.workspace("Review").cancel_crop() if self.workspace("Review").cropping else None), typing_ok=True)
        for i in range(len(self.workspaces)):
            key(f"Ctrl+{i + 1}", lambda i=i: self.show_workspace(i), typing_ok=True)

    def closeEvent(self, e):
        self.workspace("Review").notes.flush()          # anything typed in the last moment
        if self.page_dlg:
            self.page_dlg.notes.flush()
        self.ctl.cfg["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode()
        save_cfg(self.ctl.cfg)
        self.ctl.shutdown()
        super().closeEvent(e)
