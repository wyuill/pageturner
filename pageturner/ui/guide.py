"""The two guides, a picture and a few lines for each step: how to take good photos, and how to use PageTurner.
The pictures are in assets/guide and also in GUIDE.md. Those of the app are made by tools/draw_guide.py."""
import re

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from pageturner.ui import theme

# (part, picture, heading, what to do): short, as it is read with a phone and a box of documents on the table
PHOTOS = (
    ("", "1-table.svg", "Put the phone on a stand, straight above the table",
     ("Ask the reading room staff what is allowed: stand, lamp, weights, loose sheets of paper.",
      "Point the camera straight down, and level. A tilted or hand-held phone gives slanting, blurry pages.",
      "Plug in the USB cable, unlock the phone and open its camera app. Use the ordinary 4:3 photo setting, without flash.")),
    ("", "2-paper-under.svg", "Slide plain paper between the page and the ones below",
     ("In a folder, put it <b>directly under the page you are photographing</b>. It hides the pages below, so that their writing isn't picked up, "
      "hides the folder and the table, and makes the edges of the page easy to find.",
      "Use a plain sheet that is <b>bigger than the page</b> and <b>another colour</b>: dark under white paper, light under brown or blue.",
      "After each photo, turn the page and slide the sheet under the next one. Never force a page that is bound or fastened.")),
    ("", "3-paper-beside.svg", "Cover the pages beside it",
     ("Lay another plain sheet over the facing page, or over the papers you have already turned. Otherwise their writing may be read too.",
      "If you want both pages, leave them open and choose 2 pages: one photo then gives two pages.",
      "Short of time? Do this and the sheet underneath for thin paper and loose sheets first. They need it most.")),
    ("", "4-whole-page.svg", "Get the whole page in view",
     ("Leave a finger's width of the plain paper showing on every side.",
      "In the Camera picture a green outline goes round the page. Red means part of it is cut off: follow the arrow.",
      "Place the page the right way up if you can. It is quicker, and safer than having it turned for you.")),
    ("", "5-light.svg", "Use even light",
     ("Light from both sides is best. Watch for your own shadow, and for a lamp that shines back from glossy paper.",
      "The line under the Camera picture says if it is too dark or if there is glare.")),
    ("", "6-hands.svg", "Turn the page, let go, hold still",
     ("In Auto, the photo is taken once the page is still. Keep your hands out of the picture until the banner turns green.",
      "If you would rather decide yourself, turn Auto off and press the space bar for each page.",
      "Take the first page, then look at it closely in Check photos before you go on: is it sharp right into the corners?")),
    ("", "7-colours.svg", "Put red pages right straight away",
     ("Green is fine. Amber is worth a look: press K to keep it. Red has to be taken again: press R.",
      "Do it while the page is still in front of you. Finding it again tomorrow takes far longer.")),
    ("", "8-before-you-go.svg", "Before you leave, check that everything is saved",
     ("Press I've finished on the Take photos screen. It looks for pages to take again, in every piece, and photos that are only on the phone.",
      "If the cable came loose, plug it in again: photos that were missed are copied by themselves.",
      "Delete photos from the phone only after that.")),
)

