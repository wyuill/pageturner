"""Mark where the page really is on a folder of test photos, to score page detection against.

    python tools/mark_corners.py [photo folder]

Drag the four round handles onto the page's corners, tick what should be warned about, press Enter to save and
move on. Left / Right moves between photos. Everything is saved to corners.json in the photo folder; the photos
themselves are never changed. Then: python tools/process_examples.py [photo folder]
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QKeySequence, QShortcut                                        # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from pageturner.image_checks import load_upright                                                    # noqa: E402
from pageturner.page_detect import find_page                                                        # noqa: E402
from pageturner.ui.widgets.image_view import ImageView, load_image                                  # noqa: E402

FLAGS = (("covered", "Hand or object over the page"), ("cut", "Part of the page is cut off"))


def load_labels(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"pages": {}}


def save_labels(path, labels):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(labels, indent=1), encoding="utf-8")
    os.replace(tmp, path)


class Marker(QWidget):
    def __init__(self, folder):
        super().__init__()
        self.files = sorted(folder.glob("*.jpg"))
        self.path = folder / "corners.json"
        self.labels = load_labels(self.path)
        lay = QVBoxLayout(self)
        self.title = QLabel()
        lay.addWidget(self.title)
        self.view = ImageView("No photos in this folder", interactive=True)
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.flags = {}
        for key, label in (*FLAGS, ("cover", "This is a cover")):
            self.flags[key] = QCheckBox(label)
            row.addWidget(self.flags[key])
        row.addStretch()
        for label, key, fn in (("Previous (Left)", "Left", lambda: self.go(-1)), ("Skip (Right)", "Right", lambda: self.go(1)),
                               ("Save and next (Enter)", "Return", self.save)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
            QShortcut(QKeySequence(key), self).activated.connect(fn)
        lay.addLayout(row)
        # start at the first photo not yet marked
        self.i = next((i for i, f in enumerate(self.files) if f.name not in self.labels["pages"]), 0)
        self.resize(1200, 900)
        self.show_photo()

    def go(self, d):
        if self.files:
            self.i = (self.i + d) % len(self.files)
            self.show_photo()

    def show_photo(self):
        if not self.files:
            return
        f = self.files[self.i]
        done = self.labels["pages"].get(f.name)
        self.title.setText(f"{f.name}  ({self.i + 1} of {len(self.files)})" + ("  - marked" if done else ""))
        self.view.cancel_crop()
        self.view.set_image(load_image(str(f), max_side=2400))
        corners = done["corners"] if done else None
        if not corners:                                   # start from what the app would find
            img = load_upright(str(f))
            found = find_page(img)
            if found.found:
                corners = [(x / img.shape[1], y / img.shape[0]) for x, y in found.quad]
        self.view.start_crop(corners)
        for key, box in self.flags.items():
            box.setChecked(bool(done) and (done.get("cover", False) if key == "cover" else key in done["warnings"]))

    def save(self):
        quad = self.view.crop_quad()
        if not self.files or not quad:
            return
        self.labels["pages"][self.files[self.i].name] = {
            "corners": [[round(float(x), 4), round(float(y), 4)] for x, y in quad],
            "warnings": [key for key, _ in FLAGS if self.flags[key].isChecked()],
            "cover": self.flags["cover"].isChecked()}
        save_labels(self.path, self.labels)
        self.go(1)


def main():
    app = QApplication(sys.argv)
    w = Marker(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / ".examples")
    w.setWindowTitle("Mark page corners")
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
