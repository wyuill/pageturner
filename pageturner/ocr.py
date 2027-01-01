"""OCR in a separate low-priority process so capture is never blocked.

 - OcrService   submit pages, results come back through a callback (on a background thread)
 - run_ocr      reads one image, tries other orientations when the text looks upside down or sideways
"""
import functools, importlib.metadata
import multiprocessing as mp
import os, queue, threading, time

import cv2
import numpy as np

from pageturner import adjust as adj
from pageturner import geometry
from pageturner import page_detect
from pageturner.image_checks import imread

# ---------------------------------------------------------------- OCR engines (run inside the OCR process)
def _lower_priority():
    try:
        if os.name == "nt":
            import ctypes
            ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
        else:
            os.nice(5)
    except Exception:
        pass


@functools.lru_cache
def reader_name(engine):
    """The reader and its version, kept with every page read, as another version brings other models."""
    package = {"windows": "winocr"}.get(engine, "rapidocr")
    try:
        return f"{package} {importlib.metadata.version(package)}"
    except importlib.metadata.PackageNotFoundError:
        return package


def _load_rapid(threads=0):
    """threads: how many processor threads it may use (0: as many as there are cores)."""
    try:
        from rapidocr import RapidOCR                   # current package: keeps word spaces
        try:
            # the per-line angle classifier quietly reads upside-down lines, which hides an upside-down page
            # from the 180-degree check below; without it the page orientation is found (and more is read)
            # text_score 0: keep every text area the detector finds, even badly read ones, so run_ocr can say
            # how much of the page's text was read and mark the rest (lines under KEEP_CONF are not kept as text)
            eng = RapidOCR(params={"Global.log_level": "error", "Global.use_cls": False, "Global.text_score": 0.0,
                                   **({"EngineConfig.onnxruntime.intra_op_num_threads": threads} if threads else {})})
        except Exception:
            eng = RapidOCR()

        def run(img):
            r = eng(img)
            if r is None or getattr(r, "boxes", None) is None:
                return []
            return [(np.asarray(b), t, float(s)) for b, t, s in zip(r.boxes, r.txts, r.scores)]

        def read(crops):                                # pictures of one line each, without looking for the lines first
            r = eng.recognize_txt(crops)
            return [(t, float(s)) for t, s in zip(r.txts, r.scores)]
        if hasattr(eng, "recognize_txt"):
            run.read = read
        return run
    except ImportError:
        from rapidocr_onnxruntime import RapidOCR       # older package: may run words together
        eng = RapidOCR()

        def run(img):
            res, _ = eng(img)
            return [(np.asarray(b), t, float(s)) for b, t, s in (res or [])]
        return run


def _load_windows(lang):
    import winocr
    from PIL import Image
    g = lambda o, k: o[k] if isinstance(o, dict) else getattr(o, k)

    def run(img):
        res = winocr.recognize_pil_sync(Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB)), lang)
        out = []
        for ln in g(res, "lines"):
            rects = [g(w, "bounding_rect") for w in g(ln, "words")]
            if not rects:
                continue
            x0, y0 = min(g(r, "x") for r in rects), min(g(r, "y") for r in rects)
            x1, y1 = max(g(r, "x") + g(r, "width") for r in rects), max(g(r, "y") + g(r, "height") for r in rects)
            out.append((np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], float), g(ln, "text"), 1.0))
        return out
    return run


def _box(pts):
    p = np.asarray(pts, float).reshape(-1, 2)
    return p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()


def _score(raw):
    return sum(c * len(t) for _, t, c in raw)


def _vertical_fraction(raw):
    v = [(_box(b)[3] - _box(b)[1]) > 1.5 * (_box(b)[2] - _box(b)[0]) for b, t, _ in raw if len(t) >= 3]
    return sum(v) / len(v) if v else 0.0


