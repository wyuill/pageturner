"""Makes the pictures of the app guide (assets/guide/app-*.png) from the real window, with made-up documents. Run it again when a screen changes:
    python tools/draw_guide.py
Nothing of yours is used: settings and pages go to a temporary folder. The numbers match the lines of APP in pageturner/ui/guide.py."""
import atexit
import io
import math
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"], os.environ["QT_SCALE_FACTOR"] = "offscreen", "2"
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from PySide6.QtCore import QBuffer, QEvent, QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QPainter  # noqa: E402
from PySide6.QtWidgets import QAbstractButton, QApplication, QTabBar  # noqa: E402

from pageturner import settings  # noqa: E402

SIZE = (1240, 660)
OUT = ROOT / "assets" / "guide"
LETTERS = (
    ("12 March 1945", ("To: The Area Officer, Bari", "", "Captain Rowe arrived from Naples on 10 March", "and has taken over the stores at the harbour.",
                       "Sergeant Smith will bring the lists to Bari", "on 14 March. Please have the keys ready.", "", "J. Allen, Major")),
    ("15 March 1945", ("Stores at the harbour, Bari", "", "Blankets          240", "Lamps              36", "Typewriters         4", "",
                       "Counted by Sergeant Smith and", "Corporal Reed, 14 March 1945.")),
    ("2 April 1945", ("Report on the road to Taranto", "", "The bridge south of Bari is open again.", "Lorries of 13 Corps may use it by day.",
                      "Captain Rowe asks for two more drivers", "before 9 April.", "", "J. Allen, Major")),
    ("20 April 1945", ("Note for the file", "", "Mrs Smyth called about the house in Lecce.", "She has the letter of 2 April and will", "answer Major Allen from Naples.", "",
                       "Filed by Corporal Reed")),
    ("3 May 1945", ("Handing over the stores", "", "Everything left at the harbour was given to", "Captain Rowe on 1 May. Nothing is missing.", "",
                    "Sergeant Smith keeps the lists.", "", "J. Allen, Major")),          # this one is photographed with a side cut off
)


