"""How the text is read: not at all, quickly, or also deeply. How far that has got is in the signs at the top right."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QWidget

from pageturner import deep_read
from pageturner.ui import theme
from pageturner.ui.widgets.action_bar import seg

DEEP = ("<b>Quick, then deep</b><br>The hard parts of each page (handwriting, form entries) are read again, slowly, in the background. "
        "It keeps the computer busy: choose Quick read if that is a nuisance. What it has found stays.")


class ReadingChoice(QWidget):
    get_deep = Signal()                      # it was chosen, but is not installed

    def __init__(self, ctl):
        super().__init__()
        self.ctl, self.installed = ctl, False
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        w, self.group, buttons = seg([
            ("", "Don't read", "off", "<b>Don't read the pages</b><br>There is nothing to search then, your words are not looked for, and PageTurner cannot tell you that "
             "writing is hard to read or that a photo holds two pages. The pages can be read later."),
            ("", "Quick read", "light", "<b>Read each page within seconds of it being saved</b><br>For searching and your word list. Good with print and typing."),
            ("", "Deep read", "deep", DEEP)])
        self.buttons = {level: b for b, level in buttons}
        off, col = self.buttons["off"], theme.level_color("maybe")               # yellow, so that it is not missed
        off.setStyleSheet(off.styleSheet() + f" QPushButton:checked {{ background: {col}; color: {theme.on('maybe')}; border-color: {col}; border-bottom-color: #8a7000; }}")
        row.addWidget(w)
        ctl.deep_queue.connect(lambda *_: self.refresh())       # e.g. paused from the signs at the top right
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
        level = self.ctl.text_level()
        self.buttons["light" if level == "deep" and not self.installed else level].setChecked(True)
