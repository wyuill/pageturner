"""Sliders for how near two places, or two dates, must be to count as the same."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget

import dates
import places
from ui import theme

DATE_NAMES = {"day": "Day", "week": "Week", "month": "Month", "quarter": "Quarter", "year": "Year"}
DATE_TIP = ("How near two dates must be to count as the same.<br>At <b>Month</b>, 3 June and 20 June 1944 are both June 1944.<br>"
            "A date without a day stays a month at Day and Week.")
PLACE_TIP = ("How near two places must be to count as the same.<br>At <b>Region</b>, Bari and Molfetta are both Apulia; at <b>Country</b>, "
             "both are Italy.<br><b>As written</b> also has streets and buildings.<br>Today's borders are used, so Split is in Croatia; it meets "
             "Yugoslavia at <b>Wider region</b>.")


class Granularity(QWidget):
    """"Places: Region" and a slider with a stop for each size, finest on the left."""
    changed = Signal(str)

    def __init__(self, what, value, parent=None):
        """what: "place" or "date"."""
        super().__init__(parent)
        self.keys, self.names = ((places.LEVELS, places.LEVEL_NAMES) if what == "place" else (dates.PERIODS, DATE_NAMES))
        self.what = "Places" if what == "place" else "Dates"
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.label = QLabel()
        self.label.setMinimumWidth(self.fontMetrics().horizontalAdvance(f"{self.what}: County or province") + 24 if what == "place"
                                   else self.fontMetrics().horizontalAdvance("Dates: Quarter") + 24)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, len(self.keys) - 1)
        self.slider.setPageStep(1)
        self.slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.slider.setTickInterval(1)
        self.slider.setFixedWidth(22 * len(self.keys))
        self.slider.setAccessibleName(f"{self.what}: how near counts as the same")
        self.setToolTip(PLACE_TIP if what == "place" else DATE_TIP)
        self.slider.setValue(self.keys.index(value) if value in self.keys else 0)
        lay.addWidget(self.label)
        lay.addWidget(self.slider)
        self._show()
        self.slider.valueChanged.connect(self._moved)

    def value(self):
        return self.keys[self.slider.value()]

    def _show(self):
        self.label.setText(f"{self.what}: <b style='color:{theme.TEXT}'>{self.names[self.value()]}</b>")

    def _moved(self, _i):
        self._show()
        self.changed.emit(self.value())
