"""The page photos last looked at, ready decoded. Decoding a photo takes a noticeable moment, and the same page is shown in
Capture, in Review and in the big viewer; the pages either side of the one shown are decoded in the background."""
import json
import os
from collections import OrderedDict

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QPixmap

from pageturner.ui.widgets.image_view import load_image

KEEP = 6                     # each takes about 15 MB
MAX_SIDE = 2400


def _key(path, rotation, adjust):
    try:
        changed = os.stat(path).st_mtime_ns
    except OSError:
        changed = 0
    return str(path), changed, rotation, json.dumps(adjust, sort_keys=True) if adjust else ""


class _Done(QObject):
    done = Signal(object, object)


class _Load(QRunnable):
    def __init__(self, key, args, out):
        super().__init__()
        self.key, self.args, self.out = key, args, out

    def run(self):
        path, rotation, adjust = self.args
        img = load_image(path, rotation, max_side=MAX_SIDE, adjust=adjust)
        try:
            self.out.done.emit(self.key, img)
        except RuntimeError:                         # the app was closed meanwhile
            pass


class Photos:
    def __init__(self):
        self.kept, self.coming = OrderedDict(), set()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(1)
        self.out = _Done()
        self.out.done.connect(self._arrived)

    def get(self, path, rotation="none", adjust=None):
        """The photo as a QPixmap: always the same one until the file or its settings change."""
        key = _key(path, rotation, adjust)
        pm = self.kept.get(key)
        if pm is None:
            pm = QPixmap.fromImage(load_image(path, rotation, max_side=MAX_SIDE, adjust=adjust))
            self._keep(key, pm)
        self.kept.move_to_end(key)
        return pm

    def soon(self, refs):
        """Decode these pages (see Controller.page_ref) in the background, as they are likely to be next."""
        for r in refs:
            args = (r["path"], r["rotation"], r.get("adjust"))
            key = _key(*args)
            if key not in self.kept and key not in self.coming and key[1]:
                self.coming.add(key)
                self.pool.start(_Load(key, args, self.out))

    def _arrived(self, key, img):
        self.coming.discard(key)
        if key not in self.kept and not img.isNull():
            self._keep(key, QPixmap.fromImage(img))

    def _keep(self, key, pm):
        if not pm.isNull():
            self.kept[key] = pm
            while len(self.kept) > KEEP:
                self.kept.popitem(last=False)
        else:
            self.kept[key] = pm
            self.kept.move_to_end(key, last=False)          # not readable just now: the first to be forgotten


_photos = None


def photos():
    global _photos
    if _photos is None:
        _photos = Photos()
    return _photos