# The numbers are those on the picture, in the same order
APP = (
    ("Home", "app-0-home.png", "Choose what you would like to do",
     ("<b>Take photos</b>: type the reference of what you are photographing, or pick one you started before.",
      "<b>Check photos</b>: look through the pages, fix them and write notes.",
      "<b>Explore the text</b>: find names, places, dates and words, in one piece or in all of them.",
      "<b>Carry on</b> takes you back to where you were.",
      "Photos from another camera, or from before, can be added too.")),
    ("Take photos", "app-1-start.png", "Choose a piece, then start",
     ("<b>Piece</b>: type the reference, e.g. ABC 12/345, and press Enter, or pick it from your file list. Each piece has its own folder.",
      "With <b>Auto</b> on, a photo is taken when a new page is still. Turn it off to take each one yourself, with the space bar.",
      "How many pages each photo shows. With <b>2 pages</b> you also say how they lie, and each photo is split in two.",
      "<b>Start capturing</b>. This green button always shows the next thing to do.")),
    ("Take photos", "app-2-follow.png", "Follow the banner",
     ("The <b>banner</b> says what to do now. Green: turn the page. Red: something needs you.",
      "The <b>page just taken</b>, as it was saved. Look at it now and then. Under it you can take it again, or <b>Keep</b> it (K) if the warning doesn't matter.",
      "The green button is always what to do next. Here it takes the page again.",
      "<b>This piece so far</b>: all its pages. Click one to see it; amber and red ones have a warning.",
      "How many are still to retake and to check. Above that, how many have a word you are looking for (the star), or maybe have one (the question mark). Press one to go to the next such page.")),
    ("Check photos", "app-3-review.png", "Look at each page closely",
     ("Go from page to page with the arrows, or the arrow keys.",
      "Scroll to zoom in. The words you are looking for are marked. Double-click a spot to look closer.",
      "<b>Crop</b>: set the corners of the page yourself. The buttons after it take the page again, or keep it as it is. <b>\u00b7\u00b7\u00b7</b> after them can split it, read its text again or discard it.",
      "<b>Read area</b>: drag a box round writing that was missed, to have it read.",
      "Show only some pages, such as those to retake or to check. The green button beside it goes to the next one that needs a look.",
      "<b>\u00b7\u00b7\u00b7</b> has <b>Export PDF</b>, which makes one file of the piece.",
      "<b>Summary of all pieces</b> opens a table of what is still to do in every piece.")),
    ("Check photos", "app-4-text.png", "Find words, correct the text, add notes",
     ("<b>Find</b> a word in this piece with the magnifying glass in the corner of the text. The \u2026 button beside it chooses similar spellings or exact, and the piece or just this page.",
      "<b>Correct</b> the text where it was read wrongly. Search and lists then use your version.",
      "<b>Notes</b>: write about the page, and add tags to find it by.",
      "The quotation mark copies a reference to this page, ready to paste.",
      "<b>Add to findings</b>: write down what you found here about a person, a place or anything else.")),
    ("Explore the text", "app-5-search.png", "Search everything that has been read",
     ("Type a name, number or word. Click a result to open its page.",
      "Also find similar spellings, such as Smith and Smyth.",
      "Search every piece you have photographed, not just this one.",
      "Choose a year, or before, after and between two dates. Leave the word out to see every date, in order.",
      "<b>More</b>: search by meaning, so that <i>Apulia</i> also finds Bari, and <i>March 1945</i> also finds 12.3.45. It is on unless you turn it off.")),
    ("Explore the text", "app-6-lists.png", "See what is in the piece",
     ("<b>Matches</b>: every word you are looking for, in its sentence.",
      "<b>Entities</b>: the people, places and organisations named, however they are spelled.",
      "<b>Network</b>: which documents those names join, as a picture.",
      "<b>Translation</b>: French and German pages beside their English. It is in Check photos too.")),
    ("Explore the text", "app-7-findings.png", "Keep what you find out",
     ("<b>Findings</b> has a page for each person, place, period or anything else you are researching.",
      "Write up what you know, with headings, lists and <b>bold</b> if you like.",
      "Each finding has its date, place and source, in date order. Click a source to see the page. <b>Timeline and map</b>, the next tab, draws them.",
      "Link it to a name found on the pages, or a tag, to see which pages about it you have not used yet.")),
    ("Explore the text", "app-9-timeline.png", "See when and where",
     ("Show the findings of one subject, or of all of them.",
      "<b>Play</b> shows them appearing in order of date. Or drag the ends of the bar to look at one stretch of time.",
      "The <b>map</b> shows each finding that has a place. The first time, use the link above it to download the list of places.",
      "The <b>timeline</b> shows each finding that has a date. Click a mark on either to read it and open its page.")),
    ("Settings", "app-8-settings.png", "Settings worth knowing about",
     ("Not sure where a setting is? Type a word here.",
      "<b>Backup copy in</b>: a second copy of every page, for example on a USB stick.",
      "<b>Reading the text</b>: turn on the deep read, which is slower but better at handwriting.",
      "<b>Word list and file list</b>: type in the names and words to look for on every page. You can also choose a list of the pieces to pick from in the Piece box.")),
)
GUIDES = {"photos": ("How to take good photos", PHOTOS), "app": ("How to use PageTurner", APP)}


