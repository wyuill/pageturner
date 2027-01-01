"""Analysis > Entities (a list of the people, places, organisations and dates found) and Network (how they join documents)."""
import csv
import html
import os
from collections import Counter
from functools import partial

from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QCompleter, QDialog, QFileDialog, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPushButton, QSlider,
                               QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from pageturner import entities
from pageturner import language_models as lm
from pageturner.excel import safe_row
from pageturner.pages import load_meta
from pageturner.search import sentence_context, span_box
from pageturner.settings import save_cfg
from pageturner.ui import icons, theme
from pageturner.ui.widgets.granularity import Granularity
from pageturner.ui.widgets.network_view import NetworkView, shape
from pageturner.ui.workspaces.analysis import _Tab, piece_label

DOUBTFUL_TIP = ("The deep read makes up names and dates where it cannot read a page. Names that only it has seen are left out unless "
                "you tick this.")


def swatch(kind, size=16):
    """A kind's shape and colour, for filters and lists."""
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(size, size)
    p.setPen(QColor(theme.TEXT) if kind == "document" else Qt.PenStyle.NoPen)
    p.setBrush(QColor(theme.PANEL if kind == "document" else theme.KIND_C[kind]))
    p.drawPath(shape(kind, size * 0.72))
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def mention_rows(tab, name, only=None):
    """Fill a tab's list with every mention of a name, in its sentence. only(piece, page) can leave pages out."""
    ctl = tab.ctl
    tab.start_rows()
    out = []
    for key, mentions in entities.pages_of(name) if name else []:
        pg = ctl.hub.get(*key) or {"ocr": {"lines": []}}     # a page can be tagged before it is read
        if only and not only(*key):
            continue
        body, plain, quotes = [], [], []
        for _p, _n, where, li, a, b, text in mentions:
            if where == "tag":
                plain.append(text)
                body.append(f"<span style='background:{theme.SEARCH_C}; color:white; font-weight:700'>&nbsp;Your tag&nbsp;</span> <b>{html.escape(text)}</b>")
                continue
            lines = (pg.get("deep") or {}).get("lines", []) if where == "deep" else pg["ocr"]["lines"]
            if li >= len(lines) or lines[li]["text"][a:b] != text:
                continue                                     # read again since
            tab.extra.setdefault(key, []).append({"box": span_box(lines[li], a, b), "strength": "SEARCH"})
            before, match, after = sentence_context(lines, li, a, b)
            deep = f" <span style='color:{theme.MUTED}'>\u25c6</span>" if where == "deep" and not lines[li].get("edited") else ""
            plain.append(before + match + after)
            quotes.append((before + match + after).strip())
            body.append(f"{html.escape(before)}<b>{html.escape(match)}</b>{html.escape(after)}{deep}")
        if body:
            tab.keys.append(key)
            i = tab.add_link(key, text=lambda plain=plain: "\n".join(plain), quote=lambda quotes=quotes: " \u2026 ".join(dict.fromkeys(quotes)))
            out.append(partial(tab.page_row, i, f"<a href='open:{i}' style='text-decoration:none'><b>{piece_label(ctl, key[0])}Page {key[1]}</b></a>"
                               "<br>" + "<br>".join(body)))
    tab.list.show_rows(out, keep=tab.again)


class InstallBar(QWidget):
    """"Not installed yet" with a button that fetches what is missing."""

    def __init__(self, ctl, parts, text):
        super().__init__()
        self.ctl, self.parts, self.text = ctl, parts, text
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel()
        self.label.setWordWrap(True)
        lay.addWidget(self.label, 1)
        self.btn = QPushButton()
        self.btn.setObjectName("primary")
        self.btn.clicked.connect(self._go)
        lay.addWidget(self.btn)
        ctl.models_changed.connect(self.check)
        self.check()

    def check(self, error=""):
        need = lm.missing(self.ctl.cfg, self.parts)
        self.setVisible(bool(need))
        self.label.setText(html.escape(f"The download did not finish: {error}" if error else self.text))
        self.btn.setText(f"Download ({lm.size_text(need)})")
        self.btn.setEnabled(not self.ctl.installing)

    def _go(self):
        self.btn.setEnabled(False)
        self.btn.setText("Downloading\u2026")
        self.ctl.install_models(self.parts)


