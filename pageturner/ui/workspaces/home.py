"""Home: what would you like to do? Three choices, and then which piece it is about. Also a way back to where you were."""
import html
import threading

from PySide6.QtCore import QEvent, QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from pageturner import recent
from pageturner import updates
from pageturner.settings import VERSION, safe_prefix
from pageturner.ui import icons, theme
from pageturner.ui.workspaces.base import Workspace

CAPTURE, REVIEW, ANALYSIS, HOME = range(4)              # their places in WORKSPACES
MANY = 8                                                # with more pieces than this there is a box to find one
WHICH = {"photos": "What are you photographing?", "add": "What are these photos of?", "check": "Which photos do you want to check?",
         "search": "What do you want to search?"}
ALL = "*"                                               # no folder can be called this
THUMB = QSize(54, 66)


class Card(QPushButton):
    """A big button: a picture, what it does, and a line about it."""

    def __init__(self, icon, title, says, across=False):
        super().__init__()
        self.setObjectName("card")
        self.setProperty("across", across)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.icon, self.big = icon, 30 if across else 46
        lay = QHBoxLayout(self) if across else QVBoxLayout(self)
        lay.setContentsMargins(22, 14 if across else 20, 22, 14 if across else 20)
        lay.setSpacing(16 if across else 8)
        self.pic, self.title, self.says = QLabel(), QLabel(), QLabel()
        self.title.setWordWrap(not across)
        self.says.setWordWrap(not across)
        lay.addWidget(self.pic)
        lay.addWidget(self.title)
        lay.addWidget(self.says)
        lay.addStretch()
        for w in (self.pic, self.title, self.says):
            w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.across = across
        self.set_words(title, says)
        self._colours()

    def set_words(self, title, says):
        self.title.setText(title)
        self.says.setText(says)
        self.setAccessibleName(title)
        self.setAccessibleDescription(says)

    def _colours(self):
        on = self.isEnabled()
        self.pic.setPixmap(icons.pixmap(self.icon, theme.GOLD if on else theme.DISABLED, self.big))
        self.title.setStyleSheet(f"font-size: {14 if self.across else 19}pt; font-weight: 700; color: {theme.GOLD_HI if on else theme.MUTED};")
        self.says.setStyleSheet(f"font-size: 12.5pt; color: {theme.TEXT if on else theme.MUTED};")

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == QEvent.Type.EnabledChange:
            self._colours()

    def sizeHint(self):                                 # a button does not count what is laid out in it
        return self.layout().sizeHint()

    minimumSizeHint = sizeHint

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(e)