def _unrotate(u0, v0, u1, v1, rot):
    if rot == "cw":
        return v0, 1 - u1, v1, 1 - u0
    if rot == "ccw":
        return 1 - v1, u0, 1 - v0, u1
    if rot == "180":
        return 1 - u1, 1 - v1, 1 - u0, 1 - v0
    return u0, v0, u1, v1


KEEP_CONF = 0.5       # lines read at least this confidently are kept as the page's text
READ_CONF = 0.6       # ... and at least this confidently count as "read" for the % read figure


RETRY_BELOW = 0.7     # pages read worse than this (share of text read) are tried again prepared differently


def _coverage(raw):
    return text_coverage([(list(_box(b)), c, t) for b, t, c in raw])[0]


def _confident(raw):
    return [r for r in raw if r[2] >= KEEP_CONF]


SURE = 0.8            # a page read this confidently, with its lines level, is the right way up (upside down, pages reached 0.73 at most)


def _right_way_up(raw):
    """Whether what was read shows that the page need not be tried any other way up (much of it may still be unread)."""
    good = _confident(raw)
    return len(good) >= 3 and _vertical_fraction(good) < 0.35 and float(np.mean([c for _, _, c in good])) >= SURE


THROUGH_LOOK = 3      # areas that could not be read, before a page is checked for writing showing through from its back
THROUGH_BELOW = 0.85  # writing showing through is only looked for where the page was read less surely than this
THROUGH_CONF = 0.75   # ... and it is that if, turned over like the paper, it reads at least this surely


