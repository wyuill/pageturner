""""Before you leave", from "I've finished": the results of leaving_check for every piece, with what can be done about them, and a PDF."""
import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout

from pageturner import leaving_check
from pageturner.ui import theme

MOST = 6                                 # so many pieces are named in one line


class LeavingDialog(QDialog):
    done = Signal(object)                # results, from the worker thread

    def __init__(self, ctl, main):
        super().__init__(main)
        self.ctl, self.main = ctl, main
        self.go = None                   # (piece, page) to show after closing
        self.results, self._files, self._counted, self._repaired = [], None, False, False
        self.setWindowTitle("Before you leave")
        self.resize(720, 460)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)
        self.heading = QLabel()
        self.heading.setWordWrap(True)
        self.heading.setStyleSheet("font-size: 19pt; font-weight: 700;")
        lay.addWidget(self.heading)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextFormat(Qt.TextFormat.RichText)
        self.result.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.result.setStyleSheet("font-size: 13pt;")
        self.result.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse | Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.result.linkActivated.connect(self._page)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setWidget(self.result)
        lay.addWidget(area, 1)
        row = QHBoxLayout()

        def button(words, fn, name=""):
            b = QPushButton(words)
            b.setObjectName(name)
            b.clicked.connect(lambda: fn())
            row.addWidget(b)
            return b
        self.copy = button("Copy from the phone", self._copy, "primary")
        self.fix = button("Copy to the backup", lambda: self.run(repair=True), "primary")
        self.choose = button("Choose a backup folder\u2026", self._choose, "primary")
        self.again = button("Check again", self.run)
        row.addStretch()
        self.pdf = button("Export PDF", self._export)
        self.pdf.setToolTip(f"One PDF of all pages of {ctl.piece_name(ctl.eng.prefix)}, with a summary of warnings and word-list matches. "
                            "It is saved in the piece's _export folder. (Ctrl+E)")
        self.pdf.setEnabled(bool(ctl.pages))
        button("Close", self.accept)
        lay.addLayout(row)
        self._saving = QTimer(self, interval=500, timeout=self._saved)       # looks again once the last photo is saved
        self._count_t = QTimer(self, interval=300, timeout=self._count)
        self.done.connect(self._checked)
        ctl.elsewhere.connect(self._have_counted)
        self.run()

    def run(self, repair=False):
        """Comparing every file takes a moment, so it is done off the screen's thread. So is looking through the other pieces."""
        for b in (self.copy, self.fix, self.again, self.choose):
            b.setEnabled(False)
        self.heading.setText("Copying to the backup\u2026" if repair else "Checking every photo\u2026")
        self._files, self._counted = None, False
        ctl = self.ctl
        prefix, base, backup, waiting = ctl.eng.prefix, ctl.cfg["base_dir"], ctl.cfg.get("backup_dir"), ctl.eng.busy() > 0
        self._saving.start() if waiting else self._saving.stop()

        def work():
            failed = 0
            try:
                if repair and backup:
                    failed = leaving_check.repair(leaving_check.not_backed_up(base, backup))
                out = leaving_check.check(base, backup, prefix, waiting)
                if failed:
                    out.insert(0, ("problem", f"{failed} file(s) could not be copied."))
            except OSError as e:
                out = [("problem", f"The check could not be finished ({e}).")]
            try:
                self.done.emit(out)
            except RuntimeError:            # the window was closed meanwhile
                pass
        threading.Thread(target=work, daemon=True).start()
        self._count()

    def _count(self):
        """Not while the pieces are still loading, or being counted already: then a little later."""
        self._count_t.stop() if self.ctl.count_elsewhere() else self._count_t.start()

    def _have_counted(self):
        self._counted = not self._count_t.isActive()
        self._show()

    def _checked(self, results):
        self._files = results
        self._show()

    def _saved(self):
        if not self.ctl.eng.busy():
            self.run()

    def _show(self):
        if self._files is None or not self._counted:
            return
        left = [(level, what + (": " + self._links(pieces) if pieces else "")) for level, what, pieces in leaving_check.to_do(self.ctl.totals(), self.ctl.eng.prefix)]
        rank = {"problem": 0, "check": 1, "ok": 2}
        self.results = sorted(left + self._files, key=lambda r: rank[r[0]])
        wrong = sum(level == "problem" for level, _t in self.results)
        self.heading.setText("Something needs you first" if wrong else "Your photos are saved" if any(level == "check" for level, _t in self.results) else "All done")
        self.result.setText("<table cellspacing='0' cellpadding='6'>" + "".join(
            f"<tr><td style='color:{theme.level_color(level)}; font-weight:700'>{theme.LEVELS[level][2]}</td><td>{text}</td></tr>" for level, text in self.results) + "</table>")
        self.again.setEnabled(True)
        copying = any("from the backup" in t or "from their backup" in t for _l, t in self._files)
        for b, on in ((self.copy, any("Copy from the phone" in t for _l, t in self._files)), (self.fix, copying), (self.choose, not self.ctl.cfg.get("backup_dir"))):
            b.setEnabled(on)
            b.setVisible(on)

    def _links(self, pieces):
        said = [f"<a style='color:{theme.GOLD}' href='{piece}|{ns[0]}'>{self.ctl.piece_name(piece)}, {leaving_check.pages(ns)}</a>" for piece, ns in pieces[:MOST]]
        more = len(pieces) - MOST
        return "; ".join(said) + (f"; and {more} more piece{'s' if more != 1 else ''}" if more > 0 else "")

    def _page(self, link):
        piece, _bar, n = link.rpartition("|")
        self.go = piece, next(m for m in self.ctl.totals()[piece]["problem"] + self.ctl.totals()[piece]["check"] if str(m) == n)
        self.accept()

    def _copy(self):
        """The photos that are still only on the phone."""
        self.ctl.copy_again()
        self.run()

    def _choose(self):
        if self.main.choose_backup(self):
            self.run(repair=True)

    def _export(self):
        self.ctl.export()
        self.accept()