class HomeWorkspace(Workspace):
    title = label = "Home"
    tooltip = "Choose what to do (Ctrl+0)"

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.found, self.known, self.looking, self.doing, self.lost = [], False, False, "", False
        self.steps = QStackedWidget()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.steps)
        self._build_choices()
        self._build_which()
        ctl.book_changed.connect(lambda _p: self._carry_on_words())
        ctl.pages_reset.connect(self._carry_on_words)
        ctl.files_loaded.connect(lambda _f: self._fill())
        main.thumbs.ready.connect(self._thumb_ready)

    # ------------------------------------------------------------ the first step: what to do
    def _build_choices(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(48, 30, 48, 24)
        lay.setSpacing(18)
        top = QVBoxLayout()
        top.setSpacing(2)
        top.addWidget(self._heading("What would you like to do?"))
        about = QLabel("PageTurner photographs documents with your phone, reads the text, and helps you find what you are looking for. "
                       f"<a href='app' style='color:{theme.GOLD}'>New here? See how it works</a>")
        about.setStyleSheet("font-size: 13pt;")
        about.setWordWrap(True)
        about.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        about.linkActivated.connect(self.main.open_guide)
        top.addWidget(about)
        lay.addLayout(top)
        self.gone, self.gone_says = self._notice("problem", ("Look again", self.look), ("Choose the folder\u2026", lambda: self.main.open_settings("Saving")))
        self.once, says = self._notice("maybe", ("Choose a folder\u2026", self._backup), ("Not now", self._no_backup))       # a second copy: asked once
        says.setText("<b>Your photos are in one place only.</b> Choose a second folder, for example on a USB stick, and every page is copied there too.")
        self.newer, self.newer_says = self._notice("info", ("See what's new", lambda: QDesktopServices.openUrl(QUrl(updates.PAGE))), ("Not now", self._skip_update))
        self.newer.layout().setContentsMargins(18, 6, 12, 6)
        self.ctl.update_found.connect(self._choices)
        for notice in (self.gone, self.once, self.newer):
            lay.addWidget(notice)
        row = QHBoxLayout()
        row.setSpacing(18)
        self.photos = Card("camera", "Take photos", "Photograph documents with your phone")
        self.check = Card("photo", "Check photos", "")
        self.search = Card("search", "Explore the text", "")
        for card, doing in ((self.photos, "photos"), (self.check, "check"), (self.search, "search")):
            card.clicked.connect(lambda _c=False, doing=doing: self.choose(doing))
            row.addWidget(card, 1)
        lay.addLayout(row)
        self.carry_on = Card("next", "", "", across=True)
        self.carry_on.clicked.connect(self._carry_on)
        lay.addWidget(self.carry_on)
        self.add = self._link("Add photos that are already on this computer", "From another camera, or taken before. They are copied, and cropped, "
                              "checked and read like any other page.", lambda: self.choose("add"))
        self.lists = self._link("Choose words to look for, and pieces to photograph", "Your word list and file list. Both are optional.", self.main.open_lists)
        self.folder = self._link("Open the folder with your photos", "Each piece has its own folder in it.", lambda: self.ctl.open_folder(self.ctl.cfg["base_dir"]))
        links = QVBoxLayout()
        links.setSpacing(6)
        for b in (self.add, self.lists, self.folder):
            links.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addLayout(links)
        lay.addStretch()
        self.steps.addWidget(w)
        self._choices()
        self._carry_on_words()

    def _notice(self, level, *buttons):
        """A coloured strip with a sentence and buttons, hidden at first. Returns it and its sentence."""
        w, says = QWidget(), QLabel()
        w.setObjectName("notice")
        w.setStyleSheet(f"QWidget#notice {{ border-left: 8px solid {theme.LEVELS[level][0]}; background: {theme.LEVELS[level][1]}; }}")
        lay = QHBoxLayout(w)
        lay.setContentsMargins(18, 12, 12, 12)
        says.setWordWrap(True)
        says.setStyleSheet("font-size: 13pt;")
        lay.addWidget(says, 1)
        for words, fn in buttons:
            b = QPushButton(words)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            lay.addWidget(b)
        w.hide()
        return w, says

    def _backup(self):
        if self.main.choose_backup():
            self.ctl.sync_backup()
            self.main.toast.show_message("Your photos are being copied to the second folder")
            self._choices()

    def _no_backup(self):
        self.ctl.set_option("backup_asked", True)
        self._choices()

    def _skip_update(self):
        """Nothing more is said about this version, only about the one after it."""
        self.ctl.set_option("update_skipped", self.ctl.update())
        self._choices()

    def _heading(self, words):
        t = QLabel(words)
        t.setStyleSheet("font-size: 24pt; font-weight: 700;")
        return t

    def _link(self, words, tip, fn):
        b = QPushButton(words)
        b.setObjectName("link")
        b.setStyleSheet("font-size: 13pt;")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tip)
        b.clicked.connect(lambda: fn())
        return b

    def _choices(self):
        """Without photos there is nothing to check or search yet."""
        none = self.known and not self.found
        first = "Your photos cannot be found just now" if self.lost else "Take or add some photos first"
        self.gone_says.setText(f"<b>The folder with your photos cannot be found:</b> {html.escape(str(self.ctl.cfg['base_dir']))}<br>"
                               "If it is on a USB drive, plug it in and press Look again.")
        self.gone.setVisible(self.lost)
        cfg = self.ctl.cfg
        self.once.setVisible(bool(self.found) and not self.lost and not cfg.get("backup_dir") and not cfg.get("backup_asked"))
        version = self.ctl.update()
        self.newer_says.setText(f"PageTurner {version} is out. You have {VERSION}. Your photos and settings are kept.")
        self.newer.setVisible(bool(version))
        self.folder.setVisible(bool(self.found))
        self.check.set_words("Check photos", first if none else "Look through the pages, fix them and write notes")
        self.search.set_words("Explore the text", first if none else "Find names, places, dates and words in your photos")
        for card in (self.check, self.search):
            card.setEnabled(not none)

    def _pages(self, prefix):
        return len(self.ctl.pages) if prefix == self.ctl.eng.prefix else next((d["pages"] for d in self.found if d["prefix"] == prefix), 0)

    def _screen(self):
        """Where you were last. A piece without pages can only be photographed."""
        i = self.ctl.cfg.get("last_screen")
        return i if i in (REVIEW, ANALYSIS) and self._pages(self.ctl.eng.prefix) else CAPTURE

    def _carry_on_words(self):
        prefix = self.ctl.eng.prefix
        self.carry_on.setVisible(bool(prefix))
        if prefix:
            doing = {CAPTURE: "taking photos of", REVIEW: "checking the photos of", ANALYSIS: "searching"}[self._screen()]
            self.carry_on.set_words(f"Carry on {doing} {self._name(prefix)}", _count(self._pages(prefix)))

    def _carry_on(self):
        self.main.show_workspace(self._screen())

    # ------------------------------------------------------------ the second step: which piece
    def _build_which(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(48, 22, 48, 20)
        lay.setSpacing(10)
        self.back_btn = QPushButton("Back")
        self.back_btn.setIcon(icons.icon("back"))
        self.back_btn.clicked.connect(self.back)
        lay.addWidget(self.back_btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.which = self._heading("")
        lay.addWidget(self.which)
        self.hint = QLabel("Type the reference on the folder or box. Its photos are kept together under this name.")
        self.hint.setStyleSheet("font-size: 13pt;")
        lay.addWidget(self.hint)
        row = QHBoxLayout()
        self.q = QLineEdit()
        self.q.setStyleSheet("font-size: 15pt; padding: 8px;")
        self.q.setClearButtonEnabled(True)
        self.q.textChanged.connect(lambda _t: self._narrow())
        self.q.returnPressed.connect(self._entered)
        self.go = QPushButton("Next")
        self.go.setObjectName("primary")
        self.go.setProperty("big", True)
        self.go.clicked.connect(self._entered)
        row.addWidget(self.q, 1)
        row.addWidget(self.go)
        lay.addLayout(row)
        self.same = QWidget()                            # "did you mean...?"
        sl = QHBoxLayout(self.same)
        sl.setContentsMargins(0, 4, 0, 4)
        self.same_says = QLabel()
        self.same_says.setStyleSheet("font-size: 13pt;")
        self.same_yes, self.same_no = QPushButton(), QPushButton()
        self.same_yes.clicked.connect(lambda: self._open(self.doing, self.meant))
        self.same_no.clicked.connect(lambda: self._open(self.doing, self.q.text().strip()))
        for x in (self.same_says, self.same_yes, self.same_no):
            sl.addWidget(x)
        sl.addStretch()
        self.same.hide()
        lay.addWidget(self.same)
        self.started = QLabel()
        self.started.setObjectName("panelTitle")
        lay.addSpacing(6)
        lay.addWidget(self.started)
        self.list = QListWidget()
        self.list.setIconSize(THUMB)
        self.list.setStyleSheet("QListWidget { font-size: 13pt; } QListWidget::item { padding: 6px; }"
                                f" QListWidget::item:hover {{ background: {theme.PANEL2}; color: {theme.TEXT}; }}"
                                f" QListWidget::item:selected {{ background: {theme.GOLD}; color: white; }}")
        self.list.setAccessibleName("Pieces")
        self.list.setCursor(Qt.CursorShape.PointingHandCursor)
        self.list.itemClicked.connect(self._picked)
        self.list.itemActivated.connect(self._picked)      # Enter
        lay.addWidget(self.list, 1)
        lay.addStretch()
        self.steps.addWidget(w)

    def choose(self, doing):
        """One of the choices was pressed. Which piece is only asked if there is something to choose."""
        if doing in ("check", "search") and len(self.found) == 1:
            self._open(doing, self.found[0]["prefix"])
            return
        self.doing = doing
        typed = doing in ("photos", "add")
        self.which.setText(WHICH[doing])
        for w in (self.hint, self.go):
            w.setVisible(typed)
        self.q.setPlaceholderText("e.g. ABC 12/345" if typed else "Find a piece\u2026")
        self.q.setAccessibleName("Reference" if typed else "Find a piece")
        self.q.setVisible(typed or len(self.found) > MANY)
        self.q.clear()
        self._fill()
        self.steps.setCurrentIndex(1)
        (self.list if self.q.isHidden() else self.q).setFocus()

    def back(self):
        self.steps.setCurrentIndex(0)

    def _rows(self):
        """[(piece, its name, what is known about it, its picture)] to choose from."""
        listed = {safe_prefix(it["ref"]).lower(): it for it in reversed(self.ctl.files)}
        out = [(d["prefix"], self._name(d["prefix"], listed), _count(d["pages"]), d["thumb"]) for d in self.found]
        if self.doing == "search" and out:
            out.insert(0, (ALL, "Everything", f"All {len(self.found)} pieces, {_count(sum(d['pages'] for d in self.found))}", None))
        if self.doing in ("photos", "add"):
            there = {d["prefix"].lower() for d in self.found}
            out += [(it["ref"], _titled(it), "On your file list, no pages yet", None) for it in self.ctl.files if safe_prefix(it["ref"]).lower() not in there]
        return out

    def _fill(self):
        if not self.doing:
            return
        self.list.clear()
        plain = {name: QIcon(self._framed(icons.pixmap(name, theme.MUTED, 30))) for name in ("search", "folder")}
        for piece, name, says, thumb in self._rows():
            it = QListWidgetItem(f"{name}\n{says}")
            it.setData(Qt.ItemDataRole.UserRole, piece)
            it.setData(Qt.ItemDataRole.UserRole + 2, f"{piece} {name}".lower())
            if thumb:
                it.setData(Qt.ItemDataRole.UserRole + 1, self.main.thumbs.key(thumb))
                self._picture(it, self.main.thumbs.get(thumb))
            else:
                it.setIcon(plain["search" if piece == ALL else "folder"])
            self.list.addItem(it)
        self._narrow()

    def _narrow(self):
        """Only the pieces with the words typed."""
        self.same.hide()
        words, typed = self.q.text().lower().split(), self.doing in ("photos", "add")
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(not all(w in it.data(Qt.ItemDataRole.UserRole + 2) for w in words))
        some = bool(self.shown())
        self.started.setText("Looking for what you have photographed\u2026" if not self.known else "Or carry on with one of these" if typed else "Choose one")
        self.started.setVisible(some or not self.known)
        self.list.setVisible(some)

    def shown(self):
        return [it for i in range(self.list.count()) if not (it := self.list.item(i)).isHidden()]

    def _picture(self, item, pm):
        item.setIcon(QIcon(self._framed(pm)))

    def _framed(self, pm):
        """In the middle of a space that is as big for each, so that the words are in line."""
        r = self.devicePixelRatioF()
        room = QPixmap(THUMB * r)
        room.setDevicePixelRatio(r)
        room.fill(Qt.GlobalColor.transparent)
        if pm is not None and not pm.isNull():
            p = QPainter(room)
            size = pm.deviceIndependentSize().toSize()
            if size.width() > THUMB.width() or size.height() > THUMB.height():
                pm = pm.scaled(THUMB * r, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                pm.setDevicePixelRatio(r)
                size = pm.deviceIndependentSize().toSize()
            p.drawPixmap((THUMB.width() - size.width()) // 2, (THUMB.height() - size.height()) // 2, pm)
            p.end()
        return room

    def _thumb_ready(self, key):
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(Qt.ItemDataRole.UserRole + 1) == key:
                self._picture(it, self.main.thumbs.cache.get(key))

    def _name(self, prefix, listed=None):
        """A piece as people write it (WO 170/692), with its title if it is in the file list."""
        it = self.ctl._listed(prefix) if listed is None else listed.get(prefix.lower())
        return _titled(it) if it else self.ctl.piece_name(prefix)

    def _picked(self, item):
        if self.steps.currentIndex() == 1:               # a double click comes twice
            self._open(self.doing, item.data(Qt.ItemDataRole.UserRole))

    def _entered(self):
        if self.doing in ("photos", "add"):
            text = self.q.text().strip()
            if safe_prefix(text):
                self._start(text)
            else:
                self.q.setFocus()
                self.main.toast.show_message("Type the reference first, for example ABC 12/345")
        elif len(self.shown()) == 1:
            self._picked(self.shown()[0])

    def _start(self, text):
        """A reference was typed: ask, if it looks like a piece there is already but written another way."""
        there = {self._name(d["prefix"]).split("   ")[0]: d for d in self.found}
        known = {d["prefix"].lower() for d in self.found} | {safe_prefix(it["ref"]).lower() for it in self.ctl.files}
        name = None if safe_prefix(text).lower() in known else recent.like(text, there)
        if not name:
            self._open(self.doing, text)
            return
        self.meant = there[name]["prefix"]
        self.same_says.setText(f"You already have <b>{html.escape(name)}</b> ({_count(there[name]['pages'])}). Did you mean that?")
        self.same_yes.setText(f"Yes, open {name}")
        self.same_no.setText(f"No, start {text}")
        self.same.show()
        self.same_yes.setFocus()

    def _open(self, doing, piece):
        ctl, main = self.ctl, self.main
        if piece != ALL:
            before = ctl.eng.prefix
            if safe_prefix(piece).lower() != before.lower():
                if ctl.redetecting:                      # set_book would not do it
                    main.toast.show_message("Please wait: pages are still being cropped. Then choose again.")
                    return
                if ctl.eng.running:                      # or the next photo would be put with the piece chosen now
                    ctl.stop_capture()
                    main.toast.show_message(f"Stopped taking photos of {self._name(before)}")
            ctl.set_book(piece)
        if doing == "search":
            analysis = main.workspace("Analysis")
            main.show_workspace(ANALYSIS)
            analysis.search.all.setChecked(piece == ALL)
            analysis.find()
        else:
            main.show_workspace(REVIEW if doing == "check" else CAPTURE)
            if doing == "add":
                main._add_photos()

    # ------------------------------------------------------------ what there is
    def activated(self):
        self.back()
        self._carry_on_words()
        self.look()

    def look(self):
        """Look in the save folder, in the background: it can be large, or on a slow disk."""
        if self.looking:
            return
        self.looking = True
        cfg = {k: self.ctl.cfg.get(k) for k in ("base_dir", "recent", "had_pages")}

        def go():
            try:
                lost = recent.lost(cfg)
                found = recent.pieces(cfg["base_dir"], cfg["recent"] or [])
            except OSError:
                lost, found = False, None                # cannot be reached just now: what was known stays
            self.ctl.ev.put({"type": "call", "fn": lambda: self._looked(found, lost)})
        threading.Thread(target=go, daemon=True, name="pieces").start()

    def _looked(self, found, lost=False):
        self.looking, self.lost = False, lost
        if found:
            self.ctl.cfg["had_pages"] = True
        if found is not None:
            self.found, self.known = found, True
        self._choices()
        self._carry_on_words()
        if self.steps.currentIndex() == 1:
            self._fill()


def _count(n):
    return f"{n} page{'s' if n != 1 else ''}" if n else "No pages yet"


def _titled(it):
    return f"{it['ref']}   {it['title'][:70]}".strip()
