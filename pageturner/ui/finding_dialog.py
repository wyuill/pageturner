"""Adding or changing one finding. It stays open beside the page, so that the photo can be checked while you write."""
from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (QComboBox, QCompleter, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QVBoxLayout)

from pageturner import findings
from pageturner import when
from pageturner.ui.widgets.markdown import MarkdownBox
from pageturner.ui.widgets.notes_panel import TagCompleter, split_tags


def kind_box():
    box = QComboBox()
    for k, words in findings.KINDS.items():
        box.addItem(words, k)
    box.setAccessibleName("What it is")
    return box


class FindingDialog(QDialog):
    def __init__(self, ctl, main):
        super().__init__(main)
        self.ctl, self.main = ctl, main
        self.sid, self.row, self.before = None, {}, None              # sid: set when changing a finding, whose subject stays
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(8)
        lay.addLayout(form)
        self.about = QComboBox()
        self.about.setEditable(True)
        self.about.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.about.setAccessibleName("Subject")
        self.about.lineEdit().setPlaceholderText("Choose, or type a new person, place, period\u2026")
        self.about.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.about.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.kind = kind_box()
        row = QHBoxLayout()
        row.addWidget(self.about, 1)
        row.addWidget(self.kind)
        form.addRow("About:", row)
        self.date = QLineEdit()
        self.date.setPlaceholderText("e.g. 6 June 1944, c. 1944, summer 1944 or 6 to 8 June 1944")
        self.order = QLabel()
        self.order.setObjectName("info")
        form.addRow("Date:", self.date)
        form.addRow("", self.order)
        self.place = QLineEdit()
        self.place.setPlaceholderText("e.g. Bari, near Foggia, Apulia, or Vasto, Italy")
        self.place_completer = QCompleter(self)
        self.place_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.place_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.place.setCompleter(self.place_completer)
        self.mapped = QLabel()
        self.mapped.setObjectName("info")
        self.mapped.setWordWrap(True)
        form.addRow("Place:", self.place)
        form.addRow("", self.mapped)
        self.words = MarkdownBox("What you found", only_words=True)           # as it is shown in the table
        self.text = self.words.edit
        self.words.setMinimumHeight(120)
        box = QVBoxLayout()
        box.setSpacing(4)
        box.addWidget(self.words.bar())
        box.addWidget(self.words)
        form.addRow("Finding:", box)
        self.cite = QLineEdit()
        self.cite.setPlaceholderText("Where it is from: a reference, a book, a web address\u2026")
        form.addRow("Source:", self.cite)
        self.page = QLabel()
        self.page.setObjectName("info")
        self.page.linkActivated.connect(lambda _l: self._open_page())
        form.addRow("", self.page)
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("Separate them with commas")
        self.completer = TagCompleter(self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.tags.setCompleter(self.completer)
        form.addRow("Tags:", self.tags)
        buttons = QHBoxLayout()
        self.said = QLabel()
        self.said.setObjectName("info")
        self.said.setWordWrap(True)
        buttons.addWidget(self.said, 1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        self.ok = QPushButton("Add")
        self.ok.setObjectName("primary")
        self.ok.clicked.connect(self.save)
        for b in (cancel, self.ok):
            b.setAutoDefault(False)
            buttons.addWidget(b)
        lay.addLayout(buttons)
        QShortcut(QKeySequence("Ctrl+Return"), self).activated.connect(self.save)
        self.about.editTextChanged.connect(lambda _t: self._check())
        self.date.textChanged.connect(lambda _t: self._check())
        self.text.textChanged.connect(self._check)
        self.cite.textChanged.connect(lambda _t: self._check())
        self.place.textChanged.connect(lambda _t: self._check())

    # ------------------------------------------------------------ opening
    def _open(self, sid, row, about=""):
        """False if you chose to go on with what is being written."""
        if self.isVisible() and not self._may_close():
            self.raise_()
            return False
        self.sid, self.row = sid if row.get("id") else None, row
        self.setWindowTitle("Change a finding" if self.sid else "Add a finding")
        self.about.blockSignals(True)
        self.about.clear()
        for s, d in self.ctl.subjects():
            self.about.addItem(d["name"], s)
        i = self.about.findData(sid)
        self.about.setCurrentIndex(i)
        if i < 0:
            self.about.setEditText(about)
        self.about.blockSignals(False)
        self.about.setEnabled(not self.sid)
        self.date.setText(row.get("date", ""))
        self.place.setText(row.get("place", ""))
        self.place_completer.setModel(QStringListModel(self.ctl.places_used(), self.place_completer))
        self.text.setPlainText(row.get("text", ""))
        self.text.moveCursor(QTextCursor.MoveOperation.End)
        self.cite.setText(row.get("source", {}).get("cite", ""))
        self.tags.setText(", ".join(row.get("tags", [])))
        self.completer.setModel(QStringListModel(self.ctl.all_tags(), self.completer))
        source = row.get("source", {})
        n = self.ctl.page_of(source)
        self.page.setVisible(bool(source.get("prefix")))
        self.page.setText(f"<a href='page'>Page {n} of {source.get('prefix')}</a>: check the words and the date against the photo." if n is not None else "Its page is no longer here: it was discarded.")
        self.said.clear()
        self.before = self._typed()
        self._check()
        self.show()
        self.raise_()
        self.activateWindow()
        self.words.start() if self.about.currentText() else self.about.setFocus()
        return True

    def add(self, sid=None, row=None):
        """Write a new finding. row: what is known of it already, such as the page it is on."""
        return self._open(sid, row or {})

    def change(self, sid, row):
        return self._open(sid, row)

    # ------------------------------------------------------------ what is typed
    def _typed(self):
        return self.about.currentText(), self.date.text(), self.text.toPlainText(), self.cite.text(), self.tags.text(), self.place.text()

    def _subject(self):
        """The id of the subject typed or chosen, or None if it would be a new one."""
        return self.sid or self.ctl.findings.find(self.about.currentText())

    def _check(self):
        name, there = findings.one_line(self.about.currentText()), self._subject()
        self.kind.setVisible(bool(name) and there is None)
        self.ok.setText("Save" if self.sid else f"Add to \u201c{name[:30]}\u201d" if there else f"Add to new subject \u201c{name[:30]}\u201d" if name else "Add")
        self.ok.setEnabled(bool(name and (self.text.toPlainText().strip() or self.cite.text().strip())))
        date = self.date.text().strip()
        read = when.read(date)
        self.order.setText("" if not date else "PageTurner cannot make out a year in this, so it goes at the end of the table." if not read else
                           f"Shown as {read.label}" if read.label != date or read.rough else "")
        self.order.setVisible(bool(self.order.text()))
        place, finder = findings.one_line(self.place.text()), self.ctl.place_finder()
        found = finder.read(place) if finder and place else None
        self.mapped.setText("" if not place else "To put places on the map, download the list of places: Explore the text, Timeline and map." if not finder else
                            f"On the map: {found.label}" + (" (not certain)" if found.rough == "unsure" else "") if found else
                            "Not in the list of places, so it is not on the map. Try a town or country near it, or latitude, longitude.")
        self.mapped.setVisible(bool(self.mapped.text()))

    def _open_page(self):
        source = self.row.get("source", {})
        n = self.ctl.page_of(source)
        if n is not None:
            self.main.open_page([(source["prefix"], n)], 0)

    # ------------------------------------------------------------ closing
    def save(self):
        if not self.ok.isEnabled():
            return
        sid = self._subject() or self.ctl.new_subject(self.about.currentText(), self.kind.currentData())
        source = {**self.row.get("source", {}), "cite": findings.one_line(self.cite.text())}
        row = {**self.row, "date": findings.one_line(self.date.text()), "place": findings.one_line(self.place.text()), "text": self.text.toPlainText().strip(), "source": source,
               "tags": split_tags(self.tags.text())}
        if sid is None or self.ctl.save_finding(sid, row) is None:
            self.said.setText("Not saved: this subject was deleted, or is in another save folder." if sid and not self.ctl.findings.path(sid).exists() else
                              "Not saved: another program is using the file. Try again in a moment.")
            return
        self.main.last_subject = sid
        self.before = self._typed()
        self.accept()
        if not self.sid:
            self.main.toast.show_message(f"Added to the findings on {self.ctl.findings.get(sid)['name']}", lambda: self.main.show_subject(sid), "Show")

    def _may_close(self):
        """Ask before what you typed is dropped."""
        if self.before is None or self._typed() == self.before:
            return True
        return QMessageBox.question(self, "Finding not saved", "Drop what you have typed about this finding?", QMessageBox.StandardButton.Discard
                                    | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Discard

    def reject(self):                                            # Cancel, Esc and the X all come here
        if self._may_close():
            self.before = None
            super().reject()