class _NamesBase(_Tab):
    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.install = InstallBar(ctl, ["names", "places"], "For better results, download the name finder and the list of places. They "
                                  "run on this computer. Until then names are found only by rank, unit number and your word list.")
        self.lay.insertWidget(0, self.install)
        ctl.names_changed.connect(self.mark_dirty)

    def progress(self):
        ix = self.ctl.names
        if not ix.enabled:
            return "Finding names is off (Settings, Entities and translation)."
        if ix.total and ix.done < ix.total:
            return f"Looking for names in the background: {ix.done} of {ix.total} pages done."
        return "" if ix.ready else "Looking for names\u2026"

    def correct(self, changes, said):
        """Save a correction, and offer to undo it."""
        undo = self.ctl.correct_names(changes)
        if undo is not None:
            self.main.toast.show_message(said, lambda: self.ctl.correct_names(undo), "Undo")

    def name_menu(self, name, pos):
        """What you can do with a name: combine it with another, say what it is, or remove it."""
        if name is None or name.kind == "date":
            return
        fixes = self._fixes()
        if fixes is None:
            return
        keys = entities.form_keys(name, fixes)
        m = QMenu(self)
        m.addAction("Write up findings on this\u2026", lambda: self.main.write_about(name))
        m.addSeparator()
        m.addAction("Combine with another\u2026", lambda: self.join([name]))
        for kind, word in (("person", "a person"), ("place", "a place"), ("org", "an organisation")):
            if kind != name.kind:
                m.addAction(f"This is {word}", lambda k=kind, w=word: self.correct(
                    {x: f"{k}|{name.label}" for x in keys}, f"{name.label} is now {w}"))
        if len(name.forms) > 1:
            sub = m.addMenu("One spelling is someone or somewhere else")
            for f, n in name.forms.most_common(25):
                sub.addAction(f"{f} ({n})", lambda f=f: self.correct(
                    {entities.form_key(name.kind, f): f"{name.kind}|{f}"}, f"{f} is now a name of its own"))
        if name.kind != "tag":                               # a tag is yours: take it off the page instead
            m.addSeparator()
            m.addAction("Not a name: remove it", lambda: self.correct({x: "" for x in keys}, f"{name.label} removed"))
        m.exec(pos)

    def _fixes(self):
        """Your corrections, or None (and a message) if the file cannot be read."""
        try:
            return self.ctl.names.store.corrections()
        except OSError as e:
            self.main.toast.show_message(str(e))

    def join(self, names):
        """Say that these names are one, or that a single name is the same as another."""
        names, fixes = [n for n in names if n.kind != "date"], self._fixes()
        if not names or fixes is None:
            return
        d = JoinDialog(names, self.ctl.names.names, self)
        if d.exec():
            kind, label, into = d.chosen()
            gone = [n.label for n in names if into is None or n.id != into.id]
            self.correct(entities.join_changes(names, kind, label, fixes, into, d.word()),
                         f"{gone[0] if len(gone) == 1 else f'{len(gone)} names'} combined as {label}")


