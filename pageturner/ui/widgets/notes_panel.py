"""The "Notes" tab beside "Page text": the page's note, tags and numbered pins, and "start an item here".

Everything saves by itself a moment after you stop typing. The panel is tied to an ImageView, on which the pins
are drawn and placed."""
from PySide6.QtCore import QEvent, QStringListModel, Qt, QTimer
from PySide6.QtWidgets import (QCompleter, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget)

from pageturner.ui import theme
from pageturner.ui.widgets.common import OneLine, small
from pageturner.ui.widgets.markdown import MarkdownBox, MarkdownCells

PIN_ROLE = Qt.ItemDataRole.UserRole


class TagCompleter(QCompleter):
    """Autocompletes the tag being typed in a comma-separated line."""

    def pathFromIndex(self, index):
        head = self.widget().text().rpartition(",")[0]
        tag = super().pathFromIndex(index)
        return f"{head}, {tag}" if head else tag

    def splitPath(self, path):
        return [path.rpartition(",")[2].strip()]


def ask_item(ctl, n, parent=None):
    """Ask for the title of the item starting on page n. True if it was saved."""
    item = ctl.item_at(n)
    title, ok = QInputDialog.getText(parent, "Item", "Title of the item that starts on this page:",
                                     text=item["title"] if item else ctl.suggested_title(n))
    if ok:
        ctl.start_item(n, title)
    return ok


def split_tags(text):
    return [t.strip() for t in text.split(",") if t.strip()]