class Picture(QWidget):
    """A picture that keeps its shape."""

    def __init__(self):
        super().__init__()
        self.svg, self.pixmap = QSvgRenderer(self), QPixmap()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self):
        return QSize(760, 285)

    def show_step(self, name, says):
        path = theme.ASSETS / "guide" / name
        drawn = path.suffix == ".svg"
        self.svg.load(QByteArray(path.read_bytes()) if drawn and path.exists() else QByteArray())
        self.pixmap = QPixmap() if drawn else QPixmap(str(path))
        self.setAccessibleName(says)
        self.update()

    def there(self):
        return self.svg.isValid() or not self.pixmap.isNull()

    def paintEvent(self, _e):
        if not self.there():
            return
        size = (self.svg.defaultSize() if self.svg.isValid() else self.pixmap.size()).scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        x, y = (self.width() - size.width()) // 2, (self.height() - size.height()) // 2
        if self.svg.isValid():
            self.svg.render(p, QRectF(x, y, size.width(), size.height()))
            return
        r = self.devicePixelRatioF()                     # made smaller first: drawn straight from the big picture, the letters are ragged
        pm = self.pixmap.scaled(size * r, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(r)
        p.drawPixmap(x, y, pm)


class Guide(QDialog):
    def __init__(self, which="photos", parent=None, at=""):
        """at: the picture of the step to begin with."""
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 14, 24, 16)
        lay.setSpacing(8)
        self.parts_row = QWidget()                       # Capture, Review, ...: go straight to one of them
        self.parts = QHBoxLayout(self.parts_row)
        self.parts.setContentsMargins(0, 0, 0, 0)
        self.group = QButtonGroup(self)
        lay.addWidget(self.parts_row)
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setStyleSheet("font-size: 19.5pt; font-weight: 700;")
        lay.addWidget(self.title)
        self.picture = Picture()
        lay.addWidget(self.picture, 1)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.text.setStyleSheet("font-size: 13pt;")
        lay.addWidget(self.text)
        row = QHBoxLayout()
        self.back = QPushButton("Back")
        self.back.clicked.connect(lambda: self.go(-1))
        self.where = QLabel()
        self.where.setObjectName("muted")
        self.where.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.other = QPushButton()                       # at the end: on to the other guide
        self.other.clicked.connect(lambda: self.open_guide("app" if self.which == "photos" else "photos"))
        self.next = QPushButton()
        self.next.setObjectName("primary")
        self.next.setDefault(True)
        self.next.clicked.connect(lambda: self.go(1))
        row.addWidget(self.back)
        row.addWidget(self.where, 1)
        row.addWidget(self.other)
        row.addWidget(self.next)
        lay.addLayout(row)
        self.open_guide(which)
        self.go(next((i for i, s in enumerate(self.steps) if s[1] == at), 0))

    def open_guide(self, which):
        self.which, self.i = which, 0
        name, self.steps = GUIDES[which]
        self.setWindowTitle(name)
        self.other.setText(GUIDES["app" if which == "photos" else "photos"][0])
        room = self.screen().availableGeometry()
        w, h, text = (820, 610, 165) if which == "photos" else (1000, 800, 150)
        self.text.setMinimumHeight(text)                 # the buttons stay where they are from step to step
        self.resize(min(w, room.width() - 40), min(h, room.height() - 60))
        for b in self.group.buttons():
            self.group.removeButton(b)
            b.hide()
            b.deleteLater()
        for part in dict.fromkeys(s[0] for s in self.steps):
            if part:
                b = QPushButton(part)
                b.setCheckable(True)
                b.setAutoDefault(False)
                b.clicked.connect(lambda _c=False, part=part: self.go(next(i for i, s in enumerate(self.steps) if s[0] == part) - self.i))
                self.group.addButton(b)
                self.parts.addWidget(b)
        self.parts_row.setVisible(bool(self.group.buttons()))
        self.show_step()

    def show_step(self):
        part, name, title, lines = self.steps[self.i]
        self.title.setText(title)
        self.picture.show_step(name, title)
        kind = "ul" if self.which == "photos" else "ol"
        self.text.setText(f"<{kind} style='margin-left:-14px'>" + "".join(f"<li style='margin-bottom:4px'>{l}</li>" for l in lines) + f"</{kind}>")
        self.where.setText(f"Step {self.i + 1} of {len(self.steps)}")
        self.back.setEnabled(self.i > 0)
        last = self.i + 1 == len(self.steps)
        self.next.setText("Done" if last else "Next")
        self.other.setVisible(last)
        for b in self.group.buttons():
            b.setChecked(b.text() == part)

    def go(self, d):
        if self.i + d >= len(self.steps):
            self.accept()
            return
        self.i = max(0, self.i + d)
        self.show_step()

    def keyPressEvent(self, e):
        d = {Qt.Key.Key_Right: 1, Qt.Key.Key_Left: -1}.get(e.key())
        if d == 1 and self.i + 1 < len(self.steps) or d == -1:
            self.go(d)
        elif d is None:
            super().keyPressEvent(e)


def markdown(which):
    """The guide as it is in GUIDE.md."""
    out = []
    for i, (part, name, title, lines) in enumerate(GUIDES[which][1], 1):
        marks = [f"{k}." if which == "app" else "-" for k in range(1, len(lines) + 1)]
        text = [re.sub(r"</?i>", "*", re.sub(r"</?b>", "**", l)) for l in lines]
        out.append(f"### {f'{part}: {title}' if part else f'{i}. {title}'}\n\n![{title}](assets/guide/{name})\n\n"
                   + "".join(f"{m} {l}\n" for m, l in zip(marks, text)))
    return "\n".join(out)