class JoinDialog(QDialog):
    """Which name these should be, and whether the word that is different means the same in every name."""

    def __init__(self, names, every, parent=None):
        super().__init__(parent)
        self.names, one = names, len(names) == 1
        self.setWindowTitle("Combine with another" if one else "Combine names")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        what = QLabel(f"<b>{html.escape(names[0].label)}</b> is the same as:" if one else
                      "These are all the same:<br><b>" + "<br>".join(html.escape(n.label) for n in names[:12])
                      + (f"<br>and {len(names) - 12} more" if len(names) > 12 else "") + "</b><br><br>Call them:")
        what.setWordWrap(True)
        lay.addWidget(what)
        self.box = QComboBox()
        self.box.setEditable(True)
        self.box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.box.setAccessibleName("The name to use")
        ids = {n.id for n in names}
        others = sorted((n for n in every if n.kind != "date" and n.id not in ids),
                        key=lambda n: (n.kind != names[0].kind, n.label.lower()))
        self.options = ([] if one else sorted(names, key=lambda n: -len(n.mentions))) + others
        for n in self.options:
            self.box.addItem(QPixmap(swatch(n.kind)), n.label)
        if one:
            self.box.setCurrentIndex(-1)
            self.box.lineEdit().setPlaceholderText("Choose, or type a name")
        comp = self.box.completer()
        comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        lay.addWidget(self.box)
        self.every_name = QCheckBox()
        lay.addWidget(self.every_name)
        note = QLabel("The words on the pages are not changed, and you can take this back in Corrections.")
        note.setObjectName("info")
        note.setWordWrap(True)
        lay.addWidget(note)
        bl = QHBoxLayout()
        self.ok = QPushButton("Combine")
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self.accept)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        bl.addStretch()
        bl.addWidget(cancel)
        bl.addWidget(self.ok)
        lay.addLayout(bl)
        self.box.editTextChanged.connect(lambda _t: self._check())
        self._check()

    def chosen(self):
        """(kind, label, the name it already is or None)."""
        text = " ".join(self.box.currentText().split())
        i = self.box.currentIndex()
        if i < 0 or self.box.itemText(i) != text:
            i = self.box.findText(text, Qt.MatchFlag.MatchFixedString)
        return (self.options[i].kind, self.options[i].label, self.options[i]) if i >= 0 else (self.names[0].kind, text, None)

    def _apart(self):
        """(word, the word it should be): the first name that differs from the chosen one by just one word."""
        label = self.chosen()[1]
        return next((w for n in self.names if (w := entities.word_apart(n.label, label))), None)

    def word(self):
        return self._apart() if self.every_name.isChecked() else None

    def _check(self):
        label, apart = self.chosen()[1], self._apart()
        self.ok.setEnabled(bool(entities.fold(label)))
        self.every_name.setVisible(bool(apart))
        if apart:
            self.every_name.setText(f"Treat \u201c{apart[0]}\u201d as \u201c{apart[1]}\u201d in every other name too")
        else:
            self.every_name.setChecked(False)


class CorrectionsDialog(QDialog):
    """Your corrections, any of which can be taken back."""

    def __init__(self, tab):
        super().__init__(tab)
        self.tab = tab
        self.setWindowTitle("Your corrections to entities")
        self.resize(640, 480)
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._fill()
        words = QLabel("<b>Words that mean the same.</b> Treat one word as another in every name and when searching by meaning.")
        words.setWordWrap(True)
        lay.addWidget(words)
        row = QHBoxLayout()
        self.written, self.shown = QLineEdit(), QLineEdit()
        self.written.setPlaceholderText("e.g. Laibach")
        self.shown.setPlaceholderText("e.g. Ljubljana")
        self.written.setAccessibleName("The word as written")
        self.shown.setAccessibleName("The word it should be")
        add = QPushButton("Add")
        add.clicked.connect(self._add)
        for w in (QLabel("Treat"), self.written, QLabel("as"), self.shown, add):
            row.addWidget(w, int(isinstance(w, QLineEdit)))
        lay.addLayout(row)
        mine = QLabel("<b>What you have changed</b>")
        lay.addWidget(mine)
        lay.addWidget(self.list)
        bl = QHBoxLayout()
        back = QPushButton("Take back the selected corrections")
        back.clicked.connect(self._back)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        for b in (add, back, close):
            b.setAutoDefault(False)
        self.shown.returnPressed.connect(self._add)
        bl.addWidget(back)
        bl.addStretch()
        bl.addWidget(close)
        lay.addLayout(bl)

    def _add(self):
        a, b = " ".join(self.written.text().split()), " ".join(self.shown.text().split())
        if not entities.fold(a) or not entities.fold(b) or entities.fold(a) == entities.fold(b):
            return
        ctl = self.tab.ctl
        if ctl.correct_names(entities.same_word_changes(a, b, ctl.names.store.corrections())) is not None:
            self.written.clear()
            self.shown.clear()
            self._fill()

    def _fill(self):
        self.list.clear()
        for k, v in sorted(self.tab.ctl.names.store.corrections().items()):
            kind, *form = k.split("|")
            if kind == "word":
                it = QListWidgetItem(f"{form[0]} (in any name)  \u2192  {v.split('|', 1)[1]}")
                it.setData(Qt.ItemDataRole.UserRole, k)
                self.list.addItem(it)
                continue
            what = "not a name" if not v else f"{v.split('|', 1)[1]} ({entities.KIND_NAMES.get(v.split('|')[0], '').lower()})"
            it = QListWidgetItem(f"{' '.join(x for x in form if x)} ({entities.KIND_NAMES.get(kind, kind).lower()})  \u2192  {what}")
            it.setData(Qt.ItemDataRole.UserRole, k)
            self.list.addItem(it)

    def _back(self):
        chosen = self.list.selectedItems()
        if chosen and self.tab.ctl.correct_names({i.data(Qt.ItemDataRole.UserRole): None for i in chosen}) is not None:
            for i in chosen:
                self.list.takeItem(self.list.row(i))


