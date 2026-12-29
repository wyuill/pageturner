"""Analysis > Timeline and map: the findings on a map and on a timeline. A finding with a place and a date is on both; one
without a place only on the timeline, in rows at the bottom; one without a date only on the map."""
import html
from bisect import bisect_left, bisect_right

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSplitter, QVBoxLayout, QWidget

from pageturner import findings
from pageturner import when
from pageturner.ui import icons, theme
from pageturner.ui.widgets.map_view import MapView
from pageturner.ui.widgets.range_slider import RangeSlider
from pageturner.ui.widgets.time_view import TimeView

COLOURS = ("#1d70b8", "#d4351c", "#00703c", "#7b2d8b", "#e8590c", "#007e8c", "#a0522d", "#c2185b", "#5f6b00", "#383f43")
GROUPS = (("tag", "Rows: tags"), ("subject", "Rows: subjects"), ("place", "Rows: places"))
NO_TAG = "No tag"


class TimelineTab(QWidget):
    def __init__(self, ctl, main):
        super().__init__()
        self.ctl, self.main = ctl, main
        self.items, self.picked_keys, self.dirty, self.shown = {}, [], True, None
        self.dates, self.spots = [], []          # the days something starts on, which the time slider steps through; all marks
        self.player = QTimer(self, interval=900, timeout=self._tick)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        top = QHBoxLayout()
        self.subject = QComboBox()
        self.subject.setAccessibleName("Whose findings")
        self.subject.setMinimumWidth(220)
        self.group = QComboBox()
        self.group.setAccessibleName("What the rows of the timeline are")
        for key, words in GROUPS:
            self.group.addItem(words, key)
        self.q = QLineEdit()
        self.q.setPlaceholderText("Only findings with these words, tags or places\u2026")
        self.q.setClearButtonEnabled(True)
        fit = QPushButton("Show all")
        fit.setToolTip("Move and zoom the map and the timeline so that everything is in them")
        top.addWidget(self.subject)
        top.addWidget(self.group)
        top.addWidget(self.q, 1)
        top.addWidget(fit)
        lay.addLayout(top)
        self.info = QLabel()
        self.info.setObjectName("muted")
        self.info.setWordWrap(True)
        self.info.linkActivated.connect(lambda _l: self.ctl.install_models(["places"]))
        lay.addWidget(self.info)
        when_row = QHBoxLayout()
        self.play = QPushButton("Play")
        self.play.setIcon(icons.icon("play"))
        self.play.setMinimumWidth(110)
        self.play.setToolTip("Show the findings appearing in order of date")
        self.slider = RangeSlider()
        self.moment = QLabel()
        self.moment.setMinimumWidth(self.fontMetrics().horizontalAdvance("30 September 1944 \u2013 30 September 1945") + 20)
        self.alone = QCheckBox("One date at a time")
        self.alone.setToolTip("Show only what was so on the date reached, not everything up to it")
        when_row.addWidget(self.play)
        when_row.addWidget(self.slider, 1)
        when_row.addWidget(self.moment)
        when_row.addWidget(self.alone)
        lay.addLayout(when_row)
        split = self.split = QSplitter(Qt.Orientation.Vertical)
        self.map, self.time = MapView(), TimeView()
        split.addWidget(self.map)
        split.addWidget(self.time)
        split.setHandleWidth(16)
        split.setStyleSheet(f"QSplitter::handle:vertical {{ background: {theme.BTN_HI}; margin: 4px 40%; border-radius: 4px; }}"
                            f"QSplitter::handle:vertical:hover {{ background: {theme.GOLD_DK}; }}")          # seen, and wide enough for a finger
        split.handle(1).setToolTip("Drag to give the map or the timeline more room")
        sizes = ctl.cfg.get("timeline_split")
        split.setSizes(sizes if isinstance(sizes, list) and len(sizes) == 2 else [360, 640])     # the timeline needs a row for each tag, and more below
        split.splitterMoved.connect(lambda *_: ctl.cfg.__setitem__("timeline_split", split.sizes()))      # saved with the other settings
        split.setChildrenCollapsible(False)
        lay.addWidget(split, 1)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.RichText)
        self.detail.linkActivated.connect(self._link)
        lay.addWidget(self.detail)
        self.subject.activated.connect(lambda _i: self.refresh(fit=True))
        self.group.activated.connect(lambda _i: self.refresh(fit=True))
        self.q.textChanged.connect(lambda _t: self.refresh())
        fit.clicked.connect(self.show_all)
        self.play.clicked.connect(lambda: self.pause() if self.player.isActive() else self.start_playing())
        self.slider.changed.connect(self._slid)
        self.alone.toggled.connect(self._alone)
        self.map.picked.connect(self.pick)
        self.time.picked.connect(self.pick)
        ctl.findings_changed.connect(lambda _sid: self.mark_dirty())
        ctl.models_changed.connect(lambda _e: self.mark_dirty())
        ctl.pages_reset.connect(self.mark_dirty)

    # ------------------------------------------------------------ time
    def show_all(self):
        self.pause()
        self.slider.set_range(len(self.dates))
        self._apply_time()
        self.map.fit(), self.time.fit()
        self.map.update(), self.time.update()

    def start_playing(self):
        if len(self.dates) < 2:
            return
        if self.slider.hi >= len(self.dates) - 1:                # from the beginning (of the stretch chosen, if one is)
            start = 0 if self.alone.isChecked() else self.slider.lo
            self.slider.set_range(len(self.dates), start, start)
        self.play.setText("Pause")
        self.play.setIcon(icons.icon("pause"))
        self.player.start()
        self._apply_time()

    def pause(self):
        self.player.stop()
        self.play.setText("Play")
        self.play.setIcon(icons.icon("play"))
        self.map.choose(self.picked_keys), self.time.choose(self.picked_keys)

    def _tick(self):
        at = self.slider.hi + 1
        if at >= len(self.dates) or not self.isVisible():
            self.pause()
            return
        self.slider.set_range(len(self.dates), at if self.alone.isChecked() else self.slider.lo, at)
        self._apply_time()

    def _slid(self):
        self.pause()
        if self.alone.isChecked() and self.slider.lo != self.slider.hi:
            self.alone.blockSignals(True)
            self.alone.setChecked(False)                          # you chose a stretch of your own
            self.alone.blockSignals(False)
        self._apply_time()

    def _alone(self, on):
        if on:
            at = 0 if self.slider.full() else self.slider.hi
            self.slider.set_range(len(self.dates), at, at)
        else:
            self.slider.set_range(len(self.dates), 0, self.slider.hi)
        self._apply_time()

    def window_days(self):
        """(first, last) day looked at, or None for all of it, those without a date too."""
        if not self.dates or self.slider.full() and not self.player.isActive():
            return None
        return self.dates[self.slider.lo], self.dates[self.slider.hi]

    def _apply_time(self):
        days = self.window_days()

        def inside(key):
            d = self.items[key][4]
            return not days or d is not None and d.first <= days[1] and d.last >= days[0]
        self.map.set_spots([s for s in self.spots if inside(s[1])])
        self.time.set_window(days)
        if self.player.isActive():                               # what has just appeared stands out
            new = [k for k, i in self.items.items() if i[4] and i[4].first == days[1]]
            self.map.choose(new), self.time.choose(new)
        if not self.dates:
            self.moment.setText("")
            return
        first, last = (when.date.fromordinal(d) for d in (days or (self.dates[0], self.dates[-1])))
        said = [f"{d.day} {when.dates.NAMES[d.month - 1]} {d.year}" for d in (first, last)]
        self.moment.setText("All dates" if not days else said[0] if first == last else " \u2013 ".join(said))

    def mark_dirty(self):
        self.dirty = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        if self.dirty:
            self.refresh()

    def _collect(self):
        """[(key, subject id, subject's name, row, When or None, Where or None)] of the findings wanted."""
        subjects = self.ctl.subjects()
        was = self.subject.currentData()
        self.subject.clear()
        self.subject.addItem("All subjects", None)
        for sid, d in subjects:
            self.subject.addItem(d["name"], sid)
        self.subject.setCurrentIndex(max(0, self.subject.findData(was)))
        only, words = self.subject.currentData(), self.q.text().casefold().split()
        finder, out = self.ctl.place_finder(), []
        for sid, d in subjects:
            if only and sid != only:
                continue
            for row in d["findings"]:
                text = " ".join((d["name"], row["date"], when.shown(row["date"]), row["text"], row.get("place", ""),
                                 row["source"].get("cite", ""), *row["tags"])).casefold()
                if all(w in text for w in words):
                    found = finder.read(row["place"]) if finder and row.get("place") else None
                    out.append((f"{sid}/{row['id']}", sid, d["name"], row, when.read(row["date"]), found))
        return out

    def _groups(self, how, item):
        """The rows of the timeline a finding is in."""
        _key, _sid, name, row, _when, found = item
        if how == "tag":
            return list(dict.fromkeys(row["tags"])) or [NO_TAG]
        if how == "subject":
            return [name]
        return [found.label.split(",")[0] if found else row["place"]] if row.get("place") else ["No place"]

    def refresh(self, fit=False):
        self.dirty = False
        every = self._collect()
        self.items = {i[0]: i for i in every}
        how = self.group.currentData()
        names = sorted({g for i in every for g in self._groups(how, i)}, key=lambda n: (n in (NO_TAG, "No place"), n.casefold()))
        colour = {n: theme.MUTED if n in (NO_TAG, "No place") else COLOURS[k % len(COLOURS)] for k, n in enumerate(names)}
        spots, lanes, undated = [], {}, 0
        for item in every:
            key, _sid, subject, row, date_, found = item
            groups = self._groups(how, item)
            text = findings.one_line(row["text"])
            said = "  \u00b7  ".join(x for x in (date_.label if date_ else row["date"], row.get("place", "")) if x)
            words = "\n".join(x for x in (subject, said, text[:160] + ("\u2026" if len(text) > 160 else ""), ", ".join(row["tags"])) if x)
            if found:
                spots.append((found, key, f"{date_.label if date_ else 'no date'}: {text[:60]}", colour[groups[0]]))
            if not date_:
                undated += 1
                continue
            below = not row.get("place")
            for g in groups:
                others = [colour[o] for o in groups if o != g]
                lanes.setdefault((below, names.index(g)), []).append((date_.first, date_.last, date_.rough, key, words, [colour[g], *others]))
        rows = [(names[k], colour[names[k]], below, items) for (below, k), items in sorted(lanes.items())]
        now = (self.subject.currentData(), how)
        fit, self.shown = fit or now != self.shown, now
        was = None if self.slider.full() else (self.dates[self.slider.lo], self.dates[self.slider.hi])
        self.dates, self.spots = sorted({i[4].first for i in every if i[4]}), spots
        if was and not fit and self.dates:                        # keep the stretch you chose, as near as the dates now allow
            self.slider.set_range(len(self.dates), bisect_left(self.dates, was[0]), bisect_right(self.dates, was[1]) - 1)
        else:
            self.pause()
            self.slider.set_range(len(self.dates))
        self.map.set_spots(spots, fit)                            # moved to take in all of them, also those not shown just now
        self.time.set_lanes(rows, fit)
        self._apply_time()
        for w in (self.play, self.slider, self.alone):
            w.setEnabled(len(self.dates) > 1)
        self._say(every, spots, undated)
        self.pick([k for k in self.picked_keys if k in self.items])

    def _say(self, every, spots, undated):
        style = f"style='color:{theme.GOLD}'"
        if not every:
            self.info.setText("No findings to show. Add some with <b>Add to findings</b> on any page, with a date and a place."
                              if not self.q.text() else "No finding has these words.")
            return
        said = [f"{len(every)} finding{'s' if len(every) != 1 else ''}: {len(spots)} on the map, {len(every) - undated} on the timeline."]
        placed = [i for i in every if i[3].get("place")]
        if placed and self.ctl.place_finder() is None:
            said.append("Downloading the list of places\u2026" if self.ctl.installing else
                        f"The map needs the list of places to know where they are: <a href='get' {style}>download it (17 MB)</a>.")
        else:
            lost = sorted({i[3]["place"] for i in placed if i[5] is None})
            if lost:
                said.append("Not found, so not on the map: " + html.escape("; ".join(lost[:5])) + ("\u2026" if len(lost) > 5 else "") + ".")
        neither = sum(1 for i in every if i[4] is None and i[5] is None)
        if neither:
            said.append(f"{neither} with neither a date nor a place on the map {'is' if neither == 1 else 'are'} only in the Findings tab.")
        said.append("Hollow marks and dashed bars are not certain.")
        self.info.setText(" ".join(said))

    def pick(self, keys):
        """Mark these findings on both, and say what they are."""
        self.picked_keys = keys
        self.map.choose(keys)
        self.time.choose(keys)
        style = f"style='color:{theme.GOLD}; text-decoration:none'"
        lines = []
        for k in keys[:4]:
            _key, sid, subject, row, date_, found = self.items[k]
            source = row["source"]
            page = self.ctl.page_of(source)
            said = " \u00b7 ".join(x for x in (date_.label if date_ else row["date"] or "no date", found.label if found else row.get("place", ""),
                                               subject, ", ".join(row["tags"])) if x)
            links = f"<a href='change:{k}' {style}>Change</a> &nbsp; <a href='subject:{k}' {style}>Show in findings</a>" + (
                f" &nbsp; <a href='page:{k}' {style}>Page {page} of {html.escape(source['prefix'])}</a>" if page is not None else "")
            text = findings.one_line(row["text"])
            lines.append(f"<b>{html.escape(said)}</b><br>{html.escape(text[:300])}{'&hellip;' if len(text) > 300 else ''}<br>{links}")
        if len(keys) > 4:
            lines.append(f"and {len(keys) - 4} more here")
        self.detail.setText("<br><br>".join(lines))
        self.detail.setVisible(bool(lines))

    def _link(self, link):
        what, _, key = link.partition(":")
        if key not in self.items:
            return
        _key, sid, _subject, row, _when, _found = self.items[key]
        if what == "change":
            self.main.findings_dialog().change(sid, row)
        elif what == "subject":
            self.main.show_subject(sid)
        else:
            page = self.ctl.page_of(row["source"])
            if page is not None:
                self.main.open_page([(row["source"]["prefix"], page)], 0)
