"""Main window: header (logo, piece, tabs, menu), the status banner, and the workspaces."""
import re
from pathlib import Path

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QComboBox, QCompleter, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QMainWindow, QMessageBox, QMenu, QProgressBar, QPushButton, QSizePolicy, QStackedWidget, QToolButton,
                               QVBoxLayout, QWidget)

from pageturner import leaving_check
from pageturner.findings import KINDS
from pageturner.pages import half, ranges
from pageturner.settings import VERSION, safe_prefix, save_cfg
from pageturner.ui import icons, theme
from pageturner.ui.guide import Guide
from pageturner.ui.help_dialog import HelpDialog
from pageturner.ui.redo_window import RedoWindow
from pageturner.ui.settings_dialog import LISTS, SettingsDialog
from pageturner.ui.up_to_date import AGAIN, UpToDateDialog
from pageturner.ui.widgets.banner import Banner
from pageturner.ui.widgets.common import name_buttons
from pageturner.ui.widgets.filmstrip import ThumbCache
from pageturner.ui.widgets.notes_panel import ask_item
from pageturner.ui.widgets.toast import Toast
from pageturner.ui.widgets.work_signs import WorkSigns
from pageturner.ui.workspaces import WORKSPACES
from pageturner.ui.workspaces.home import ANALYSIS, HOME