class NamesTab(_NamesBase):
    COLS = ("Name", "Mentions", "Pages", "Pieces", "Where or when", "Also written")

    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        self.kind = QComboBox()
        self.kind.addItem("All kinds", "")
        for k in entities.KINDS:
            self.kind.addItem(QPixmap(swatch(k)), entities.KIND_NAMES[k], k)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Filter names (any spelling)\u2026")
        self.q.setClearButtonEnabled(True)
        self.all = QCheckBox("All pieces")
        self.all.setChecked(True)
        self.all.setToolTip("Untick to list only names in the open piece")
        self.doubtful = QCheckBox("Include deep-read only")
        self.doubtful.setToolTip(DOUBTFUL_TIP)
        self.join_btn = QPushButton("Combine\u2026")
        self.join_btn.setToolTip("<b>For names that are the same thing written differently.</b><br>Select them in the list (hold Ctrl to choose "
                                 "several), then press this. With one selected, you choose what it is the same as.")
        self.join_btn.clicked.connect(lambda: self.join(self._selected()))
        fixes = QPushButton("Corrections\u2026")
        fixes.setToolTip("The names you have combined, changed or removed, any of which can be taken back, and words that mean the same.")
        fixes.clicked.connect(self._corrections)
        save = QPushButton("Save as CSV\u2026")
        save.setIcon(icons.icon("export"))
        save.setToolTip("Save this list, one line per page a name is on, for Excel")
        save.clicked.connect(self._save)
        for w in (self.kind, self.q, self.all, self.doubtful, self.join_btn, fixes, save):
            self.top.addWidget(w, int(w is self.q))
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.setToolTip("Click a name to see where it is. Hold Ctrl and click to choose several, to combine them. Right-click to correct one.")
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        h.setStretchLastSection(True)
        for i, w in enumerate((210, 84, 66, 66, 190)):
            self.table.setColumnWidth(i, w)
        self.lay.removeWidget(self.list)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.table)
        split.addWidget(self.list)
        split.setSizes([640, 520])
        self.lay.addWidget(split, 1)
        self.shown, self.current, self.several = [], None, set()       # several: the ids of all the selected names
        self._t = QTimer(self, singleShot=True, interval=250, timeout=self.refresh)
        self.q.textChanged.connect(lambda _t: self._t.start())
        self.kind.currentIndexChanged.connect(lambda _i: self.refresh())
        self.all.toggled.connect(lambda _b: self.refresh())
        self.doubtful.toggled.connect(lambda _b: self.refresh())
        self.table.itemSelectionChanged.connect(self._pick)

    def show_name(self, kind, label):
        """List just this name, and where it is."""
        self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
        self.all.setChecked(True)
        self.q.setText(label)
        self.refresh()
        self._t.stop()
        from pageturner.places import fold
        row = next((i for i, (n, _p) in enumerate(self.shown) if fold(n.label) == fold(label)), 0)
        if self.shown:
            self.table.selectRow(row)
        return bool(self.shown)

    def _wanted(self):
        """[(name, {(piece, page): mentions})] to list."""
        from pageturner.places import fold
        kind, q, here = self.kind.currentData(), fold(self.q.text()), None if self.all.isChecked() else self.ctl.eng.prefix
        out = []
        for n in self.ctl.names.names:
            if (kind and n.kind != kind) or (not self.doubtful.isChecked() and n.doubtful()):
                continue
            if q and q not in fold(n.label) and not any(q in fold(f) for f in n.forms):
                continue
            pages = {k: c for k, c in n.pages().items() if here is None or k[0] == here}
            if pages:
                out.append((n, pages))
        return sorted(out, key=lambda x: (-sum(x[1].values()), x[0].label.lower()))

    def refresh(self):
        super().refresh()
        rows = self._wanted()
        self.shown = rows[:2000]
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.shown))
        select, chosen = -1, QItemSelection()
        model = self.table.model()
        for i, (n, pages) in enumerate(self.shown):
            where = ", ".join(dict.fromkeys(x for x in (n.place["region"], n.place["country"]) if x and x != n.label)) if n.place else ""
            others = ", ".join(f for f, _c in n.forms.most_common(8) if f.lower() != n.label.lower()) if n.kind != "date" else ""
            for c, text in enumerate((n.label, sum(pages.values()), len(pages), len({p for p, _n in pages}), where, others)):
                it = QTableWidgetItem(str(text))
                if c == 0:
                    it.setIcon(QPixmap(swatch(n.kind)))
                    it.setToolTip(entities.KIND_NAMES[n.kind])
                elif c < 4:
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                elif c == 5:
                    it.setToolTip(html.escape(text))
                self.table.setItem(i, c, it)
            if n.id == self.current:
                select = i
            if n.id in self.several:
                chosen.select(model.index(i, 0), model.index(i, len(self.COLS) - 1))
        self.table.clearSelection()
        if select >= 0:
            self.table.selectRow(select)
            self.table.selectionModel().select(chosen, QItemSelectionModel.SelectionFlag.Select)
        self.table.blockSignals(False)
        more = f" Showing the first {len(self.shown)}." if len(rows) > len(self.shown) else ""
        self.say(" ".join(x for x in (self.progress(), f"{len(rows)} name{'s' if len(rows) != 1 else ''}.{more} Some are wrong or missed: check the photo. "
                                      "Right-click one to correct it.") if x),
                 "Found automatically, from text that is often misread.<br>If two are the same thing, select both (hold Ctrl) and press <b>Combine</b>.")
        self._pick()

    def _pick(self):
        rows = {i.row() for i in self.table.selectedIndexes()}
        r = self.table.currentRow() if self.table.currentRow() in rows else min(rows, default=-1)
        name = self.shown[r][0] if 0 <= r < len(self.shown) else None
        self.current = name.id if name else self.current
        picked = self._selected()
        self.several = {n.id for n in picked}
        can = [n for n in picked if n.kind != "date"]
        self.join_btn.setEnabled(bool(can))
        self.join_btn.setText(f"Combine {len(can)}\u2026" if len(can) > 1 else "Combine\u2026")
        here = None if self.all.isChecked() else (lambda p, _n: p == self.ctl.eng.prefix)
        mention_rows(self, name, here)

    def _selected(self):
        return [self.shown[r][0] for r in sorted({i.row() for i in self.table.selectedIndexes()}) if r < len(self.shown)]

    def _menu(self, pos):
        r = self.table.rowAt(pos.y())
        several = [n for n in self._selected() if n.kind != "date"]
        if 0 <= r < len(self.shown) and len(several) > 1 and self.shown[r][0] in several:
            fixes = self._fixes()
            if fixes is None:
                return
            m = QMenu(self)
            m.addAction(f"Combine these {len(several)}\u2026", lambda: self.join(several))
            if not any(n.kind == "tag" for n in several):
                m.addAction("Not names: remove them", lambda: self.correct(
                    {k: "" for n in several for k in entities.form_keys(n, fixes)}, f"{len(several)} names removed"))
            m.exec(self.table.viewport().mapToGlobal(pos))
        elif 0 <= r < len(self.shown):
            self.name_menu(self.shown[r][0], self.table.viewport().mapToGlobal(pos))

    def _corrections(self):
        try:
            CorrectionsDialog(self).exec()
        except OSError as e:
            self.main.toast.show_message(str(e))

    def _save(self):
        p, _ = QFileDialog.getSaveFileName(self, "Save the names", os.path.join(self.ctl.cfg["base_dir"], "names.csv"), "CSV (*.csv)")
        if not p:
            return
        try:
            write_csv(p, self._wanted())
        except OSError as e:
            self.main.toast.show_message(f"Not saved: {e}")
            return
        self.main.toast.show_message(f"Saved {os.path.basename(p)}")