def _line_picture(img, pts):
    """One line cut out of the picture and made level (None if it is too small)."""
    q = np.asarray(pts, np.float32).reshape(-1, 2)
    if len(q) != 4:
        return None
    w = int(max(np.linalg.norm(q[0] - q[1]), np.linalg.norm(q[2] - q[3])))
    h = int(max(np.linalg.norm(q[0] - q[3]), np.linalg.norm(q[1] - q[2])))
    if w < 8 or h < 8:
        return None
    m = cv2.getPerspectiveTransform(q, np.float32([[0, 0], [w, 0], [w, h], [0, h]]))
    c = cv2.warpPerspective(img, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return np.rot90(c).copy() if h >= 1.5 * w else c


def _darkness(gray, pts):
    """How much darker than the paper the writing in an area is."""
    x0, y0, x1, y1 = (int(max(v, 0)) for v in _box(pts))
    g = gray[y0:y1 + 1, x0:x1 + 1]
    return float(np.percentile(g, 85) - np.percentile(g, 4)) if g.size else 0.0


def _showing_through(raw, img, gray, read):
    """Which of the areas (indexes into raw) are writing on the back of the paper, seen through it. It is backwards, so the
    reader makes nothing of it as it is, but reads it well once it is flipped: left to right for a sheet turned like
    the page of a book, top to bottom for one turned over its top edge. A few areas are tried first, as most pages
    have none. Faint writing and handwriting stay: they read no better backwards. On a page with a good deal of it, scraps that
    are too short to tell, and as pale as what was found, are taken to be more of it."""
    if sum(c < READ_CONF for _, _, c in raw) < THROUGH_LOOK:
        return set()
    todo = []
    for i, (pts, _text, conf) in enumerate(raw):
        crop = _line_picture(img, pts) if conf < THROUGH_BELOW else None
        if crop is not None:
            todo.append((i, conf, crop))
    todo.sort(key=lambda t: -t[2].shape[1] / t[2].shape[0])                # the longest lines say the most

    def hits(some, flip):
        got = read([cv2.flip(crop, flip) for _, _, crop in some]) if some else []
        return {i for (i, conf, _), (text, c) in zip(some, got)
                if c >= THROUGH_CONF and (n := sum(ch.isalnum() for ch in text)) >= 3 and c > conf + (.1 if n >= 8 else .15)}
    first, rest = todo[:8], todo[8:]
    found = {flip: hits(first, flip) for flip in (0, 1)}
    flip = max(found, key=lambda f: len(found[f]))
    if len(found[flip]) < 2:
        return set()
    back = found[flip] | hits(rest, flip)
    if len(back) >= 5:
        pale = [_darkness(gray, raw[i][0]) for i in back]
        usual = [_darkness(gray, pts) for pts, _text, conf in raw if conf > .9]
        limit = min([float(np.percentile(pale, 90)), 1.5 * float(np.median(pale))] + ([.7 * float(np.median(usual))] if usual else []))
        back |= {i for i, (pts, _text, conf) in enumerate(raw) if conf < THROUGH_BELOW and i not in back and _darkness(gray, pts) <= limit}
    return back


def _inside(box, others):
    """Is at least half of a box inside one of the others?"""
    a = max((box[2] - box[0]) * (box[3] - box[1]), 1e-9)
    return any(max(min(box[2], o[2]) - max(box[0], o[0]), 0) * max(min(box[3], o[3]) - max(box[1], o[1]), 0) >= .5 * a for o in others)


def run_ocr(path, run, opts, rated=True):
    img = imread(path)
    if img is None:
        raise ValueError("cannot read image")
    H0, W0 = img.shape[:2]
    s = opts["max_side"] / max(H0, W0)
    if s < 1:
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    img = adj.apply(img, opts.get("adjust"))          # the user's brightness / contrast / clean-background settings
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    work = cv2.cvtColor(cv2.createCLAHE(2.0, (8, 8)).apply(gray), cv2.COLOR_GRAY2BGR)
    h, w = work.shape[:2]
    force_rot = opts.get("force_rot")

    forced = {"180": cv2.ROTATE_180, "cw": cv2.ROTATE_90_CLOCKWISE, "ccw": cv2.ROTATE_90_COUNTERCLOCKWISE}
    # pages are mostly photographed the same way up as the one before (opts["likely"]). Trying that first saves reading
    # a sideways page three times: as it is, then turned each way
    likely, seen = opts.get("likely"), {}

    def turned(name):
        if name not in seen:
            seen[name] = run(cv2.rotate(work, forced[name]))
        return seen[name]
    if force_rot in forced:
        raw, rot = run(cv2.rotate(work, forced[force_rot])), force_rot
    elif force_rot == "none":
        raw, rot = run(work), "none"
    elif likely in forced and _right_way_up(turned(likely)):
        raw, rot = turned(likely), likely
    else:
        raw, rot = run(work), "none"
        good = _confident(raw)
        avg_conf = float(np.mean([c for _, _, c in good])) if good else 0.0
        rot_thresh = opts.get("rot_180_conf", 0.78)

        # sideways page: decided by the shape of the lines, not by confidence, because the reader turns tall lines
        # itself and so reads a sideways page quite confidently (but in the wrong order, and shown sideways)
        if len(good) >= 3 and _vertical_fraction(good) > 0.5:
            # it is sideways, so one of the two quarter turns is right (the other reads upside down, badly). Take the
            # better one even if it doesn't read more than the sideways page did: the sideways read can be as
            # confident, but its lines are in the wrong order. Only stay put if neither turn reads much at all.
            tries = []
            for name in ("cw", "ccw") if likely == "cw" else ("ccw", "cw"):
                tries.append((_score(_confident(turned(name))), name, turned(name)))
                if _right_way_up(turned(name)):
                    break
            best = max(tries, key=lambda t: t[0])
            if best[0] >= 0.6 * _score(good):
                _, rot, raw = best
        elif good and avg_conf < rot_thresh:
            r = turned("180")
            if _score(_confident(r)) > _score(good) * 1.15:
                rot, raw = "180", r

    code = forced.get(rot)
    turn = (lambda im: cv2.rotate(im, code)) if code is not None else (lambda im: im)
    # writing on the back that shows through the paper is not this page's text: it is left out, so that it doesn't count as
    # unread and isn't deep read. Done before the second and third tries below, which such a page then often doesn't need
    through, read = [], getattr(run, "read", None)

    def without(areas):
        return [a for a in areas if a[2] >= THROUGH_BELOW or not _inside(_box(a[0]), through)] if through else areas
    if read and raw:
        back = _showing_through(raw, turn(work), turn(gray), read)
        through = [_box(raw[i][0]) for i in back]
        raw = without([a for i, a in enumerate(raw) if i not in back])

    # a hard page gets a second and third try with the picture prepared differently: no contrast boost (better for
    # clean scans), and with the paper evened out (stains, yellowing, shadow). The best reading is kept. Tested on the
    # examples: no one way suits every page, and well-read pages (most of them) cost nothing extra.
    retry = opts.get("retry_below", RETRY_BELOW)
    if retry and not opts.get("adjust") and raw and (_coverage(raw) or 0) < retry:
        best = (_score(_confident(raw)), raw)
        for g in (gray, adj.clean_background(gray)):
            r = without(run(turn(cv2.cvtColor(g, cv2.COLOR_GRAY2BGR))))
            if _score(_confident(r)) > best[0] * 1.05:
                best = (_score(_confident(r)), r)
        raw = best[1]

    rw, rh = (w, h) if rot in ("none", "180") else (h, w)
    lines, areas = [], []
    for pts, text, conf in raw:
        x0, y0, x1, y1 = _box(pts)
        b = [round(float(v), 4) for v in _unrotate(x0 / rw, y0 / rh, x1 / rw, y1 / rh, rot)]
        text = text.strip()
        if conf >= KEEP_CONF and text:
            lines.append({"text": text, "conf": round(float(conf), 3), "box": b})
        areas.append((b, float(conf), text))
    if lines:
        hm = float(np.median([l["box"][3] - l["box"][1] for l in lines]))
        lines.sort(key=lambda l: (l["box"][1] + l["box"][3]) / 2)
        rows, cur, top = [], [], None
        for l in lines:
            cy = (l["box"][1] + l["box"][3]) / 2
            if top is None or cy - top > 0.6 * hm:
                if cur:
                    rows.append(cur)
                cur, top = [l], cy
            else:
                cur.append(l)
        rows.append(cur)
        lines = [l for r in rows for l in sorted(r, key=lambda l: l["box"][0])]
    if all(c >= 0.999 for _, c, _ in areas) and areas:      # an engine without confidences (Windows): estimate from ink
        readable, unread = _legibility(gray, lines), []
    else:
        readable, unread = text_coverage(areas)
    return {"w": W0, "h": H0, "rotation": rot, "rated": rated, "lines": lines, "readable": readable,
            "unread": unread, "through": [[round(float(v), 4) for v in _unrotate(b[0] / rw, b[1] / rh, b[2] / rw, b[3] / rh, rot)]
                                          for b in through], "slopes": _slopes(raw, rw, rh, rot), "two": page_detect.two_pages(img, lines), "rv": 2}


def text_coverage(areas):
    """How much of the text the detector found was read confidently, by area (0-1, None when no text at all),
    and the boxes of the text that was not. areas: [(box, confidence, text)].

    Only text areas count, so drawings, ruled lines and photos don't drag the figure down. A confident 'read' of
    something with no letters or digits in it (a doodle read as '*') is not text, so it counts neither way."""
    read = total = 0.0
    unread = []
    for b, c, t in areas:
        a = max(b[2] - b[0], 0) * max(b[3] - b[1], 0)
        if a <= 0:
            continue
        if c >= READ_CONF:
            if not any(ch.isalnum() for ch in t):
                continue
            read += a
        else:
            unread.append(b)
        total += a
    if total <= 0:
        return None, []
    return round(read / total, 3), unread


def _legibility(gray, lines):
    """Share of the page's dark ink that falls inside confidently read lines. None = blank page. A rough estimate,
    used only for engines that don't say how sure they are."""
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 35, 15)
    total = int(np.count_nonzero(ink))
    if total < 0.002 * ink.size:
        return None
    mask = np.zeros_like(ink)
    H, W = ink.shape
    for l in lines:
        if l["conf"] >= READ_CONF:
            x0, y0, x1, y1 = l["box"]
            mask[int(y0 * H):int(y1 * H) + 1, int(x0 * W):int(x1 * W) + 1] = 255
    return round(int(np.count_nonzero(ink & mask)) / total, 3)