def in_order(path):
    """To sort file names as people do: photo 2 before photo 10."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", path.lower())]


class PieceBox(QComboBox):
    """The pieces of the file list. Without one its arrow says how to get one, as there is nothing to pick from."""
    add_list = Signal()

    def showPopup(self):
        if self.count():
            wide = self.view().sizeHintForColumn(0) + 40            # the whole names, though the box is narrow
            self.view().setMinimumWidth(max(self.width(), min(wide, self.window().width() - 40)))
            super().showPopup()
            return
        m = QMenu(self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        m.addAction("Add a file list (Excel), to pick pieces from here\u2026", self.add_list.emit)
        m.popup(self.mapToGlobal(self.rect().bottomLeft()))


class MainWindow(QMainWindow):
    def __init__(self, ctl):
        super().__init__()
        self.ctl = ctl
        self.setWindowTitle(f"PageTurner {VERSION}" + ("  (demo)" if ctl.demo else ""))
        self.setWindowIcon(QApplication.windowIcon())
        self.setMinimumSize(1240, 640)                           # a 1920 x 1080 laptop at 150% has 1280 x 720, less its taskbar
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)          # so the window itself can take focus from text boxes
        self.thumbs = ThumbCache(self)
        self.page_dlg = self.redo_win = None
        self.finding_dlg, self.last_subject = None, None       # last_subject: the one last written about
        self.closing = False                                     # close as soon as the photos on their way are saved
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
        name.setStyleSheet("font-size: 16pt; font-weight: 800;")
        hl.addWidget(name)
        hl.addSpacing(16)
        self.book_label = bl = QLabel("Piece")
        bl.setObjectName("bookLabel")
        hl.addWidget(bl)
        self.book = PieceBox()
        self.book.add_list.connect(self.open_lists)
        self.book.setObjectName("book")
        self.book.setEditable(True)
        self.book.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.book.lineEdit().setPlaceholderText("Type the piece reference\u2026")
        self.book.setToolTip("<b>The piece you are photographing</b> (the reference you ordered, e.g. ABC 12/345; the items "
                             "are the documents inside it).<br>Type its reference and press Enter, or pick one from your file list (the arrow). "
                             "Pages are saved as REFERENCE_0001.jpg in a folder of the same name.")
        self.book.lineEdit().returnPressed.connect(self._book_entered)
        self.book.activated.connect(self._book_picked)
        self.book.lineEdit().editingFinished.connect(self._book_left)
        # long labels (reference + title): always show the start (e.g. "ABC 12..."), in the box and in the list
        self.book.view().setTextElideMode(Qt.TextElideMode.ElideRight)
        self.book.currentIndexChanged.connect(lambda _i: self._book_to_start())
        self.book.lineEdit().editingFinished.connect(self._book_to_start)
        self.book.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.book.setMaximumWidth(620)
        bl.setBuddy(self.book)
        hl.addWidget(self.book, 100)                # takes the space there is (less when a progress bar is shown), and the tabs move along
        hl.addSpacing(18)
        self.tabs = QButtonGroup(self)
        self.workspaces = []
        self.stack = QStackedWidget()
        for i, cls in enumerate(WORKSPACES):
            b = QPushButton(cls.label)
            b.setObjectName("tab")
            b.setCheckable(True)
            b.setToolTip(cls.tooltip)
            self.tabs.addButton(b, i)
            hl.insertWidget(hl.indexOf(self.tabs.button(0)), b) if i == HOME else hl.addWidget(b)
        self.tabs.idClicked.connect(lambda i: self.show_home() if i == HOME else self.show_workspace(i))
        for w in (bl, self.book):                   # not on Home, which asks for the piece itself; the tabs stay where they are
            keeps = w.sizePolicy()
            keeps.setRetainSizeWhenHidden(True)
            w.setSizePolicy(keeps)
        hl.addStretch(1)
        self._last_step = None
        self.busy_lbl = QLabel()
        self.busy_lbl.setObjectName("muted")
        self.busy_bar = QProgressBar()
        self.busy_bar.setFixedWidth(100)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.hide()
        hl.addWidget(self.busy_lbl)
        hl.addWidget(self.busy_bar)
        self.work = WorkSigns(ctl)                 # cropping again, reading, deep read, names, translating: always the same width
        hl.addWidget(self.work)
        menu_btn = QToolButton()
        menu_btn.setIcon(icons.icon("settings", theme.HEADER_TEXT, 22))
        menu_btn.setObjectName("headerbtn")
        menu_btn.setIconSize(QSize(22, 22))
        menu_btn.setFixedSize(44, 40)
        menu_btn.setToolTip("Settings and tools")
        menu_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(menu_btn)
        m.addAction("Settings\u2026", self.open_settings)
        m.addAction(f"{LISTS}\u2026", self.open_lists)
        here = [m.addAction("This piece\u2026", self._piece_settings), m.addAction("Open the piece's folder", ctl.open_folder),
                m.addAction(f"{AGAIN}\u2026", self._again)]
        m.aboutToShow.connect(lambda: [a.setEnabled(bool(ctl.eng.prefix) and (not ctl.redetecting or a is here[2])) for a in here])
        menu_btn.setMenu(m)
        hl.addWidget(menu_btn)
        help_btn = QPushButton()
        help_btn.setIcon(icons.icon("help", theme.HEADER_TEXT, 22))
        help_btn.setObjectName("headerbtn")
        help_btn.setIconSize(QSize(22, 22))
        help_btn.setFixedSize(44, 40)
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
        self.deep_finds = None
        ctl.deep_found.connect(self._deep_found)
        ctl.busy.connect(self._busy)
        ctl.redo_started.connect(self.show_redoing)
        ctl.toast.connect(lambda msg, cb: self.toast.show_message(msg, cb, "Undo" if any(w in msg for w in ("discarded", "corrected", "split into")) else "Open folder"))
        self._shortcuts()
        name_buttons(self)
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
        if i != HOME:
            self.ctl.cfg["last_screen"] = i       # saved with the next change, or on closing
        if i == HOME and self.book.lineEdit().hasFocus():
            self._show_book()                     # a reference that is only half typed is not a piece
        for w in (self.book_label, self.book):
            w.setVisible(i != HOME)
        self.ctl.follow_latest = i == 0           # Capture follows new pages; Review/Analysis stay where you are
        if i == 0 and self.ctl.missed_latest and self.ctl.pages:
            self.ctl.missed_latest = False
            self.ctl.select(max(self.ctl.pages))
        self.stack.setCurrentIndex(i)
        self.tabs.button(i).setChecked(True)
        self.workspaces[i].activated()
        if self._last_step:
            self._step(self._last_step)
        elif i == HOME:
            self.banner.hide()

    def show_home(self):
        if self.current == HOME:
            self.workspaces[HOME].back()          # from choosing a piece to choosing what to do
        self.show_workspace(HOME)

    def open_page(self, keys, index, focus=-1, follow=False, extra=None):
        """The big page viewer: photo and text side by side, moving through `keys` [(piece, page)]."""
        from pageturner.ui.widgets.page_panel import PageDialog
        if self.page_dlg is None:
            self.page_dlg = PageDialog(self.ctl, self)
        self.page_dlg.open(keys, index, focus=focus, follow=follow, extra=extra)

    # ------------------------------------------------------------ findings
    def findings_dialog(self):
        if self.finding_dlg is None:
            from pageturner.ui.finding_dialog import FindingDialog
            self.finding_dlg = FindingDialog(self.ctl, self)
        return self.finding_dlg

    def add_finding(self, key, words="", sid=None):
        """Write down something found on a page. words: what to quote from it."""
        words = " ".join(words.split())
        words = words if len(words) <= 600 else ""
        sid = sid or self.last_subject or self.workspace("Analysis").findings.sid or self.ctl.findings.latest()
        self.findings_dialog().add(sid, {"date": self.ctl.date_for(*key, words), "place": self.ctl.place_for(*key, words), "text": f"\u201c{words}\u201d" if words else "",
                                                              "source": self.ctl.as_source(*key)})

    def show_subject(self, sid, view=1):
        analysis = self.workspace("Analysis")
        self.show_workspace(2)
        analysis.tabs.setCurrentWidget(analysis.findings)
        analysis.findings.q.clear()
        analysis.findings.show_subject(sid, view)
        analysis.findings.mark_dirty()

    def show_tag(self, tag):
        """The pages with a tag, one after another."""
        pages = self.ctl.pages_tagged(tag)
        if pages:
            self.open_page(pages, 0)
        else:
            self.toast.show_message(f"No page has the tag \u201c{tag}\u201d")

    def write_about(self, name):
        """The findings on a name: those there are, or a new subject linked to it."""
        ctl = self.ctl
        sid = next((s for s, d in ctl.subjects() if d["link"] and name.id in (n.id for n in ctl.linked_names(d["link"]))), None)
        if sid is None:
            there = ctl.subject(ctl.findings.find(name.label))
            called = name.label if not there or not there["link"] else f"{name.label} ({KINDS.get(name.kind, 'other').lower()})"     # that one is about something else
            sid = ctl.new_subject(called, name.kind, ctl.link_to(name))
            if sid and not ctl.subject(sid)["link"]:             # there was one called this, not linked to anything yet
                ctl.set_subject(sid, link=ctl.link_to(name))
        if sid:
            self.show_subject(sid, 0)

    def show_name(self, kind, label):
        """Show a name or a tag in Entities."""
        analysis = self.workspace("Analysis")
        self.show_workspace(2)
        analysis.tabs.setCurrentWidget(analysis.names)
        if not analysis.names.show_name(kind, label):
            self.toast.show_message(f"No page was found that mentions {label}")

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

    def _show_book(self):
        """The box always says which piece is open, however it was opened: as it is in the file list, or else as it was typed."""
        prefix = self.ctl.eng.prefix
        i = next((i for i in range(self.book.count()) if safe_prefix(self.book.itemData(i) or "").lower() == prefix.lower()), -1) if prefix else -1
        was = self.book.blockSignals(True)
        self.book.setCurrentIndex(i)
        self.book.setEditText(self.book.itemText(i) if i >= 0 else prefix)
        self.book.blockSignals(was)

    def _book_to_start(self):
        """Scroll the piece box back to the beginning of its text (Qt leaves it at the end, hiding the reference)."""
        def go():
            le = self.book.lineEdit()
            if not (le.hasFocus() and le.isModified()):      # never while the person is typing in it
                le.setCursorPosition(0)
        QTimer.singleShot(0, self, go)

    def _fill_books(self):
        cur = self.book.currentText()
        self.book.blockSignals(True)
        self.book.clear()
        for label, ref in self.ctl.file_entries():
            self.book.addItem(label, ref)
        self._show_book() if self.ctl.eng.prefix else self.book.setEditText(cur)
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

    def _book_left(self):
        """What was typed counts when you go on to something else, but not on the way Home, where the piece is asked for."""
        self._show_book() if self._pressing_home() else self._book_entered()

    def _pressing_home(self):
        b = self.tabs.button(HOME)
        return bool(QApplication.mouseButtons()) and b.rect().contains(b.mapFromGlobal(QCursor.pos()))

    def _book_picked(self, i):
        ref = self.book.itemData(i)
        if ref:
            self.ctl.set_book(ref)
            self.setFocus()

    def _book_changed(self, prefix):
        self._show_book()
        if self.book.lineEdit().hasFocus():
            self.setFocus()
        self._book_to_start()             # done typing: Space, P, R... now work at once instead of typing into the box
        self.setWindowTitle(f"PageTurner {VERSION} \u2014 {prefix}" + ("  (demo)" if self.ctl.demo else ""))

    def _phone_clicked(self):
        self.ctl.eng.check_phone()
        self.toast.show_message("Checking the phone\u2026", ms=2500)

    # ------------------------------------------------------------ banner
    def _step(self, s):
        ctl = self.ctl
        self._last_step = s
        k, level = s["key"], s["level"]
        # outside Capture the banner is about photos being taken while you look at other things: nothing about the phone
        self.banner.setVisible(self.current == 0 or (k == "no_book" and self.current != HOME) or (ctl.eng.running and k not in ("phone", "camera")))
        acts = []
        if k == "problem":
            n = s["page"]
            acts = [("Keep anyway", lambda: ctl.keep(n), ""), (f"\u21ba  Retake page {n}", lambda: ctl.retake(n), "strong")]
        elif k == "copy":
            n = s["page"]
            acts = [("Retake", lambda: ctl.retake(n), ""), ("Copy it again", lambda: ctl.copy_again(n), "strong")]
            if ctl.pages[n]["mtime"]:                              # a retake: the page it was to replace is still there
                acts.insert(0, ("Keep the old one", lambda: ctl.keep(n), ""))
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
        if level == "problem" and not self.isActiveWindow():
            QApplication.alert(self, 0)

    def _deep_found(self, prefix, n, terms):
        from pageturner.ui.widgets.deep_finds import DeepFinds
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
    def open_lists(self):
        self.open_settings(LISTS)

    def open_settings(self, at=""):
        SettingsDialog(self.ctl, self, at).exec()
        self.workspace("Capture").actions._load()           # e.g. two pages in one photo, changed there

    def _add_photos(self):
        """Photos taken with another camera, or before PageTurner was used."""
        files, _ = QFileDialog.getOpenFileNames(self, "Photos to add as new pages", "", "Photos (*.jpg *.jpeg *.png *.tif *.tiff)")
        if not files:
            return
        files.sort(key=in_order)
        two = bool(self.ctl.cfg.get("split_spread"))
        first = self.ctl.eng.counter
        last = first + len(files) * (1 + two) - 1
        if QMessageBox.question(self, "Add photos", f"Add {len(files)} photo{'s' if len(files) != 1 else ''} to {self.ctl.eng.prefix} as page{'s' if last > first else ''} "
                                f"{ranges(range(first, last + 1))}, in the order of their names?\n\n" + ("Each is split into two pages, as chosen on the Take photos screen. " if two else "")
                                + "They are cropped, checked and read like any other page. The files themselves are left as they are.") == QMessageBox.StandardButton.Yes:
            self.ctl.add_photos(files)

    def open_guide(self, which="photos"):
        Guide(which, self).exec()

    def quick_start(self):
        HelpDialog(self).exec()

    # ------------------------------------------------------------ this piece
    def _piece_settings(self):
        from pageturner.ui.piece_dialog import PieceDialog
        PieceDialog(self.ctl, self).exec()

    def _split_suggested(self):
        ns = self.ctl.suggested()
        if ns and QMessageBox.question(
                self, "Split pages that look like two", f"Split {'this page' if len(ns) == 1 else f'these {len(ns)} pages'} into two: "
                f"{', '.join(map(str, ns))}?\n\nPage {ns[0]}, for example, becomes {half(ns[0], 1)} and {half(ns[0], 2)}. No other page changes its number.") == QMessageBox.StandardButton.Yes:
            self.ctl.split_suggested()

    def show_redoing(self):
        if self.redo_win is None:
            self.redo_win = RedoWindow(self.ctl, self)
        self.redo_win.open_now()

    def _again(self):
        """Which pages to do again. While pages are being cropped nothing can be added, so then it is how far that is."""
        s = self.ctl.redo_state()
        if s and s["step"] != "read":
            self.show_redoing()
            return
        d = UpToDateDialog(self.ctl, self)
        d.exec()
        d.deleteLater()
        if d.see_progress:
            self.show_redoing()

    def finished(self):
        """"I've finished": is everything saved, and is there a page to take again? Then a PDF, if you want one."""
        from pageturner.ui.leaving_dialog import LeavingDialog
        if self.ctl.redetecting:
            self.toast.show_message("Please wait: pages are still being cropped.")
            return
        if self.ctl.eng.running:
            self.ctl.stop_capture()
        self.workspace("Review").notes.flush()
        d = LeavingDialog(self.ctl, self)
        d.exec()
        d.deleteLater()
        if d.go:
            self.go_to(*d.go)

    def go_to(self, piece, n):
        """Show a page of any piece, where it can be taken again."""
        self.show_workspace(0)
        self.workspace("Review").go_to(piece, n)

    def choose_backup(self, parent=None):
        """Ask for the folder for the second copy. Returns whether one was chosen; copying what there is, is up to the caller."""
        folder = QFileDialog.getExistingDirectory(parent or self, "Choose a folder for the second copy of your photos")
        if not folder:
            return False
        if leaving_check.inside(folder, self.ctl.cfg["base_dir"]):
            QMessageBox.warning(parent or self, "Backup folder", "Your photos are in that folder already, so it would not be a second copy. Choose a folder in another "
                                "place, for example on a USB stick.")
            return False
        self.ctl.set_option("backup_dir", str(Path(folder)))
        return True

    def copy_citation(self):
        """Copy a reference for the selected page (in Review, for all the pages selected there)."""
        numbers = self.workspace("Review").grid.selected_pages() if self.current == 1 else []
        text = self.ctl.citation_for(numbers if len(numbers) > 1 else [self.ctl.sel])
        if text:
            QApplication.clipboard().setText(text)
            self.toast.show_message(f"Copied: {text}")

    def _find(self):
        if self.current == 0:
            self.workspace("Capture").open_find()
        elif self.current == 1:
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
        """Delete removes the selected pin when you are working with pins, otherwise discards the page. In Analysis no page is chosen: there
        it is only for the list of findings."""
        if self.current == HOME:
            return
        if self.current == ANALYSIS:
            self.workspace("Analysis").delete_key()
            return
        if self.current == 1:
            review = self.workspace("Review")
            if QApplication.focusWidget() in (review.notes.pins, review.view) and review.notes.delete_current_pin():
                return
        self.ctl.discard(self.ctl.sel)

    # ------------------------------------------------------------ keys
    def _typing(self):
        w = QApplication.focusWidget()
        from PySide6.QtWidgets import QAbstractSpinBox, QLineEdit, QPlainTextEdit, QTextEdit
        return isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox))

    def _shortcuts(self):
        ctl = self.ctl

        def key(seq, fn, typing_ok=False, page=False):
            """page: it does something to the page chosen in Capture and Review, which cannot be seen in Analysis and Home: there it does nothing."""
            if page:
                fn = (lambda act: lambda: act() if self.current not in (ANALYSIS, HOME) else None)(fn)
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.ShortcutContext.WindowShortcut)
            sc.setAutoRepeat(seq in ("Left", "Right"))            # Space or Del held a moment too long must not do it again
            sc.activated.connect(lambda: None if (not typing_ok and self._typing()) else fn())

        def space():
            if self.current in (ANALYSIS, HOME):                  # no photos are taken there: it presses the button the keyboard is on
                w = QApplication.focusWidget()
                if isinstance(w, QAbstractButton):
                    w.click()
                return
            s = ctl.compute_step()["key"]
            if s == "paused":
                ctl.resume()
            elif s in ("problem", "copy"):
                ctl.primary()
            else:
                ctl.take_photo()
        key("Space", space)
        key("P", lambda: ctl.toggle_pause() if ctl.eng.running else ctl.start_capture(), page=True)
        key("R", lambda: (ctl.eng.cancel_retake(), ctl._emit_step(force=True)) if ctl.eng.retake and not ctl.problem
            else ctl.retake(ctl.problem or ctl.sel), page=True)
        key("K", lambda: ctl.keep(ctl.problem or ctl.sel), page=True)
        key("Delete", self._delete)
        key("N", lambda: ctl.next_issue(), page=True)
        key("Left", lambda: ctl.step_page(-1), page=True)
        key("Right", lambda: ctl.step_page(1), page=True)
        key("Ctrl+F", self._find, typing_ok=True)
        key("H", ctl.cycle_highlight)
        key("I", self._start_item, page=True)
        key("Ctrl+Shift+C", self.copy_citation, typing_ok=True)
        key("Ctrl+E", ctl.export, typing_ok=True)
        key("F1", self.quick_start, typing_ok=True)
        key("Escape", lambda: self.workspaces[HOME].back() if self.current == HOME else (self.setFocus(), self.workspace("Review").view.draw_area(False), self.workspace("Review").cancel_crop() if self.workspace("Review").cropping else None), typing_ok=True)
        key("Ctrl+0", self.show_home, typing_ok=True)
        for i in range(HOME):
            key(f"Ctrl+{i + 1}", lambda i=i: self.show_workspace(i), typing_ok=True)

    # ------------------------------------------------------------ closing
    def _ask_unsaved(self, n):
        """Photos are still being copied. Returns "wait", "now" or "stay"."""
        box = QMessageBox(QMessageBox.Icon.Question, "Photos are still being saved",
                          f"{n} photo{'s are' if n != 1 else ' is'} still being copied from the phone.", parent=self)
        box.setInformativeText("If you close now, PageTurner copies them the next time the phone is connected. Until then they are only on the "
                               "phone: don't delete them there.")
        wait = box.addButton("Save them, then close", QMessageBox.ButtonRole.AcceptRole)
        now = box.addButton("Close now", QMessageBox.ButtonRole.DestructiveRole)
        box.addButton("Don't close", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(wait)
        box.exec()
        return {wait: "wait", now: "now"}.get(box.clickedButton(), "stay")

    def _ask_retake(self, left):
        """Pages photographed today have to be taken again. Returns "now" or "stay"."""
        n = sum(len(ns) for ns in left.values())
        box = QMessageBox(QMessageBox.Icon.Warning, "Pages to take again", f"{n} page{'s have' if n != 1 else ' has'} to be taken again: "
                          + "; ".join(f"{self.ctl.piece_name(p)}, {leaving_check.pages(ns)}" for p, ns in left.items()) + ".", parent=self)
        box.setInformativeText("It is easiest while you still have the documents. If you close now, they stay marked in red.")
        show = box.addButton("Show me", QMessageBox.ButtonRole.RejectRole)
        now = box.addButton("Close anyway", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(show)
        box.exec()
        return "now" if box.clickedButton() is now else "stay"

    def _ask_notes(self):
        """Something you typed cannot be saved. True to close all the same."""
        box = QMessageBox(QMessageBox.Icon.Warning, "Some of your work is not saved", "Another program is using the file it is kept in.", parent=self)
        box.setInformativeText("This is often OneDrive or another program that copies files, and is over in a moment. If you close now, what you "
                               "typed last is lost.")
        stay = box.addButton("Don't close", QMessageBox.ButtonRole.RejectRole)
        now = box.addButton("Close and lose it", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(stay)
        box.exec()
        return box.clickedButton() is now

    def _close_when_saved(self):
        if not self.closing:
            return
        if self.ctl.unsaved():
            QTimer.singleShot(250, self._close_when_saved)
        else:
            self.close()

    def closeEvent(self, e):
        n = self.ctl.unsaved()
        if n:
            if self.ctl.eng.running:
                self.ctl.stop_capture()
            answer = self._ask_unsaved(n)
            self.closing = answer == "wait"
            if answer != "now":
                e.ignore()
                if self.closing:
                    self.toast.show_message("Saving the last photos, then closing\u2026", ms=60000)
                    self._close_when_saved()
                return
        self.closing = False
        left = self.ctl.left_to_retake()
        if left and self._ask_retake(left) != "now":
            e.ignore()
            piece = self.ctl.eng.prefix if self.ctl.eng.prefix in left else next(iter(left))
            self.go_to(piece, left[piece][0])
            return
        self.workspace("Review").notes.flush()          # anything typed in the last moment
        self.workspace("Analysis").findings.flush()
        for w in (self.workspace("Review"), self.workspace("Capture"), self.page_dlg):
            if w:
                w.text.flush()
        if self.page_dlg:
            self.page_dlg.notes.flush()
        if not self.ctl.save_waiting_notes() and not self._ask_notes():
            e.ignore()
            return
        if self.finding_dlg and self.finding_dlg.isVisible() and not self.finding_dlg.close():       # last: it may drop what is typed there
            e.ignore()
            return
        self.ctl.cfg["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode()
        save_cfg(self.ctl.cfg)
        self.ctl.shutdown()
        super().closeEvent(e)