def photo(path, i, day, lines, aside=0):
    """A made-up typed page on dark paper, as the phone would see it."""
    def font(size, bold=False):
        return ImageFont.truetype("courbd.ttf" if bold else "cour.ttf", size)
    page = Image.new("RGB", (1500, 2000), (243, 238, 222))
    d = ImageDraw.Draw(page)
    d.text((950, 150), day, font=font(46, True), fill=(52, 50, 60))
    for k, line in enumerate(lines):
        d.text((130, 330 + k * 125), line, font=font(48, True), fill=(52, 50, 60))
    desk = Image.new("RGB", (2100, 2600), (52, 66, 80))
    turned = page.convert("RGBA").rotate((1.2, -0.8, 0.6, -1.4)[i % 4], expand=True, resample=Image.Resampling.BICUBIC)
    desk.paste(turned, ((2100 - turned.width) // 2 + aside, (2600 - turned.height) // 2), turned)
    desk.save(path, quality=92)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="pageturner_guide_"))
    atexit.register(shutil.rmtree, tmp, ignore_errors=True)
    settings.CFG_PATH, settings.SHARED_PATH = tmp / "config.json", tmp / "shared.json"
    from pageturner import engine
    from pageturner import ocr
    from pageturner import wordlist
    from pageturner.phone import FakePhone
    from pageturner.ui import theme
    from pageturner.ui.controller import Controller
    from pageturner.ui.main_window import MainWindow
    from pageturner.ui.settings_dialog import SettingsDialog
    from pageturner.ui.workspaces.home import HOME
    ocr.OcrService.start = engine.Engine.start = lambda _self: None           # nothing goes on by itself
    app = QApplication([])
    app.setStyle("Fusion")
    theme.load_fonts(app)
    theme.apply_palette(app)
    app.setStyleSheet(theme.QSS)
    photos = [tmp / f"IMG_{i}.jpg" for i in range(1, len(LETTERS) + 1)]
    for i, (p, (day, lines)) in enumerate(zip(photos, LETTERS)):
        photo(p, i, day, lines, 420 if i == len(LETTERS) - 1 else 0)
    cfg = dict(settings.DEFAULTS, base_dir=str(tmp / "Pages"), deep_read=False, find_names=False, auto_ocr=False, live_ocr=False)
    ctl = Controller(cfg, FakePhone(cfg, photos), demo=True)
    tell = ctl.eng.info
    ctl.eng.info = lambda text, *a, **k: tell(text.replace(str(tmp), "C:"), *a, **k)       # not the name of whoever runs this, in a picture everyone gets
    ctl.text_level = lambda: "light"                                                       # as it usually is
    win = MainWindow(ctl)
    win.resize(*SIZE)
    win.show()

    def settle(times=12):
        for _ in range(times):
            app.processEvents()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)       # as happens by itself while the app runs
            time.sleep(0.04)

    def named(root, words):
        """The button in view with these words, on it or as its name."""
        return next(b for b in root.findChildren(QAbstractButton) if b.isVisible() and (b.text().strip() == words or b.accessibleName().startswith(words)))

    def save(name, root, marks, area=None):
        """A picture of root (or of the part of it that is given) with numbers at (widget or rectangle, where)."""
        settle()
        pm = root.grab()
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(app.font())
        f.setPointSizeF(11)
        f.setBold(True)
        p.setFont(f)
        for k, (w, where) in enumerate(marks, 1):
            r = w if isinstance(w, QRect) else QRect(w.mapTo(root, QPoint(0, 0)), w.size())
            at = {"left": QPoint(r.left() - 15, r.center().y()), "top": QPoint(r.right() - 12, r.top() - 6), "in": QPoint(r.left() + 20, r.top() + 20),
                  "below": QPoint(r.left() + 20, r.top() + 64),                       # the page number is above it
                  "end": QPoint(r.right() - 70, r.center().y())}[where]                # beside the words, not on them
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(at, 15, 15)
            p.setBrush(QColor("#d4351c"))
            p.drawEllipse(at, 12.5, 12.5)
            p.setPen(QColor("#ffffff"))
            p.drawText(QRect(at.x() - 14, at.y() - 14, 28, 27), Qt.AlignmentFlag.AlignCenter, str(k))
        p.end()
        if area:
            r = pm.devicePixelRatio()
            pm = pm.copy(QRect(int(area.x() * r), int(area.y() * r), int(area.width() * r), int(area.height() * r)))
        buf = QBuffer()
        buf.open(QBuffer.OpenModeFlag.ReadWrite)
        pm.toImage().save(buf, "PNG")
        im = Image.open(io.BytesIO(bytes(buf.data()))).convert("RGB")
        im.quantize(160, dither=Image.Dither.NONE).save(OUT / name, optimize=True)
        print(name, im.size, (OUT / name).stat().st_size // 1024, "KB")

    ctl.hub.terms = [wordlist.word_term(w) for w in ("Smith", "Rowe", "Corps")]
    ctl.set_book("ABC 12/345")
    ctl.eng.phone_ok = ctl.eng.camera_ok = True

    def camera(i):
        """The phone's picture, with the page's outline."""

        im = Image.open(photos[i]).resize((840, 1040))
        a = math.radians((-1.2, 0.8, -0.6, 1.4)[i])
        quad = [[420 + .4 * (x * math.cos(a) - y * math.sin(a)), 520 + .4 * (x * math.sin(a) + y * math.cos(a))]
                for x, y in ((-750, -1000), (750, -1000), (750, 1000), (-750, 1000))]
        ctl.ev.put({"type": "live", "img": np.array(im), "quad": quad, "cut": [], "covered": False, "confident": True})
        ctl.ev.put({"type": "phone", "connected": True, "camera": True})
        ctl.ev.put({"type": "dev_stats", "stats": (84, 28.0, 57)})
        ctl._pump()
    home = win.workspaces[HOME]
    home._looked([{"prefix": ctl.eng.prefix, "pages": 5, "thumb": None}])      # as it is once there are some
    win.show_home()
    home.look = lambda: None
    home._pages = lambda _p: 5
    home._carry_on_words()
    settle()
    home._looked([{"prefix": ctl.eng.prefix, "pages": 5, "thumb": None}])
    save("app-0-home.png", win, [(home.photos, "top"), (home.check, "top"), (home.search, "top"), (home.carry_on, "top"), (home.add, "left")])
    win.show_workspace(0)
    camera(0)
    ctl._emit_step(force=True)
    settle()
    win.book.setEditText("ABC 12/345")
    cap, rev, ana = (win.workspace(n) for n in ("Capture", "Review", "Analysis"))
    bar = cap.actions
    save("app-1-start.png", win, [(win.book, "end"), (cap.of_camera.auto, "top"), (named(bar, "1 page"), "top"), (cap.of_camera.primary, "top")])

    prefix, run = ctl.eng.prefix, ocr._load_rapid()
    folder = Path(cfg["base_dir"]) / prefix
    folder.mkdir(parents=True, exist_ok=True)
    for n, p in enumerate(photos, 1):
        ctl.eng.process(prefix, n, str(p), phone_name=p.name)
        ctl._pump()
        file = folder / f"{prefix}_{n:04d}.jpg"
        ctl.hub.add(prefix, n, file, ocr.run_ocr(file, run, {"max_side": 1800}))
        ctl._on_match({"prefix": prefix, "n": n, "fresh": False})
    ctl.eng.counter = len(photos) + 1
    ctl.select(len(photos))
    camera(3)
    ctl._emit_step(force=True)
    save("app-2-follow.png", win, [(win.banner.text, "end"), (cap.page.view, "in"), (cap.of_camera.primary, "top"), (cap.strip, "in"), (cap.chips["problem"], "left")])

    win.show_workspace(1)
    ctl.select(1)
    ctl.count_elsewhere()
    for _ in range(100):                             # the row with the totals of all pieces
        ctl._pump()
        settle(2)
        if ctl.counted_elsewhere:
            break
    save("app-3-review.png", win, [(rev.prev, "left"), (rev.page.view, "below"), (named(rev.page, "Crop"), "top"), (named(rev.page, "Read area"), "top"),
                                     (rev.show_box, "top"), (rev.all_more, "top"), (rev.totals.bar, "top")])
    rev.find.focus()
    rev.find.q.setText("Smith")
    settle(20)
    at = rev.tabs.mapTo(win, QPoint(0, 0))
    left = at.x() - 24
    notes = next(QRect(b.mapTo(win, b.tabRect(i).topLeft()), b.tabRect(i).size()) for b in rev.findChildren(QTabBar) if b.isVisible()
                 for i in range(b.count()) if b.tabText(i).strip().startswith("Notes"))
    save("app-4-text.png", win, [(rev.find.q, "end"), (named(rev, "Correct the text"), "top"), (notes, "top"), (named(rev, "Copy a citation"), "top"), (named(rev, "Add to findings"), "top")],
         QRect(left, at.y() - 20, SIZE[0] - left, SIZE[1] - at.y() + 20))

    win.show_workspace(2)
    ana.search.q.setText("Smith")
    save("app-5-search.png", win, [(ana.search.q, "end"), (ana.search.fuzzy, "top"), (ana.search.all, "top"), (ana.search.how, "top"),
                                     (ana.search.more, "top")])
    ana.tabs.setCurrentWidget(ana.matches)
    tabs = ana.tabs.tabBar()
    marks = [(QRect(tabs.mapTo(win, tabs.tabRect(i).topLeft()), tabs.tabRect(i).size()), "top") for i in (1, 3, 4, 5)]
    save("app-6-lists.png", win, marks)

    from types import SimpleNamespace
    prefix = ctl.eng.prefix
    ctl.names.names = [n for n in (SimpleNamespace(kind="person", label="Captain Rowe", id="rowe", forms={"Rowe": 1}, place=None, date=None,
                                                   mentions=[(prefix, k, "ocr", 0, 0, 1, "") for k in (1, 3, 5)]),)]
    ctl.names.ready = True
    sid = ctl.new_subject("Captain Rowe", "person", {"kind": "person", "label": "Captain Rowe", "keys": []})
    ctl.new_subject("The harbour at Bari", "place")
    ctl.new_subject("Spring 1945", "period")
    ctl.save_finding(sid, {"date": "10 March 1945", "text": "Arrived in Bari from Naples and took over the **stores at the harbour**.", "source": ctl.as_source(prefix, 1),
                           "place": "Bari", "tags": ["Bari"]})
    ctl.save_finding(sid, {"date": "about 1911", "text": "Born in Hull, *according to his niece*.", "place": "Hull", "source": {"cite": "Letter from the family, 2024"}})
    ctl.save_finding(sid, {"date": "2 April 1945", "text": "Asks for two more drivers.", "source": ctl.as_source(prefix, 3), "place": "near Taranto",
                           "tags": ["transport"]})
    win.show_subject(sid)
    settle()
    fin = ana.findings
    inner = fin.views.tabBar()

    def tab_at(bar, i):
        return QRect(bar.mapTo(win, bar.tabRect(i).topLeft()), bar.tabRect(i).size())
    save("app-7-findings.png", win, [(tab_at(tabs, ana.tabs.indexOf(fin)), "top"), *[(tab_at(inner, i).translated(8, 14), "top") for i in range(3)]])

    # more places and dates for the map and timeline, in southern Italy
    harbour = next(i for i, d in ctl.subjects() if d["name"] == "The harbour at Bari")
    for day, what, place, n, tag in (("14 March 1945", "Lists of the stores brought to the harbour.", "Bari", 2, "stores"),
                                     ("20 April 1945", "Mrs Smyth calls about a house.", "Lecce", 4, "Lecce"),
                                     ("1 May 1945", "Stores handed over to Captain Rowe.", "Bari", 5, "stores")):
        ctl.save_finding(harbour, {"date": day, "text": what, "place": place, "source": ctl.as_source(prefix, n), "tags": [tag]})
    time_tab = ana.timeline
    ana.tabs.setCurrentWidget(time_tab)
    settle()
    time_tab.subject.setCurrentIndex(0)
    time_tab.subject.activated.emit(0)
    # Hull would shrink southern Italy to a dot: look at 1945 only
    time_tab.q.setText("1945")
    time_tab.split.setSizes([270, 180])                      # most of the room for the map
    settle()
    time_tab.refresh(fit=True)
    settle(20)
    save("app-9-timeline.png", win, [(time_tab.subject, "end"), (time_tab.moment, "end"), (time_tab.map, "in"), (time_tab.time, "in")])

    s = SettingsDialog(ctl, win)
    s.base.setText("C:/Pages")
    s.resize(940, 520)
    s.show()
    settle()
    nav = [QRect(s.nav.viewport().mapTo(s, s.nav.visualItemRect(s.nav.item(i)).topLeft()), s.nav.visualItemRect(s.nav.item(i)).size())
           for i in range(s.nav.count())]
    words = [s.nav.item(i).text() for i in range(s.nav.count())]
    save("app-8-settings.png", s, [(s.q, "end"), (s.backup, "left"), (nav[words.index("Reading the text")], "end"),
                                   (nav[words.index("Word list and file list")].translated(50, 0), "end")])
    shutil.rmtree(tmp, ignore_errors=True)                                 # what atexit has is not done after this
    os._exit(0)


if __name__ == "__main__":
    main()
