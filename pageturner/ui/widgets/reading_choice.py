"""How the text is read: one choice (off, quick, deep), and beside it how far that has got in the open piece."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from pageturner import deep_read
from pageturner.ui.widgets.action_bar import seg
from pageturner.ui.widgets.common import QueueBar, eta_short

DEEP = ("<b>Quick, then deep</b><br>The hard parts of each page (handwriting, form entries) are read again, slowly, in the background. "
        "It keeps the computer busy: choose Quick if that is a nuisance. What it has found stays.")


class ReadingChoice(QWidget):
    get_deep = Signal()                      # it was chosen, but is not installed

    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.installed = ctl, False
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        w, self.group, buttons = seg([
            ("", "Off", "off", "<b>Don't read the pages</b><br>There is nothing to search then, and PageTurner cannot tell you that writing is hard to read "
             "or that a photo holds two pages. The pages can be read later."),
            ("", "Quick", "light", "<b>Read each page within seconds of it being saved</b><br>For searching and your word list. Good with print and typing."),
            ("", "Deep", "deep", DEEP)], height=16)
        self.buttons = {level: b for b, level in buttons}
        row.addWidget(w)
        self.bar = QueueBar()
        row.addWidget(self.bar, 1)
        self.group.idClicked.connect(lambda i: self._chosen(buttons[i][1]))
        self.look()

    def look(self):
        """Whether the deep reader is installed: it can be downloaded while PageTurner is running."""
        self.installed = deep_read.engine_paths(self.ctl.cfg) is not None
        self.buttons["deep"].setToolTip(DEEP + ("" if self.installed else "<br><br><b>Not installed yet.</b> Press it to download it "
                                                f"({deep_read.MODELS[deep_read.chosen_model(self.ctl.cfg)]['mb'] / 1000:.1f} GB)."))
        self.refresh()

    def _chosen(self, level):
        if level == "deep" and not self.installed:
            self.refresh()                   # it stays as it was until it is there
            self.get_deep.emit()
            return
        self.ctl.set_text_level(level)
        self.refresh()

    def refresh(self):
        ctl, level = self.ctl, self.ctl.text_level()
        if level == "deep" and not self.installed:
            level = "light"
        self.buttons[level].setChecked(True)
        b = ctl.backlog()
        n, read, done = b["pages"], b["read"], b["deep_done"]
        tip, args = "The time left is a rough estimate.", None
        if n and not ctl.hub.is_loaded(ctl.eng.prefix):
            args = 0, 0, "Loading\u2026", "off"
        elif level == "off":                 # yellow, so it is not missed
            args = 0, 0, "Reading is off: fewer checks", "disabled"
        elif not n:
            args = 0, 0, "No pages yet", "off"
        elif b["fast_wait"] or read < n:
            args = read, n, f"Read {read} of {n}" + (f", {eta_short(b['fast_eta'])}" if b["fast_wait"] else ""), "idle"
        elif level == "light":
            args = n, n, f"All {n} read \u2713" if n > 1 else "Read \u2713", "ok"
        elif b["deep_state"]:
            args = n, n, f"Read. Deep read: {b['deep_state']}", "off"
        elif b["deep_areas"] or done < n:
            args = done, n, f"Read. Deep read {done} of {n}" + (f", {eta_short(b['deep_eta'])}" if b["deep_areas"] else ""), "idle"
            tip += f"\n{b['deep_areas']} hard part{'s' if b['deep_areas'] != 1 else ''} still to read."
        else:
            args = n, n, f"All {n} deep read \u2713" if n > 1 else "Deep read \u2713", "ok"
            now = ctl.deep.current
            if b["deep_other"] and now:      # done here, and carrying on elsewhere
                tip = f"This piece is done. Reading {now[0]} page {now[1]}."
        done, total, words, how = args
        if self.bar.fontMetrics().horizontalAdvance(words) > self.bar.width() - 6:           # the time left gives way
            tip = f"{words}\n{tip}"
            words = words.split(", ")[0].replace("Read. ", "")
        self.bar.show_progress(done, total, words, how)
        self.bar.setToolTip(tip)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.refresh()