class NotesPanel(QWidget):
    def __init__(self, ctl, view, parent=None):
        super().__init__(parent)
        self.ctl, self.view = ctl, view
        self.n, self.uid = 0, None
        self.held = None                 # (piece, page) waited for, while its notes cannot be read
        self._loading = False
        self._dirty = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 6, 4, 4)
        lay.setSpacing(6)
        self.off = QLabel("Notes can be added to pages of the current piece.")
        self.off.setObjectName("muted")
        self.off.setWordWrap(True)
        lay.addWidget(self.off)
        self.body = QWidget()
        b = QVBoxLayout(self.body)
        b.setContentsMargins(0, 0, 0, 0)
        b.setSpacing(6)
        self.area = QScrollArea()             # on a small screen it scrolls, rather than taking the room of the pages above it
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.area.setWidget(self.body)
        lay.addWidget(self.area, 1)

        self.note_box = MarkdownBox("Your notes on this page\u2026")
        self.note = self.note_box.edit
        self.note.textChanged.connect(self._edited)
        self.note.setMinimumHeight(70)           # what is under it stays in view
        b.addWidget(self.note_box.bar())
        b.addWidget(self.note_box, 2)
        row = QHBoxLayout()
        row.addWidget(QLabel("Tags:"))
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("e.g. war diary, follow up")
        self.tags.setToolTip("Separate tags with commas. Tags you have used before, in any piece, are suggested as you type.")
        self.completer = TagCompleter(self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.tags.setCompleter(self.completer)
        self.tags.textEdited.connect(self._edited)
        row.addWidget(self.tags, 1)
        b.addLayout(row)

        row = QHBoxLayout()
        self.add_btn = QPushButton("Add pin")
        self.add_btn.setCheckable(True)
        self.add_btn.setToolTip("Then click the photo where the pin goes. Drag a pin to move it.")
        self.add_btn.toggled.connect(self._pin_mode)
        row.addWidget(self.add_btn)
        self.del_btn = QPushButton("Delete pin")
        self.del_btn.clicked.connect(self._delete_pin)
        row.addWidget(self.del_btn)
        row.addStretch()
        self.item_btn = QPushButton()
        self.item_btn.setToolTip("Mark this page as the first of a new item (e.g. the next monthly diary). Key: I")
        self.item_btn.clicked.connect(self.start_item)
        row.addWidget(self.item_btn)
        self.unitem_btn = QPushButton("Remove item")
        self.unitem_btn.clicked.connect(lambda: ctl.remove_item(self.n))
        row.addWidget(self.unitem_btn)
        for w in (self.add_btn, self.del_btn, self.item_btn, self.unitem_btn):       # all four fit beside each other
            small(w, 8)
        b.addLayout(row)
        self.item_lbl = OneLine()
        self.item_lbl.setObjectName("muted")
        b.addWidget(self.item_lbl)
        self.review_btn = QPushButton("The page was retaken: check the pins, then press here")
        self.review_btn.clicked.connect(self._reviewed)
        self.review_btn.setStyleSheet(f"background: {theme.MAYBE_HL[0]}; color: {theme.MAYBE_HL[1]};")
        b.addWidget(self.review_btn)
        self.pins = QListWidget()
        self.pins.setItemDelegate(MarkdownCells(self.pins, lambda row: f"{row + 1}. "))      # the number is not part of what is edited
        self.pins.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.pins.setToolTip("Double-click a pin to write its note")
        self.pins.currentItemChanged.connect(lambda *_: self._draw())
        self.pins.itemChanged.connect(self._pin_text)
        self.pins.setMinimumHeight(64)
        b.addWidget(self.pins, 2)

        self._save_t = QTimer(self, singleShot=True, interval=700, timeout=self.flush)
        for box in (self.note, self.tags):           # save at once on leaving the box, e.g. to switch piece
            box.installEventFilter(self)
        view.pin_added.connect(self._placed)
        view.pin_moved.connect(self._moved)
        view.pin_clicked.connect(self._clicked)
        ctl.notes_changed.connect(self._changed)
        self.show_page(None, 0)

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.FocusOut:
            self.flush()
        return False

    # ------------------------------------------------------------ showing
    def show_page(self, prefix, n):
        """Show page n (only pages of the current piece have notes)."""
        ok = bool(n) and prefix == self.ctl.eng.prefix and self.ctl.page(n) is not None
        held = ok and not self.ctl.notes.readable(prefix)
        self.off.setText("Your notes cannot be read just now: another program is using their file. They are shown here as soon as they can be."
                         if held else "Notes can be added to pages of the current piece.")
        if held:                                         # an empty box here would look as if there were none
            QTimer.singleShot(2000, lambda: self.show_page(prefix, n) if not self.n and self.held == (prefix, n) else None)
        self.held, ok = (prefix, n) if held else None, ok and not held
        n = n if ok else 0
        uid = self.ctl.uid(n) if n else None
        if (n, uid) != (self.n, self.uid):
            self.flush()
            self.n, self.uid = n, uid
            self.add_btn.setChecked(False)
            self._load()
        else:
            self._draw()
        self.body.setVisible(ok)
        self.off.setVisible(not ok)

    def _load(self):
        self._loading = True
        e = self.ctl.entry(self.n) if self.n else {"note": "", "tags": [], "pins": [], "needs_review": False}
        if not self._dirty:
            for box, now, text in ((self.note, self.note.toPlainText(), e["note"]), (self.tags, ", ".join(split_tags(self.tags.text())), ", ".join(e["tags"]))):
                if now != text:                          # the same text put in again would lose Ctrl+Z
                    (box.setPlainText if box is self.note else box.setText)(text)
        self.completer.setModel(None)
        self.completer.setModel(QStringListModel(self.ctl.all_tags(), self.completer))
        current = self._current_pin()
        self.pins.clear()
        for k, p in enumerate(e["pins"], 1):
            it = QListWidgetItem(p.get("note", ""))        # the number is drawn, not part of the text
            it.setData(PIN_ROLE, p["id"])
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsEditable)
            self.pins.addItem(it)
            if p["id"] == current:
                self.pins.setCurrentItem(it)
        self.pins.setVisible(bool(e["pins"]))            # the note has the room while there are none
        self.del_btn.setVisible(bool(e["pins"]))
        self.review_btn.setVisible(bool(e["needs_review"] and e["pins"]))
        item = self.ctl.item_at(self.n) if self.n else None
        inside = self.ctl.item_of(self.n) if self.n else None
        self.item_lbl.setText(f"Starts item: {item['title']}" if item else
                              f"In item: {inside['title']}" if inside else "")
        self.item_lbl.setToolTip(self.item_lbl.text())
        self.item_lbl.setVisible(bool(inside))
        self.item_btn.setText("Rename item" if item else "Start item here")
        self.unitem_btn.setVisible(bool(item))
        self.add_btn.setEnabled(bool(self.n and self.ctl.page(self.n).get("original")))
        self._loading = False
        self._draw()

    def _changed(self, n):
        if self.n and n in (0, self.n):
            if not self.ctl.page(self.n) or self.ctl.uid(self.n) not in (self.uid, None) and self.uid:
                self.show_page(self.ctl.eng.prefix, 0)
                return
            self.uid = self.ctl.uid(self.n)
            typing = self.note.hasFocus() or self.tags.hasFocus() or self.pins.state() == QListWidget.State.EditingState
            if typing:
                self._draw()
            else:
                self._load()

    def _current_pin(self):
        it = self.pins.currentItem()
        return it.data(PIN_ROLE) if it else None

    def _draw(self):
        selected = self._current_pin()
        original = getattr(self.view, "showing_original", False)     # pin positions belong to the flattened page
        pins = self.ctl.pins_on_page(self.n) if self.n and not original else []
        self.view.set_pins([(i, k, x, y, i == selected) for i, k, x, y, _note in pins])

    # ------------------------------------------------------------ editing
    def _edited(self, *_):
        if not self._loading and self.n:
            if self.uid is None:          # a page from 0.1: give it its id now, so a re-crop cannot lose the text
                self.uid = self.ctl.uid(self.n, create=True)
            self._dirty = True
            self._save_t.start()

    def flush(self):
        """Save what has been typed, now (also called before the page changes)."""
        self._save_t.stop()
        if not self._dirty:
            return
        self._dirty = False
        if self.n and self.ctl.page(self.n) and self.ctl.uid(self.n) == self.uid:
            self.ctl.update_notes(self.n, note=self.note.toPlainText(), tags=split_tags(self.tags.text()))
            self.uid = self.ctl.uid(self.n)

    def _pin_mode(self, on):
        self.view.set_pin_mode(on)

    def _placed(self, fx, fy):
        if not self.n or getattr(self.view, "showing_original", False):
            return
        pin = self.ctl.add_pin(self.n, fx, fy)
        self.add_btn.setChecked(False)
        if pin:
            self.uid = self.ctl.uid(self.n)
            self._load()
            self._clicked(pin)
            self.pins.editItem(self.pins.currentItem())

    def _moved(self, pin_id, fx, fy):
        if self.n:
            self.ctl.move_pin(self.n, pin_id, fx, fy)

    def _clicked(self, pin_id):
        for i in range(self.pins.count()):
            if self.pins.item(i).data(PIN_ROLE) == pin_id:
                self.pins.setCurrentRow(i)

    def _pin_text(self, it):
        if not self._loading and self.n:
            self.ctl.set_pin_note(self.n, it.data(PIN_ROLE), it.text(), uid=self.uid)

    def delete_current_pin(self):
        """Delete the selected pin, if there is one (the Delete key). True if it did."""
        if not (self.n and self._current_pin()):
            return False
        self._delete_pin()
        return True

    def _delete_pin(self):
        if self.n and self._current_pin():
            self.ctl.delete_pin(self.n, self._current_pin())
            self._load()

    def _reviewed(self):
        self.ctl.update_notes(self.n, needs_review=False)
        self._load()

    def start_item(self):
        if self.n and ask_item(self.ctl, self.n, self):
            self.uid = self.ctl.uid(self.n)
            self._load()


def text_and_notes(text_panel, notes_panel, buttons=()):
    """The "Page text" | "Notes" tabs, with buttons (copy the text, cite the page) in line with them."""
    tabs = QTabWidget()
    tabs.setDocumentMode(True)
    if buttons:
        corner = QWidget()
        lay = QHBoxLayout(corner)
        lay.setContentsMargins(0, 0, 0, 4)
        lay.setSpacing(4)
        for b in buttons:
            lay.addWidget(b)
        tabs.setCornerWidget(corner)
    tabs.addTab(text_panel, "Page text")
    tabs.addTab(notes_panel, "Notes")
    text_panel.editing_changed.connect(lambda on: tabs.setCurrentIndex(0) if on else None)

    def label(_n=0):
        e = notes_panel.ctl.entry(notes_panel.n) if notes_panel.n else None
        tabs.setTabText(1, "Notes \u25cf" if e and (e["note"].strip() or e["pins"] or e["tags"]) else "Notes")
    notes_panel.ctl.notes_changed.connect(label)
    notes_panel.ctl.selected.connect(label)
    return tabs
