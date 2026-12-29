"""Analysis > Findings: your subjects (a person, a place, a period...), each with a write-up, a table of findings in date order, and the
pages about it that you have not used yet. What is kept is in findings.py."""
import html
import re
from types import SimpleNamespace

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QCompleter, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
                               QWidget)

from pageturner import findings
from pageturner import when
from pageturner.settings import safe_prefix
from pageturner.ui import icons, theme
from pageturner.ui.finding_dialog import kind_box
from pageturner.ui.widgets.common import more_button
from pageturner.ui.widgets.markdown import MarkdownBox, MarkdownCells
from pageturner.ui.workspaces.analysis import _Tab
from pageturner.ui.workspaces.names_tabs import mention_rows, swatch

START = ("Keep what you find out about a person, a place, a period or anything else here: a write-up, and a table of findings with their dates and "
         "sources. Press <b>New subject</b>, or <b>Add to findings</b> on any page.")
DATE, FINDING, PLACE, SOURCE, TAGS = range(5)
ID = Qt.ItemDataRole.UserRole


def web(text):
    """The first web address in a source, or None."""
    m = re.search(r"https?://[^\s<>\"\u201c\u201d]+", text)
    return m[0].rstrip(".,;)") if m else None


class LinkDialog(QDialog):
    """Which name found on the pages, or which tag, a subject is about."""

    def __init__(self, ctl, about, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Link to a name or tag")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        what = QLabel("The pages that mention it are then listed under <b>Not used yet</b> until they are in your findings.")
        what.setWordWrap(True)
        lay.addWidget(what)
        names = [n for n in ctl.names.names if n.kind not in ("date", "tag")]
        tags = {t.lower(): t for on_page in ctl.page_tags().values() for t in on_page}                 # there without looking for names
        self.names = sorted(names + [SimpleNamespace(kind="tag", label=t, forms=()) for t in tags.values()], key=lambda n: (n.label.casefold(), n.kind))
        self.box = QComboBox()
        self.box.setEditable(True)
        self.box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.box.setAccessibleName("Name or tag")
        for n in self.names:
            self.box.addItem(QPixmap(swatch(n.kind)), n.label)
        self.box.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.box.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.box.setCurrentIndex(self.box.findText(about, Qt.MatchFlag.MatchFixedString))
        self.box.lineEdit().setPlaceholderText("Type part of a name" if self.names else "No names or tags have been found yet")
        lay.addWidget(self.box)
        row = QHBoxLayout()
        row.addStretch()
        cancel, self.ok = QPushButton("Cancel"), QPushButton("Link")
        cancel.clicked.connect(self.reject)
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(self.ok)
        lay.addLayout(row)
        self.box.editTextChanged.connect(lambda _t: self.ok.setEnabled(self.chosen() is not None))
        self.ok.setEnabled(self.chosen() is not None)

    def chosen(self):
        i = self.box.currentIndex()
        if i < 0 or self.box.itemText(i) != self.box.currentText():
            i = self.box.findText(self.box.currentText(), Qt.MatchFlag.MatchFixedString)
        return self.names[i] if i >= 0 else None


class FindingsTab(_Tab):
    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.sid = None
        self.loading, self.typed = False, False             # typed: the write-up has changes not yet saved
        self.lay.removeWidget(self.info)
        self.lay.removeWidget(self.list)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.lay.addWidget(split, 1)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.new_btn = QPushButton("New subject")
        self.new_btn.setIcon(icons.icon("plus"))
        self.new_btn.clicked.connect(self.new_subject)
        ll.addWidget(self.new_btn)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Find in findings\u2026")
        self.q.setToolTip("Lists the subjects with these words in their name, write-up, findings, sources or tags")
        self.q.setClearButtonEnabled(True)
        self.q.textChanged.connect(lambda _t: self._list())
        ll.addWidget(self.q)
        self.subjects = QListWidget()
        self.subjects.setAccessibleName("Subjects")
        self.subjects.currentItemChanged.connect(lambda now, _was: self.show_subject(now.data(ID)) if now and not self.loading else None)
        ll.addWidget(self.subjects, 1)
        split.addWidget(left)
        self.right = QWidget()
        rl = QVBoxLayout(self.right)
        rl.setContentsMargins(6, 0, 0, 0)
        rl.setSpacing(6)
        head = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setAccessibleName("Name of the subject")
        self.name.setStyleSheet("font-size: 14pt; font-weight: 600;")
        self.name.editingFinished.connect(self._rename)
        head.addWidget(self.name, 1)
        self.kind = kind_box()
        self.kind.activated.connect(lambda _i: self.ctl.set_subject(self.sid, kind=self.kind.currentData()))
        head.addWidget(self.kind)
        more, m = more_button("Save the findings for Excel, or delete the subject")
        m.addAction(icons.icon("export"), "Save the findings as CSV\u2026", self._csv)
        m.addAction(icons.icon("folder"), "Open the folder with the copies to read", self._folder)
        m.addSeparator()
        m.addAction(icons.icon("delete"), "Delete this subject", self._delete_subject)
        head.addWidget(more)
        rl.addLayout(head)
        self.link = QLabel()
        self.link.setWordWrap(True)
        self.link.linkActivated.connect(self._link)
        rl.addWidget(self.link)
        self.views = QTabWidget()
        self.views.setDocumentMode(True)
        rl.addWidget(self.views, 1)
        # -- the write-up
        self.box = MarkdownBox("Write up what you know\u2026")
        self.box.edit.textChanged.connect(self._typing)
        self.box.edit.installEventFilter(self)
        self.info.linkActivated.connect(lambda _l: self.ctl.set_subject(self.sid, left_out=[]))
        self.held_t = QTimer(self, singleShot=True, interval=2000, timeout=self._try_held)
        self.save_t = QTimer(self, singleShot=True, interval=700, timeout=self.flush)
        # -- the table
        page = QWidget()
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 6, 0, 0)
        row = QHBoxLayout()
        self.add_btn = QPushButton("Add finding")
        self.add_btn.setIcon(icons.icon("plus"))
        self.add_btn.setToolTip("For a source that is not a page here. For a page, use <b>Add to findings</b> beside it.")
        self.add_btn.clicked.connect(lambda: self.main.findings_dialog().add(self.sid))
        row.addWidget(self.add_btn)
        self.told = QLabel()
        self.told.setObjectName("muted")
        self.told.setWordWrap(True)
        row.addWidget(self.told, 1)
        pl.addLayout(row)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(("Date", "Finding", "Place", "Source", "Tags"))
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.setItemDelegate(MarkdownCells(self.table))
        self.table.setTabKeyNavigation(False)
        h = self.table.horizontalHeader()
        for c, w in ((DATE, 125), (PLACE, 130), (SOURCE, 210), (TAGS, 110)):
            self.table.setColumnWidth(c, w)
        h.setSectionResizeMode(FINDING, QHeaderView.ResizeMode.Stretch)
        h.sectionResized.connect(lambda *_: self.fit_t.start())
        self.fit_t = QTimer(self, singleShot=True, interval=60, timeout=self.table.resizeRowsToContents)
        self.table.cellClicked.connect(self._clicked)
        self.table.activated.connect(lambda i: self._change(i.row()) if i.column() not in (SOURCE, TAGS) or not self.table.item(i.row(), i.column()).data(ID)
                                     else None)
        pl.addWidget(self.table, 1)
        # -- pages not used yet
        rest = QWidget()
        vl = QVBoxLayout(rest)
        vl.setContentsMargins(0, 6, 0, 0)
        vl.addWidget(self.info)
        vl.addWidget(self.list, 1)
        write = QWidget()
        wl = QVBoxLayout(write)
        wl.setContentsMargins(0, 6, 0, 0)
        wl.setSpacing(4)
        wl.addWidget(self.box.bar())
        wl.addWidget(self.box, 1)
        for w, words in ((write, "Write-up"), (page, "Findings"), (rest, "Not used yet")):
            self.views.addTab(w, words)
        self.stale, self.shown_rows = set(), None            # the views to be filled when they are looked at; the findings in the table
        self.listed = None
        self.views.currentChanged.connect(lambda _i: self._fill())
        split.addWidget(self.right)
        self.start = QLabel(START)
        self.start.setObjectName("muted")
        self.start.setWordWrap(True)
        self.start.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.start.setContentsMargins(18, 8, 18, 0)
        split.addWidget(self.start)
        split.setSizes([230, 900, 900])
        split.setStretchFactor(0, 0)
        ctl.numbers_changing.connect(self.flush)
        ctl.findings_changed.connect(lambda _sid: self.mark_dirty())
        ctl.names_changed.connect(self.mark_dirty)
        ctl.notes_changed.connect(lambda _n: self.mark_dirty())
        ctl.pages_reset.connect(self.mark_dirty)
        ctl.page_removed.connect(lambda _n: self.mark_dirty())
        self._show()

    # ------------------------------------------------------------ keeping what is typed
    def eventFilter(self, obj, e):
        if obj is self.box.edit and e.type() == QEvent.Type.FocusOut:
            self.flush()
        return False

    def _typing(self):
        if not self.loading and self.sid:
            self.typed = True
            self.save_t.start()

    def flush(self):
        """Save what has been typed, now."""
        self.save_t.stop()
        if self.typed and self.sid:
            self.typed = False
            self.ctl.set_subject(self.sid, text=self.box.edit.toPlainText())
        if self.sid and self.name.isModified():
            self._rename()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.flush()

    def _rename(self):
        d, name = self.ctl.subject(self.sid), findings.one_line(self.name.text())
        self.name.setModified(False)
        if not d or name == d["name"]:
            return
        if name and self.ctl.findings.find(name, but=self.sid) is None:
            self.ctl.set_subject(self.sid, name=name)
        else:
            self.name.setText(d["name"])
            self.main.toast.show_message(f"There is a subject called \u201c{name}\u201d already" if name else "A subject needs a name")

    # ------------------------------------------------------------ showing
    def refresh(self):
        super().refresh()
        self._list()
        self._show()

    def _list(self):
        q, self.loading = self.q.text().strip().casefold(), True
        found = self.ctl.subjects()
        if self.sid not in (s for s, _d in found) and not self.ctl.findings.path(self.sid or "-").exists():
            self.sid, self.typed = found[0][0] if found else None, False         # it was deleted, or another save folder was chosen
        rows = [(s, d["name"], d["kind"]) for s, d in found if not q or findings.matches(d, q)]
        if rows == self.listed:                              # as it was: only the one chosen may have changed
            for i, (s, _name, _kind) in enumerate(rows):
                if s == self.sid:
                    self.subjects.setCurrentRow(i)
            self.loading = False
            return
        self.listed, at = rows, self.subjects.verticalScrollBar().value()
        self.subjects.clear()
        blank = QPixmap(swatch("person").size())             # so that all the names start at the same place
        blank.setDevicePixelRatio(2)
        blank.fill(Qt.GlobalColor.transparent)
        for s, name, kind in rows:
            it = QListWidgetItem(name)
            it.setIcon(QPixmap(swatch(kind)) if kind in ("person", "place", "org", "tag") else blank)
            it.setData(ID, s)
            self.subjects.addItem(it)
            if s == self.sid:
                self.subjects.setCurrentItem(it)
        self.subjects.doItemsLayout()                        # or it has no length yet to be scrolled
        self.subjects.verticalScrollBar().setValue(at)
        self.loading = False

    def show_subject(self, sid, view=None):
        if sid != self.sid:
            self.flush()
            self.sid = self.main.last_subject = sid           # what "Add to findings" suggests
            self.again = False
            self._show()
        if view is not None:
            self.views.setCurrentIndex(view)

    def _try_held(self):
        if self.sid and not self.ctl.findings.readable(self.sid):
            self.held_t.start()
        else:
            self.mark_dirty()

    def _show(self):
        d = self.ctl.subject(self.sid)
        held = d is None and self.sid is not None
        self.right.setVisible(d is not None)
        self.start.setVisible(d is None)
        self.start.setText("This cannot be read just now: another program is using its file. It is shown here as soon as it can be." if held else START)
        if held:
            self.held_t.start()
        if d is None:
            return
        self.loading = True
        if not self.name.isModified():
            self.name.setText(d["name"])
        self.kind.setCurrentIndex(max(0, self.kind.findData(d["kind"])))
        if not self.typed and self.box.edit.toPlainText() != d["text"]:
            self.box.edit.setPlainText(d["text"])
        self.loading = False
        style = f"style='text-decoration:none; color:{theme.GOLD}'"
        self.link.setText(f"Linked to <a href='show' {style}>{html.escape(d['link']['label'])}</a> &nbsp;\u00b7&nbsp; <a href='link' {style}>Change</a> "
                          f"&nbsp;\u00b7&nbsp; <a href='unlink' {style}>Unlink</a>" if d["link"] else
                          f"<a href='link' {style}>Link to a name or tag\u2026</a> to see the pages about it that you have not used yet.")
        self.views.setTabText(1, f"Findings ({len(d['findings'])})" if d["findings"] else "Findings")
        self.views.setTabVisible(2, bool(d["link"]))
        self.stale = {1, 2}
        self._fill()

    def _fill(self):
        """Fill the view that is looked at, if it is out of date. The others wait until they are."""
        i = self.views.currentIndex()
        d = self.ctl.subject(self.sid) if i in self.stale else None
        if d:
            self.stale.discard(i)
            (self._show_rows if i == 1 else self._show_unused)(d)

    def _show_rows(self, d):
        rows = findings.in_order(d["findings"])
        now = self.sid, [(r, self.ctl.page_of(r["source"])) for r in rows]
        if now == self.shown_rows:
            return
        self.shown_rows, keep = now, self._row_id()
        late = sum(findings.sort_key(r["date"]) is None for r in rows)
        self.told.setText("" if not rows else ("Double-click a finding to change it; click its source to see the page." + (
            f" {late} without a date PageTurner knows {'is' if late == 1 else 'are'} at the end." if late else "")))
        self.table.setRowCount(len(rows))
        bold = QFont(self.table.font())
        bold.setWeight(QFont.Weight.DemiBold)
        for i, r in enumerate(rows):
            source = r["source"]
            n = self.ctl.page_of(source)
            for c, (text, data) in enumerate(((when.shown(r["date"]), r["id"]), (r["text"], r["id"]), (r.get("place", ""), r["id"]), (source.get("cite", ""), (source["prefix"], n) if n is not None else web(source.get("cite", ""))),
                                              (", ".join(r["tags"]), r["tags"]))):
                it = QTableWidgetItem(text)
                it.setData(ID, data)
                it.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
                if c == DATE:
                    it.setFont(bold)
                    if text != r["date"]:
                        it.setToolTip(html.escape(f"Typed as: {r['date']}"))
                elif c in (SOURCE, TAGS) and data:
                    it.setForeground(QColor(theme.GOLD))
                    it.setToolTip("See where else this is used" if c == TAGS else html.escape(f"Open page {n} of {source['prefix']}" if n is not None else f"Open {data}"))
                elif c == SOURCE and source.get("prefix"):
                    it.setToolTip("Its page is no longer here: it was discarded")
                self.table.setItem(i, c, it)
            if r["id"] == keep:
                self.table.selectRow(i)
        self.table.resizeRowsToContents()

    def _show_unused(self, d):
        link, ix = d["link"], self.ctl.names
        label = html.escape(link["label"]) if link else ""
        style = f"style='text-decoration:none; color:{theme.GOLD}'"
        mentions = self.ctl.linked_mentions(link)
        used = self.ctl.pages_used(d) if mentions else set()
        left = {(p, n) for p, n, *_ in mentions} - used
        self.info.setVisible(bool(link))
        if not link:
            return
        mention_rows(self, SimpleNamespace(mentions=mentions), lambda p, n: (p, n) in left)
        aside = len(d["left_out"])
        back = f" {aside} left out: <a href='back' {style}>put {'it' if aside == 1 else 'them'} back</a>." if aside else ""
        if mentions:
            said = (f"{len(left)} page{'s' if len(left) != 1 else ''} that mention{'s' if len(left) == 1 else ''} {label} {'is' if len(left) == 1 else 'are'} "
                    "not in your findings. Names are found automatically and some are missed, so there may be others." if left else
                    f"Every page found that mentions {label} is in your findings. Names are found automatically and some are missed, so there may be others.")
        elif not ix.enabled and (link or {}).get("kind") != "tag":
            said = "Finding names is off (Settings, Entities and translation), so the pages that mention it are not known."
        elif not ix.ready or ix.done < ix.total:
            said = f"Names are still being looked for ({ix.done} of {ix.total} pages done)."
        else:
            said = f"{label} is no longer found under this name. Press <b>Change</b> above to choose it again."
        self.info.setText(said + back)

    def row_links(self):
        return (("leave", "Leave out"),)

    def _open(self, link):
        what, _, i = link.partition(":")
        if what == "leave" and i.isdigit() and int(i) < len(self.links):
            (prefix, n), d, sid = self.links[int(i)][0], self.ctl.subject(self.sid), self.sid
            before = d["left_out"]
            source = {k: v for k, v in self.ctl.as_source(prefix, n).items() if k != "cite"}
            if self.ctl.set_subject(sid, left_out=before + [source]):
                self.main.toast.show_message(f"Page {n} left out", lambda: self.ctl.set_subject(sid, left_out=before), "Undo")
        else:
            super()._open(link)

    # ------------------------------------------------------------ findings
    def _row_id(self, r=None):
        it = self.table.item(self.table.currentRow() if r is None else r, DATE)
        return it.data(ID) if it else None

    def _row(self, r=None):
        d, rid = self.ctl.subject(self.sid), self._row_id(r)
        return next((x for x in d["findings"] if x["id"] == rid), None) if d else None

    def _clicked(self, r, c):
        data = self.table.item(r, c).data(ID)
        if c == SOURCE and isinstance(data, str):
            QDesktopServices.openUrl(QUrl(data))
        elif c == SOURCE and data:
            self.main.open_page([tuple(data)], 0)
        elif c == TAGS and data:
            self.tags_menu(data).exec(self.table.viewport().mapToGlobal(self.table.visualItemRect(self.table.item(r, c)).bottomLeft()))

    def tags_menu(self, tags):
        """Where else each tag is: on pages, and on findings."""
        m, subjects = QMenu(self), self.ctl.subjects()
        for t in tags:
            pages = len(self.ctl.pages_tagged(t))
            on = [d["name"] for _s, d in subjects if any(t.lower() in (x.lower() for x in r["tags"]) for r in d["findings"])]
            if pages:
                m.addAction(icons.icon("photo"), f"{pages} page{'s' if pages != 1 else ''} tagged \u201c{t}\u201d", lambda t=t: self.main.show_tag(t))
            m.addAction(icons.icon("findings"), f"{len(on)} subject{'s' if len(on) != 1 else ''} with \u201c{t}\u201d", lambda t=t: self.q.setText(t))
        return m

    def _change(self, r=None):
        row = self._row(r)
        if row:
            self.main.findings_dialog().change(self.sid, row)

    def _menu(self, pos):
        row = self._row(self.table.rowAt(pos.y())) if self.table.rowAt(pos.y()) >= 0 else None
        if not row:
            return
        m = QMenu(self)
        m.addAction("Change\u2026", lambda: self.main.findings_dialog().change(self.sid, row))
        if row["source"].get("cite"):
            m.addAction("Copy the source", lambda: QApplication.clipboard().setText(row["source"]["cite"]))
        m.addSeparator()
        m.addAction("Remove", lambda: self._remove(row))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _remove(self, row):
        sid = self.sid
        if row and self.ctl.remove_finding(sid, row["id"]):
            self.main.toast.show_message("Finding removed", lambda: self.ctl.save_finding(sid, row), "Undo")

    def delete_key(self):
        if self.table.hasFocus():
            self._remove(self._row())

    # ------------------------------------------------------------ the subject
    def new_subject(self):
        d = QDialog(self)
        d.setWindowTitle("New subject")
        d.setMinimumWidth(460)
        lay = QVBoxLayout(d)
        lay.addWidget(QLabel("A person, place, organisation, period or anything else you are finding out about:"))
        row = QHBoxLayout()
        name, kind = QLineEdit(), kind_box()
        name.setAccessibleName("Name")
        row.addWidget(name, 1)
        row.addWidget(kind)
        lay.addLayout(row)
        bl = QHBoxLayout()
        bl.addStretch()
        cancel, ok = QPushButton("Cancel"), QPushButton("Create")
        ok.setObjectName("primary")
        ok.setDefault(True)
        ok.setEnabled(False)
        name.textChanged.connect(lambda t: (ok.setEnabled(bool(t.strip())), ok.setText("Open it" if self.ctl.findings.find(t) else "Create")))
        cancel.clicked.connect(d.reject)
        ok.clicked.connect(d.accept)
        bl.addWidget(cancel)
        bl.addWidget(ok)
        lay.addLayout(bl)
        if d.exec() and name.text().strip():
            sid = self.ctl.new_subject(name.text(), kind.currentData())
            if sid:
                self.q.clear()
                self.show_subject(sid)
                self.refresh()

    def _link(self, what):
        d = self.ctl.subject(self.sid)
        if what == "show":
            now = self.ctl.linked_names(d["link"])
            if d["link"]["kind"] == "tag":
                self.main.show_tag(d["link"]["label"])
            else:
                self.main.show_name(*(now[0].kind, now[0].label) if now else (d["link"]["kind"], d["link"]["label"]))
        elif what == "unlink":
            before, sid = d["link"], self.sid
            if self.ctl.set_subject(sid, link=None):
                self.main.toast.show_message("No longer linked", lambda: self.ctl.set_subject(sid, link=before), "Undo")
        else:
            ask = LinkDialog(self.ctl, d["name"], self)
            if ask.exec() and ask.chosen():
                self.ctl.set_subject(self.sid, link=self.ctl.link_to(ask.chosen()))

    def _delete_subject(self):
        self.flush()
        sid, d = self.sid, self.ctl.subject(self.sid)
        if d and self.ctl.delete_subject(sid):
            self.main.toast.show_message(f"{d['name']} deleted, with its findings", lambda: (self.ctl.restore_subject(sid), self.show_subject(sid)), "Undo")

    def _csv(self):
        d = self.ctl.subject(self.sid)
        p, _ = QFileDialog.getSaveFileName(self, "Save the findings", f"{self.ctl.cfg['base_dir']}/{safe_prefix(d['name'])}_findings.csv", "CSV (*.csv)")
        if not p:
            return
        try:
            findings.write_csv(p, d, self.ctl.page_of)
        except OSError as e:
            self.main.toast.show_message(f"Not saved: {e}")
            return
        self.main.toast.show_message(f"Saved {p.replace(chr(92), '/').rsplit('/', 1)[-1]}")

    def _folder(self):
        self.flush()
        self.ctl.write_copies()
        self.ctl.open_folder(self.ctl.findings.folder())