def _tidy(res, original, geom, cfg):
    """A better crop for a page just read: {"sheet": the corners of the one sheet with the writing on it, or None}. Done here
    because this process has low priority and does one thing at a time."""
    try:
        from pageturner import sheets                                # here: it uses parts of the app that use this module
        q = sheets.look(cfg, original, geom, res["lines"])
        return {"sheet": None if q is None else [[float(x), float(y)] for x, y in q]}
    except Exception as e:                           # the page has been read all the same; only the crop stays as it was
        return {"sheet": None, "error": f"{type(e).__name__}: {e}"}


NO_TEXT, SOME_TEXT = 4, 12       # letters: fewer than the first is a page without text; as many as the second is not just specks


def _letters(res):
    return sum(ch.isalnum() for line in res["lines"] for ch in line["text"])


def text_outside(res, whole, run, opts):
    """Whether a page without text has some on its whole photo, so that it was cropped to the wrong thing. Only pages without text are looked
    at twice; one that is blank keeps its crop."""
    if _letters(res) >= NO_TEXT:
        return False
    try:
        return _letters(run_ocr(whole, run, {**opts, "likely": None, "force_rot": None, "adjust": None})) >= SOME_TEXT
    except Exception:                                # the page has been read all the same; only the crop stays as it was
        return False


