"""Correcting the text of a page: what each reader made of it, a line of text for each line on the page, to type over.

The line you are on is outlined on the photo (line_shown). Nothing the readers read is changed: the difference is kept as your
corrections (see textfix.py), so it can always be put back."""
from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QTextCursor, QTextFormat
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTextEdit, QVBoxLayout, QWidget)

from pageturner import textfix

HEADS = {"ocr": "Page text", "deep": "\u25c6 Deep read of the hard parts: check it against the photo"}


class TextEditor(QWidget):
    line_shown = Signal(object)          # the box of the line being typed in, or None
    finished = Signal()                  # saved or given up: show the page's text again

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl, self.key, self.base, self.last = ctl, None, {}, "ocr"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        hint = QLabel("Type over mistakes. Delete a line to remove it; press Enter to add one. Each line here is a line on the page, "
                      "outlined on the photo.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)
        split = QSplitter(Qt.Orientation.Vertical)
        self.split, self.parts, self.edits = split, {}, {}
        for reader, head in HEADS.items():
            part, edit = QWidget(), QPlainTextEdit()
            pl = QVBoxLayout(part)
            pl.setContentsMargins(0, 0, 0, 0)
            pl.setSpacing(3)
            row = QHBoxLayout()
            label = QLabel(f"<b>{head}</b>")
            label.setWordWrap(True)
            row.addWidget(label, 1)
            if reader == "deep":
                clear = QPushButton("Remove it all")
                clear.setObjectName("chip")
                clear.setToolTip("Take out everything the deep read made of this page, e.g. because it made it up")
                clear.clicked.connect(lambda _c=False: self._replace("deep", []))
                row.addWidget(clear)
            pl.addLayout(row)
            edit.setAccessibleName(head)
            edit.setTabChangesFocus(True)
            edit.installEventFilter(self)
            edit.cursorPositionChanged.connect(lambda r=reader: self._moved(r))
            pl.addWidget(edit, 1)
            split.addWidget(part)
            self.parts[reader], self.edits[reader] = part, edit
        lay.addWidget(split, 1)
        row = QHBoxLayout()
        for text, tip, fn, name in (("Save", "Use the corrected text everywhere: search, matches, dates, names and exports (Ctrl+S)", self.save, "primary"),
                                    ("Save as final", "Save, and say that this text is finished with: the page is no longer listed under Unread. "
                                     "What could not be read stays marked.", self.finalise, ""),
                                    ("Cancel", "Leave the text as it was (Esc)", self.cancel, ""),
                                    ("Put back what was read", "Show the text as the readers read it, without your corrections. Press Save to keep it "
                                     "that way.", self.put_back, "")):
            b = QPushButton(text)
            b.setObjectName(name)
            b.setToolTip(tip)
            b.clicked.connect(lambda _c=False, fn=fn: fn())
            row.addWidget(b)
            if fn == self.finalise:
                self.final_btn = b
            if name:
                row.addStretch()
        lay.addLayout(row)
        self._line_t = QTimer(self, singleShot=True, interval=80, timeout=self._show_line)

    # ------------------------------------------------------------ starting and finishing
    @property
    def editing(self):
        return self.key is not None

    def start(self, prefix, n, reader="ocr", line=0):
        """Correct page n, with the cursor on this line of the text shown. False if it has not been read."""
        self.base = self.ctl.text_base(prefix, n)
        if not self.base:
            return False
        for r, edit in self.edits.items():
            self.parts[r].setVisible(r in self.base)
            edit.setPlainText("\n".join(l["text"] for l in self.base[r][1]) if r in self.base else "")
        self.key, self.was = (prefix, n), self.texts()
        final = self.ctl.text_final(prefix, n)
        self.final_btn.setText("Not final after all" if final else "Save as final")
        reader = reader if reader in self.base else "ocr"
        edit = self.edits[reader]
        cur = QTextCursor(edit.document().findBlockByNumber(min(line, edit.blockCount() - 1)))
        edit.setTextCursor(cur)
        edit.setFocus()
        self._moved(reader)
        QTimer.singleShot(0, lambda: self._share(reader))              # once the boxes have been laid out
        return True

    def _share(self, reader):
        """More room for the box with more lines, and the line to correct in view."""
        if self.editing:
            room = [min(max(len(self.base[r][1]), 5), 30) if r in self.base else 0 for r in self.parts]
            self.split.setSizes([k * max(self.split.height(), 100) // sum(room) for k in room])
            self.edits[reader].ensureCursorVisible()

    def texts(self):
        return {r: self.edits[r].toPlainText().split("\n") for r in self.base}

    def changed(self):
        return self.editing and self.texts() != self.was

    def save(self):
        """Keep the corrections and close. If they cannot be saved just now, stay open, so nothing typed is lost."""
        if self.changed() and not self.ctl.correct_text(*self.key, self.texts(), self.base):
            return False
        self._close()
        return True

    def finalise(self):
        """Save, and mark the text as finished with; or take that mark off again."""
        key = self.key
        on = not self.ctl.text_final(*key)
        if self.save():
            self.ctl.set_text_final(*key, on)

    def cancel(self):
        if self.changed() and QMessageBox.question(self, "Correct the text", "Leave without saving your corrections to this page?",
                                                   QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel) \
                != QMessageBox.StandardButton.Discard:
            return
        self._close()

    def _close(self):
        self._line_t.stop()
        self.key = None
        self.line_shown.emit(None)
        self.finished.emit()

    def put_back(self):
        for r, (read, _shown, hidden) in self.base.items():
            self._replace(r, [l["text"] for i, l in enumerate(read) if i not in hidden])

    def _replace(self, reader, lines):
        """New text for one box, as a change that Ctrl+Z takes back."""
        cur = QTextCursor(self.edits[reader].document())
        cur.select(QTextCursor.SelectionType.Document)
        cur.insertText("\n".join(lines))

    # ------------------------------------------------------------ keys, and the line being typed in
    def eventFilter(self, edit, e):
        if e.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
            fn = self.cancel if e.key() == Qt.Key.Key_Escape else \
                self.save if e.key() == Qt.Key.Key_S and e.modifiers() == Qt.KeyboardModifier.ControlModifier else None
            if fn:
                e.accept()                              # ours, not the window's
                if e.type() == QEvent.Type.KeyPress:
                    fn()
                return True
        elif e.type() == QEvent.Type.FocusIn:
            self._moved(next(r for r, x in self.edits.items() if x is edit))
        return False

    def _moved(self, reader):
        self.last = reader
        for r, edit in self.edits.items():
            mark = QTextEdit.ExtraSelection()
            mark.format.setBackground(QColor("#fff7bf"))
            mark.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
            mark.cursor = edit.textCursor()
            mark.cursor.clearSelection()
            edit.setExtraSelections([mark] if r == reader else [])
        self._line_t.start()

    def _show_line(self):
        if self.last in self.base:
            shown, texts = self.base[self.last][1], self.edits[self.last].toPlainText().split("\n")
            at = textfix.align([l["text"] for l in shown], texts)[:self.edits[self.last].textCursor().blockNumber() + 1]
            i = next((i for i in reversed(at) if i is not None), None)          # an added line: the one it comes after
            self.line_shown.emit(shown[i]["box"] if i is not None and any(shown[i]["box"]) else None)
