""""Before you leave": the results of leaving_check, with a button to repair the backup."""
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from pageturner import leaving_check
from pageturner.ui import theme


class LeavingDialog(QDialog):
    done = Signal(object)                # results, from the worker thread

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setWindowTitle(f"Before you leave (open piece: {ctl.eng.prefix})")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.result)
        row = QHBoxLayout()
        self.fix = QPushButton("Copy to the backup")
        self.fix.setObjectName("primary")
        self.fix.clicked.connect(lambda: self.run(repair=True))
        self.again = QPushButton("Check again")
        self.again.clicked.connect(lambda: self.run())
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(self.fix)
        row.addStretch()
        row.addWidget(self.again)
        row.addWidget(close)
        lay.addLayout(row)
        self.done.connect(self._show)
        self.run()

    def run(self, repair=False):
        """Comparing every file takes a moment, so it is done off the screen's thread."""
        self.fix.setEnabled(False)
        self.again.setEnabled(False)
        self.result.setText("Checking every file\u2026")
        ctl, prefix = self.ctl, self.ctl.eng.prefix
        base, backup = ctl.cfg["base_dir"], ctl.cfg.get("backup_dir")
        pages = dict(ctl.pages)
        red = [n for n, p in pages.items() if p["level"] == "problem"]
        amber = [n for n, p in pages.items() if p["level"] != "problem" and ctl.tile_level(p) == "check"]
        unread = [n for n in pages if not ctl.hub.get(prefix, n)]
        waiting = ctl.eng.busy() > 0

        def work():
            failed = 0
            try:
                if repair and backup:
                    failed = leaving_check.repair(leaving_check.not_backed_up(base, backup))
                out = leaving_check.check(base, backup, prefix, red, unread, pages, amber, waiting)
                if failed:
                    out.insert(0, ("problem", f"{failed} file(s) could not be copied."))
            except OSError as e:
                out = [("problem", f"The check could not be finished ({e}).")]
            try:
                self.done.emit(out)
            except RuntimeError:            # the window was closed meanwhile
                pass
        threading.Thread(target=work, daemon=True).start()

    def _show(self, results):
        self.results = results
        self.result.setText("".join(
            f"<p><b style='color:{theme.level_color(level)}'>{theme.LEVELS[level][2]}</b>&nbsp; {text}</p>"
            for level, text in results))
        self.again.setEnabled(True)
        self.fix.setEnabled(any("from the backup" in t or "from their backup" in t for _l, t in results))