def _slopes(raw, rw, rh, rot):
    """Both ends of the longer lines that were read surely (fractions of the unturned page), to see how much they slope."""
    out = []
    for pts, text, conf in raw:
        p = np.asarray(pts, float).reshape(-1, 2)
        if len(p) == 4 and conf >= .7 and len(text) >= 8 and np.hypot(*(p[1] - p[0])) > 4 * np.hypot(*(p[3] - p[0])):
            out.append([round(float(v), 4) for x, y in p[:2] for v in geometry.unturn(x / rw, y / rh, rot)])
    return out[:200]


def ocr_process_main(in_q, out_q):
    _lower_priority()
    engines, likely = {}, None              # likely: which way up the last page was
    limit, usual = 0, cv2.getNumThreads()   # processor threads: 0 = no limit
    while True:
        job = in_q.get()
        if job is None:
            break
        token, path, name, opts = job
        try:
            if opts.get("threads", 0) != limit:              # loading it again takes a moment
                limit = opts.get("threads", 0)
                engines.clear()
                cv2.setNumThreads(limit or usual)
            if name not in engines:
                try:
                    engines[name] = _load_windows(opts.get("windows_lang", "en-GB")) if name == "windows" else _load_rapid(limit)
                except Exception as e:
                    out_q.put(("__note__", None, f"OCR engine '{name}' could not start ({type(e).__name__}: {e})."
                               + (" Using rapidocr instead." if name != "rapidocr" else " Install it with: pip install rapidocr onnxruntime")))
                    if name == "rapidocr":
                        raise
                    engines[name] = engines.get("rapidocr") or _load_rapid(limit)
                    engines.setdefault("rapidocr", engines[name])
            t0 = time.time()
            live = token[1][0] == "__live__"                         # (job number, token): the phone's screen, not a page
            res = run_ocr(path, engines[name], {**opts, "likely": None if live else likely}, rated=(name != "windows" or engines[name] is engines.get("rapidocr")))
            if not live:
                likely = res["rotation"]
                if opts.get("tidy"):
                    res["tidy"] = _tidy(res, **opts["tidy"])
                if opts.get("whole"):
                    res["text_outside"] = text_outside(res, opts["whole"], engines[name], opts)
            res["seconds"] = round(time.time() - t0, 1)
            res["reader"] = reader_name(name)
            res["engine"] = name if engines[name] is not engines.get("rapidocr") or name == "rapidocr" else "rapidocr"
            out_q.put((token, res, None))
        except Exception as e:
            out_q.put((token, None, f"{type(e).__name__}: {e}"))