def write_csv(path, rows):
    """One line per name and page. Dates are written year first (1944-06-06, or 1944-06 when the day is not known)."""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["kind", "name", "piece", "page", "mentions", "as_written", "date", "town", "county", "region", "country"])
        for n, pages in rows:
            forms = {}
            for m in n.mentions:
                forms.setdefault((m[0], m[1]), Counter())[m[6]] += 1
            iso = "-".join(f"{x:02d}" for x in n.date if x) if n.date else ""
            spot = [n.place["name"] if n.place["level"] == "town" else "", n.place["county"], n.place["region"],
                    n.place["country"]] if n.place else [""] * 4
            for (piece, page), count in sorted(pages.items()):
                w.writerow(safe_row([n.kind, n.label, piece, page, count, "; ".join(forms[(piece, page)]), iso] + spot))


class NetworkTab(_NamesBase):
    def __init__(self, ctl, main):
        super().__init__(ctl, main)
        c = ctl.cfg
        self.kinds = {}
        for k in entities.KINDS:
            b = self.kinds[k] = QCheckBox(entities.KIND_NAMES[k])
            b.setIcon(QPixmap(swatch(k)))
            b.setChecked(True)
            b.toggled.connect(lambda _b: self._soon())
            self.top.addWidget(b)
        self.top.addSpacing(10)
        self.docs = QComboBox()
        for label, data in (("Pieces", "piece"), ("Items in pieces", "item"), ("Pages", "page")):
            self.docs.addItem(label, data)
        self.docs.setToolTip("What counts as one document. Items are the ones you marked in Check photos (e.g. each war diary in a piece).")
        self.mode = QComboBox()
        self.mode.addItem("Joined to documents", False)
        self.mode.addItem("Joined to each other", True)
        self.mode.setToolTip("<b>To documents</b>: a line is thicker the more often the name is mentioned there.<br>"
                             "<b>To each other</b>: a line is thicker the more pages both names are on.")
        self.scope = QComboBox()
        self.scope.addItem("All pieces", True)
        self.scope.addItem("Open piece", False)
        for label, w in (("", self.mode), ("By:", self.docs), ("In:", self.scope)):
            if label:
                self.top.addWidget(QLabel(label))
            self.top.addWidget(w)
            w.currentIndexChanged.connect(lambda _i: self._soon())
        self.top.addStretch()

        second = QHBoxLayout()
        self.place = Granularity("place", c.get("names_place_level", "town"))
        self.date = Granularity("date", c.get("names_date_size", "month"))
        self.place.changed.connect(lambda v: self._keep("names_place_level", v))
        self.date.changed.connect(lambda v: self._keep("names_date_size", v))
        second.addWidget(self.place)
        second.addWidget(self.date)
        self.many_l = QLabel()
        self.many = QSlider(Qt.Orientation.Horizontal)
        self.many.setRange(1, 20)
        self.many.setValue(5)
        self.many.setFixedWidth(110)
        self.many.setAccessibleName("How many names to show")
        self.many.setToolTip("How many names to show: all your tags, then the most mentioned")
        self.many.valueChanged.connect(lambda _v: self._soon())
        second.addWidget(self.many_l)
        second.addWidget(self.many)
        self.shared = QCheckBox("Only names in 2 or more documents")
        self.shared.setChecked(True)
        self.shared.setToolTip("Names that join documents together, and all your tags. Untick to show every name.")
        self.doubtful = QCheckBox("Include deep-read only")
        self.doubtful.setToolTip(DOUBTFUL_TIP)
        for w in (self.shared, self.doubtful):
            w.toggled.connect(lambda _b: self._soon())
        second.addWidget(self.shared)
        second.addStretch()
        self.lay.insertLayout(2, second)

        self.lay.removeWidget(self.list)
        self.view = NetworkView()
        self.view.picked.connect(self._picked)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._menu)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find a name in the picture\u2026")
        self.find.returnPressed.connect(self._find)
        sl.addWidget(self.find)
        self.title = QLabel()
        self.title.setObjectName("panelTitle")
        self.title.setWordWrap(True)
        sl.addWidget(self.title)
        sl.addWidget(self.list, 1)
        whole = QPushButton("Show the whole picture")
        whole.clicked.connect(self.view.fit)
        sl.addWidget(self.doubtful)
        sl.addWidget(whole)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.view)
        split.addWidget(side)
        split.setSizes([860, 340])
        split.setStretchFactor(0, 3)
        self.lay.addWidget(split, 1)
        self.names, self.items = {}, {}
        self._t = QTimer(self, singleShot=True, interval=200, timeout=self.refresh)

    def _soon(self):
        self._t.start()

    def _keep(self, key, value):
        self.ctl.cfg[key] = value
        save_cfg(self.ctl.cfg)
        self._soon()

    def _documents(self):
        """A function (piece, page) -> (id, label) for the chosen kind of document."""
        here = None if self.scope.currentData() else self.ctl.eng.prefix
        size, notes, base = self.docs.currentData(), self.ctl.notes, self.ctl.cfg["base_dir"]
        items = {}
        if size == "item":
            pages = {}
            for piece, n in self.ctl.hub.pages.copy():
                if here is None or piece == here:
                    pages.setdefault(piece, []).append(n)
            for piece, ns in pages.items():
                if notes.items(piece):                       # only these need their pages' ids
                    ids = {n: load_meta(base, piece, n).get("uid") for n in ns}
                    items.update({(piece, n): (f"{piece}/{item['id']}", item["title"]) for item, got in notes.item_ranges(piece, ids) for n in got})

        def document(piece, n):
            if here is not None and piece != here:
                return None
            if size == "page":
                return f"{piece}/{n}", f"Page {n}" if here else f"{piece} p.{n}"
            return items.get((piece, n)) or (piece, piece)
        return document

    def refresh(self):
        super().refresh()
        top = self.many.value() * 10
        self.many_l.setText(f"Names: <b>up to {top}</b>")
        kinds = {k for k, b in self.kinds.items() if b.isChecked()}
        level = self.place.value()
        names = [n for n in entities.regroup([n for n in self.ctl.names.names if n.kind in kinds], level, self.date.value(),
                                             self.doubtful.isChecked())]
        self.names = {n.id: n for n in names}
        self.document_of = self._documents()
        together = self.mode.currentData()
        nodes, links = entities.network(names, self.document_of, top, self.shared.isChecked(), together)
        self.docs_shown = {k: v["label"] for k, v in nodes.items() if v["kind"] == "document"}
        self.view.set_network(nodes, links, "shared pages" if together else "mentions")
        count = len(nodes) - len(self.docs_shown)
        said = f"{count} names" + (f" in {len(self.docs_shown)} documents." if self.docs_shown else ".")
        if not count:
            said = ("No name is in two or more of these documents yet. Untick \u201cOnly names in 2 or more documents\u201d to see them all."
                    if self.shared.isChecked() else "No names to show yet.")
        else:
            said += " Click a shape to see where it is."
            if self.shared.isChecked() and all(v["documents"] < 2 for v in nodes.values()):      # only tags
                said += " No name is in two or more of these documents yet. Untick \u201cOnly names in 2 or more documents\u201d to see them all."
        self.say(" ".join(x for x in (self.progress(), said) if x), "A bigger shape is mentioned more often. A thicker line means " + (
            "more pages with both." if together else "that it is mentioned more often there.") + "<br>Right-click a shape to correct the name.")
        self._picked(self.view.chosen)

    def _picked(self, id_):
        name = self.names.get(id_)
        if name:
            self.title.setText(f"{name.label} \u00b7 {entities.KIND_NAMES[name.kind]}")
            mention_rows(self, name, lambda p, n: self.document_of(p, n) is not None)
        elif id_ in self.docs_shown:
            self.title.setText(self.docs_shown[id_])
            mention_rows(self, None)
            joined = sorted(((c, n) for l in self.view.lines if id_ in (l.a.id, l.b.id) for n in (l.a, l.b) if n.id != id_
                             for c in [sum(self._in(m, id_) for m in self.names[n.id].mentions)]), key=lambda x: (-x[0], x[1].node["label"]))
            self.list.set_rows("".join(f"<p><b>{html.escape(n.node['label'])}</b> <span style='color:{theme.MUTED}'>{entities.KIND_NAMES[n.node['kind']]}, "
                                       f"{c}</span></p>" for c, n in joined))
        else:
            self.title.setText("Click a shape to see where it is")
            mention_rows(self, None)

    def _in(self, mention, id_):
        d = self.document_of(mention[0], mention[1])
        return d is not None and "doc:" + d[0] == id_

    def _find(self):
        from pageturner.places import fold
        q = fold(self.find.text())
        hit = next((k for k, i in self.view.items_.items() if q and (q in fold(i.node["label"]) or (
            k in self.names and any(q in fold(f) for f in self.names[k].forms)))), None)
        if hit:
            self.view.show_name(hit)
        elif q:
            self.main.toast.show_message("Not in this picture. Try showing more names, or the Entities tab.")

    def _menu(self, pos):
        it = self.view.itemAt(pos)
        name = self.names.get(getattr(it, "id", ""))
        if name and name.kind in ("person", "org") or name and self.place.value() in ("exact", "town"):
            self.name_menu(name, self.view.viewport().mapToGlobal(pos))