def short_of_memory(err):
    """Whether a page could not be read (err: what the reader said) only because the computer had no memory left."""
    return any(w in str(err).lower() for w in ("memoryerror", "insufficient memory", "bad allocation", "bad_alloc", "failed to allocate", "unable to allocate"))


GAVE_UP = ("the text reader crashed twice on this page, so it was skipped. "
           "To try once more, press \u00b7\u00b7\u00b7 under the photo in Check photos, then Read the text again.")
GAVE_UP_ALL = ("The text reader keeps crashing, so text reading has stopped. Restart PageTurner to try again; "
               "pages saved meanwhile will be read then.")


class OcrService:
    """Runs the reader process and keeps it running.

    Every page handed in stays on a list until its result comes back. If the reader process dies, or spends longer
    than `ocr_timeout` seconds on one page, it is restarted and every page still on the list is sent again, so none
    are lost. The page it was working on when it went down gets one more try; if that crashes it too, the page is
    skipped and reported (so one bad image can't stop all reading). If it keeps crashing on everything (e.g. a broken
    install), restarting stops after a few tries and the pages stay listed as waiting.

    Results come back through on_result(token, res, err) on a background thread. Special tokens:
      "__note__"       err is a message about the engine (e.g. falling back to another one)
      "__restarted__"  err says the reader was restarted
    """
    MAX_ATTEMPTS = 2            # tries per page when the reader dies on it
    MAX_RESTARTS = 5            # restarts allowed within RESTART_WINDOW before giving up
    RESTART_WINDOW = 600.0

    def __init__(self, cfg, on_result, target=None):
        self.cfg, self.on_result = cfg, on_result
        self.target = target or ocr_process_main
        self._ctx = mp.get_context("spawn")
        self._lock = threading.RLock()
        self._jobs = {}             # job id -> [token, (path, engine, opts), attempts]; dicts keep submit order
        self._next_id = 0
        self._head_since = time.time()   # when the reader started on the oldest waiting page
        self._restart_times = []
        self._stopping = False
        self.broken = False
        self.restarts = 0
        self.proc = self.in_q = self.out_q = None

    @property
    def pending(self):
        return len(self._jobs)

    def position(self, prefix, n):
        """How many pages are ahead of this one (0 = being read now), or None if it is not waiting."""
        with self._lock:
            ahead = 0
            for token, _job, _tries in self._jobs.values():
                if token[0] == prefix and token[1] == n:
                    return ahead
                if token[0] != "__live__":
                    ahead += 1
        return None

    def drop(self, prefix, n):
        """Forget a page waiting to be read: it has another number now. What still comes back for it is ignored."""
        with self._lock:
            for jid in [j for j, (token, *_rest) in self._jobs.items() if token[:2] == (prefix, n)]:
                del self._jobs[jid]

    def _spawn(self):
        self.in_q, self.out_q = self._ctx.Queue(), self._ctx.Queue()
        self.in_q.cancel_join_thread()       # or PageTurner, once closed, waits for ever to hand pages to a reader that has gone
        self.proc = self._ctx.Process(target=self.target, args=(self.in_q, self.out_q), daemon=True)
        self.proc.start()
        self._head_since = time.time()

    def start(self):
        with self._lock:
            self._spawn()
            for jid in list(self._jobs):                # handed in before the reader was started
                self._send(jid)
        threading.Thread(target=self._read, daemon=True).start()

    def submit(self, prefix, n, path, force_rot=None, token=None, adjust=None, tidy=None, threads=0, whole=None):
        """threads: the most processor threads to use (0: no limit). token: what comes back to on_result (default (prefix, n, path)), e.g. ("__live__", 0, path).
        tidy: also see how the page could be cropped better (see _tidy). whole: its original photo, to look at if the page has no text."""
        opts = {"max_side": self.cfg.get("ocr_max_side", 1800),
                "windows_lang": self.cfg.get("windows_ocr_lang", "en-GB"),
                "rot_180_conf": self.cfg.get("ocr_rot180_conf", 0.78),
                "force_rot": force_rot, "adjust": adjust, "tidy": tidy, "threads": threads, "whole": whole}
        with self._lock:
            jid = self._next_id
            self._next_id += 1
            if not self._jobs:
                self._head_since = time.time()
            self._jobs[jid] = [token or (prefix, n, str(path)), (str(path), self.cfg.get("ocr_engine", "rapidocr"), opts), 0]
            if not self.broken:
                self._send(jid)

    def _send(self, jid):
        token, (path, engine, opts), _ = self._jobs[jid]
        try:
            self.in_q.put(((jid, token), path, engine, opts))
        except Exception:
            pass                                    # the watchdog restarts the reader and sends it again

    def _read(self):
        while not self._stopping:
            try:
                item = self.out_q.get(timeout=1)
            except queue.Empty:
                item = None
            except Exception:                       # the queue can break when the reader dies mid-write
                item = None
                time.sleep(0.5)
            if item is not None:
                self._deliver(*item)
            try:
                self._watch()
            except Exception as e:                  # never let the watchdog thread die
                self.on_result("__note__", None, f"Text reader watchdog error: {e}")

    def _deliver(self, tok, res, err):
        if tok == "__note__":
            self.on_result(tok, res, err)
            return
        jid, token = tok
        with self._lock:
            entry = self._jobs.pop(jid, None)
            self._head_since = time.time()
        if entry is not None:                       # None: a late duplicate from before a restart
            self.on_result(token, res, err)

    def _watch(self):
        if self._stopping or self.broken or self.proc is None:
            return
        alive = self.proc.is_alive()
        hung = alive and self._jobs and time.time() - self._head_since > float(self.cfg.get("ocr_timeout", 300))
        if alive and not hung:
            return
        self._restart("stopped responding" if hung else f"stopped unexpectedly (exit code {self.proc.exitcode})")

    def _restart(self, why):
        with self._lock:
            old_proc, old_out = self.proc, self.out_q
        if old_proc.is_alive():
            old_proc.kill()
        old_proc.join(3)
        drained = []                                # results finished just before the crash may still be waiting
        try:
            while True:
                drained.append(old_out.get(timeout=0.3))
        except Exception:
            pass
        for d in drained:
            self._deliver(*d)
        given_up = []
        with self._lock:
            if self._jobs:                          # the reader works in order: the oldest page was the one it was on
                head = next(iter(self._jobs))
                self._jobs[head][2] += 1
                if self._jobs[head][2] >= self.MAX_ATTEMPTS:
                    given_up.append(self._jobs.pop(head))
            now = time.time()
            self._restart_times = [t for t in self._restart_times if now - t < self.RESTART_WINDOW] + [now]
            if len(self._restart_times) > self.MAX_RESTARTS:
                self.broken = True
            else:
                self.restarts += 1
                self._spawn()
                for jid in list(self._jobs):
                    self._send(jid)
            left = len(self._jobs)
        for token, _, _ in given_up:
            self.on_result(token, None, GAVE_UP)
        if self.broken:
            self.on_result("__restarted__", None, GAVE_UP_ALL)
        else:
            self.on_result("__restarted__", None, f"The text reader {why} and was restarted."
                           + (f" {left} waiting page(s) will be read." if left else ""))

    def stop(self):
        self._stopping = True
        try:
            self.in_q.put(None)
        except Exception:
            pass
