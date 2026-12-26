"""Deep read: a second, slower but much better reader for the parts of a page the fast reader (RapidOCR) struggled
with - mostly handwriting, and form entries written over dotted lines.

It runs Qwen3-VL 2B (a small vision-language model) through llama.cpp's llama-server, on the CPU, in the background:
 - only when the fast reader has nothing waiting, so captured pages are still read within seconds;
 - at idle priority and with a capped number of threads (cfg deep_read_threads), so capture never slows;
 - on bands of the page around the poorly read lines, the full width of the page, so a form's printed label and its
   handwritten entry are read together; a long job is resumed chunk by chunk, never lost.

Its text is kept beside the fast reader's (never replacing it): the fast reader still gives the % read, the
outlines and the positions on the photo. A model like this can also guess plausibly wrong words, so its text is
always shown as "deep read - check against the photo".

Tested on the examples (see the deep-read notes in the help): handwriting 68% -> 92% of words right, handwritten
form entries 25% -> 75%, at about 20-60 s per chunk on 2 threads.
"""
import base64, json, os, socket, subprocess, threading, time, urllib.request
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np

import adjust as adj
from image_checks import imread
from ocr import _unrotate

ENGINE = "qwen3-vl-2b"
FILES = {"server": ("llama", "llama-server.exe" if os.name == "nt" else "llama-server"),
         "model": ("qwen", "Qwen3VL-2B-Instruct-Q8_0.gguf"),
         "mmproj": ("qwen", "mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf")}
PROMPT = ("Transcribe all the text in this image exactly as written, line by line, including handwriting. "
          "Keep the original spelling. Output only the text.")
POOR_CONF = 0.85          # fast-reader lines less sure than this are read again
MAX_CHUNKS = 10           # per page; more poor areas than this are merged into bigger bands
MAX_BAND = 0.22           # a band covers at most this share of the page height (before merging)
CHUNK_WIDTH = 1024        # pixels: chunks are sent at most this wide (keeps each one quick)
IDLE_PRIORITY = 0x40      # Windows priority class: only uses the CPU when nothing else wants it
NO_WINDOW = 0x08000000


def default_engine_dir():
    """Outside the app folder on purpose: the app may sit in a synced folder (OneDrive), and the model is 2 GB."""
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return Path(base) / "PageTurner" / "engines"


def engine_dir(cfg):
    return Path(cfg.get("deep_read_dir") or default_engine_dir())


def engine_paths(cfg):
    """{server, model, mmproj} paths, or None when the deep reader is not installed."""
    d = engine_dir(cfg)
    p = {k: d / sub / name for k, (sub, name) in FILES.items()}
    return p if all(v.exists() for v in p.values()) else None


def default_threads():
    return max(1, min(4, (os.cpu_count() or 4) // 4))


GRAPHICS = "graphics"


def graphics_server(cfg):
    """llama.cpp built for the graphics chip (language_models.install_graphics), or None when it is not installed."""
    p = engine_dir(cfg) / "llama-graphics" / FILES["server"][1]
    return p if p.exists() else None


def setup_for(cfg):
    """What reads: "graphics" (the graphics chip), or the number of processor threads as text."""
    if cfg.get("deep_read_graphics") and graphics_server(cfg):
        return GRAPHICS
    return str(int(cfg.get("deep_read_threads") or default_threads()))


def learnt(cfg):
    """How fast this computer has read so far: {setup: actual / usual time per area}."""
    out = {}
    try:
        for k, v in dict(cfg.get("deep_read_speeds") or {}).items():
            if k == GRAPHICS or str(k).isdigit():
                out[str(k)] = min(4.0, max(0.25, float(v)))
    except (TypeError, ValueError):
        pass
    return out


def measured(cfg):
    """What has been learnt, for Settings: "2 threads: about 22 seconds; graphics chip: about 15 seconds"."""
    name = lambda k: "graphics chip" if k == GRAPHICS else f"{k} thread{'s' if k != '1' else ''}"
    return "; ".join(f"{name(k)}: about {v * usual_seconds([0, 0, 1, 0.08], 0.02):.0f} seconds"
                     for k, v in sorted(learnt(cfg).items(), key=lambda t: (t[0] == GRAPHICS, len(t[0]), t[0])))


# ---------------------------------------------------------------- which parts of a page to read again
def to_upright(b, rot):
    """A box in the photo's own coordinates (0-1) -> the same box on the page turned the right way up.
    (The opposite of ocr._unrotate.)"""
    x0, y0, x1, y1 = b
    if rot == "cw":
        return [1 - y1, x0, 1 - y0, x1]
    if rot == "ccw":
        return [y0, 1 - x1, y1, 1 - x0]
    if rot == "180":
        return [1 - x1, 1 - y1, 1 - x0, 1 - y0]
    return [x0, y0, x1, y1]


def line_height(ocr):
    """Typical height of a line of text on the page (0-1), from the fast reader's boxes."""
    rot = ocr.get("rotation", "none")
    hs = [to_upright(l["box"], rot) for l in ocr.get("lines", [])] + [to_upright(b, rot) for b in ocr.get("unread", [])]
    return float(np.median([b[3] - b[1] for b in hs])) if hs else 0.02


def token_budget(band, line_h):
    """Enough for every line the band could hold (about 35 tokens a line), so a stuck model stops early."""
    lines = (band[3] - band[1]) / max(line_h, 0.005)
    return int(min(600, max(60, 35 * lines * 1.3 + 30)))


def usual_seconds(band, line_h):
    """Typical time to read a band: a part for each line of writing it could hold, and a little more. Measured on 713 areas
    of real pages; single areas vary a lot, so the reader also learns how fast this computer is."""
    lines = (band[3] - band[1]) / max(line_h, 0.005)
    return 3 + 8 * min(lines, 16)


def plan_chunks(ocr, poor_conf=POOR_CONF, max_chunks=MAX_CHUNKS, must=(), poor_lines=True):
    """Bands (upright page coordinates [0, y0, 1, y1]) around the lines the fast reader read poorly or not at all,
    and around the boxes in `must` (lines with a possible word-list match, however confidently read).
    Specks and tall narrow marks (a spiral binding, a ruled margin) don't count."""
    rot = ocr.get("rotation", "none")
    lines = ocr.get("lines", [])
    every = [to_upright(l["box"], rot) for l in lines] + [to_upright(b, rot) for b in ocr.get("unread", [])]
    if not every:
        return []
    h = float(np.median([b[3] - b[1] for b in every])) or 0.02
    poor = [to_upright(l["box"], rot) for l in lines if l["conf"] < poor_conf] if poor_lines else []
    poor += [to_upright(b, rot) for b in ocr.get("unread", [])] if poor_lines else []
    poor = [b for b in poor if 0.4 * h <= b[3] - b[1] <= 3 * h and (b[2] - b[0]) >= 0.6 * (b[3] - b[1])]
    poor += [to_upright(b, rot) for b in must]
    if not poor:
        return []
    poor.sort(key=lambda b: b[1])
    bands = []
    for b in poor:
        if bands and b[1] <= bands[-1][1] + 0.8 * h and max(bands[-1][1], b[3]) - bands[-1][0] <= MAX_BAND:
            bands[-1][1] = max(bands[-1][1], b[3])
        else:
            bands.append([b[1], b[3]])
    pad = 0.6 * h
    bands = [[max(0.0, y0 - pad), min(1.0, y1 + pad)] for y0, y1 in bands]
    merged = []
    for b in bands:                                     # padding can make neighbours overlap
        if merged and b[0] <= merged[-1][1]:
            if max(b[1], merged[-1][1]) - merged[-1][0] <= MAX_BAND:
                merged[-1][1] = max(merged[-1][1], b[1])
                continue
            mid = (b[0] + merged[-1][1]) / 2           # too tall to join: share the overlap
            merged[-1][1], b = mid, [mid, b[1]]
        merged.append(b)
    while len(merged) > max_chunks:                     # too many: join the two closest neighbours
        i = min(range(len(merged) - 1), key=lambda k: merged[k + 1][0] - merged[k][1])
        merged[i:i + 2] = [[merged[i][0], merged[i + 1][1]]]
    return [[0.0, round(y0, 4), 1.0, round(y1, 4)] for y0, y1 in merged]


def covers(deep, box, rot):
    """Whether a deep read included the line at `box` (fast-reader coordinates)."""
    b = to_upright(box, rot)
    cy = (b[1] + b[3]) / 2
    return any(c["band"][1] <= cy <= c["band"][3] for c in (deep or {}).get("chunks", []))


def chunk_image(img, rot, band, width=CHUNK_WIDTH):
    """The band cut from the (already adjusted) page photo, turned upright and scaled for the model."""
    code = {"cw": cv2.ROTATE_90_CLOCKWISE, "ccw": cv2.ROTATE_90_COUNTERCLOCKWISE, "180": cv2.ROTATE_180}.get(rot)
    if code is not None:
        img = cv2.rotate(img, code)
    H, W = img.shape[:2]
    crop = img[int(band[1] * H):max(int(band[3] * H), int(band[1] * H) + 2), int(band[0] * W):int(band[2] * W)]
    s = min(1.0, width / max(crop.shape[1], 1))
    return cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else crop


def text_lines(text):
    """The model's answer as lines; drops empty lines, code fences and runaway repeats."""
    out = []
    for t in (text or "").replace("\r", "").split("\n"):
        t = t.strip()
        if not t or t.startswith("```"):
            continue
        if len(out) >= 2 and out[-1] == t and out[-2] == t:
            continue                                     # the same line over and over: the model got stuck
        words = t.split()
        if len(words) >= 12 and max(words.count(w) for w in set(words)) > 0.5 * len(words):
            continue                                     # "5 5 5 5 5 ...": stuck on one word
        out.append(t)
    return out


def stuck(text, least=120, times=3):
    """Whether the end of the text is the same thing over and over (the model is stuck, and would go on until it runs out
    of tokens): the length of the text up to the end of the first copy, else None. On 717 areas of real pages, 51 got stuck
    like this and none of them went on to anything new."""
    for p in range(1, len(text) // times + 1):
        need = max(times * p, least)
        if need > len(text):
            continue
        if text[-p:] == text[-2 * p:-p] and text[-(need - p):] == text[-need:-p]:
            i = len(text) - need
            while i > 0 and text[i - 1] == text[i - 1 + p]:
                i -= 1
            return i + p
    return None


def chunk_lines(band, lines, rot):
    """Spread the lines read from a band evenly down it (photo coordinates), so matches can be outlined roughly."""
    k = max(len(lines), 1)
    y0, y1 = band[1], band[3]
    out = []
    for i, t in enumerate(lines):
        u = [band[0], y0 + (y1 - y0) * i / k, band[2], y0 + (y1 - y0) * (i + 1) / k]
        out.append({"text": t, "box": [round(float(v), 4) for v in _unrotate(*u, rot)]})
    return out


# ---------------------------------------------------------------- the llama.cpp server
class Server:
    def __init__(self, paths, threads, log_path=None):
        self.paths, self.threads, self.log_path = paths, int(threads), log_path
        self.proc, self.port = None, None

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start(self, timeout=240):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        t = str(self.threads)
        cmd = [str(self.paths["server"]), "-m", str(self.paths["model"]), "--mmproj", str(self.paths["mmproj"]),
               "--host", "127.0.0.1", "--port", str(self.port), "-t", t, "-tb", t, "-ngl", self.paths.get("layers", "0"),
               "--parallel", "1", "-c", "4096"]
        flags = (IDLE_PRIORITY | NO_WINDOW) if os.name == "nt" else 0
        log = open(self.log_path, "w") if self.log_path else subprocess.DEVNULL
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=log, creationflags=flags,
                                     cwd=str(Path(self.paths["server"]).parent))
        end = time.time() + timeout
        while time.time() < end:
            if not self.alive():
                raise RuntimeError("the deep reader stopped while starting")
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=2)
                return
            except Exception:
                time.sleep(1)
        self.stop()
        raise RuntimeError("the deep reader took too long to start")

    def read(self, img, timeout=600, max_tokens=600):
        """The text of the picture. It is watched as it is written, and stopped as soon as the model gets stuck."""
        ok, png = cv2.imencode(".png", img)
        body = {"messages": [{"role": "user", "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}},
                    {"type": "text", "text": PROMPT}]}],
                "temperature": 0, "max_tokens": int(max_tokens), "repeat_penalty": 1.15, "repeat_last_n": 64, "stream": True}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        text, checked, end = "", 0, time.time() + timeout
        with urllib.request.urlopen(req, timeout=timeout) as r:      # closing it stops the model
            for line in r:
                if not line.startswith(b"data:") or line.strip() == b"data: [DONE]":
                    continue
                d = json.loads(line[5:])
                if "error" in d:
                    raise RuntimeError(str(d["error"])[:200])
                text += ((d.get("choices") or [{}])[0].get("delta") or {}).get("content") or ""
                if len(text) - checked >= 20:
                    checked, keep = len(text), stuck(text)
                    if keep is not None:
                        return text[:keep]
                if time.time() > end:
                    raise TimeoutError("the deep reader took too long")
        return text

    def stop(self):
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(10)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        self.proc = None


# ---------------------------------------------------------------- the background reader
class DeepReader:
    """Reads the hard parts of pages in the background, one chunk at a time.

    submit() plans a page's chunks (pages with none are finished at once). The worker reads chunks only while
    can_run() says yes (the fast reader is idle), so new pages are never held up for long; a page part-way through
    keeps the chunks already read. Each finished page goes to on_result(prefix, n, result) on the worker thread:
      {"engine", "v", "chunks": [{"band", "text", "seconds"}], "lines": [{"text", "box", "chunk"}], "seconds"}
    on_state(text) reports problems (not installed, crashed) for the activity list.
    """
    RESTARTS = 3
    REST = 120                              # seconds with nothing to read before the model (2 GB of memory) is put away

    def __init__(self, cfg, on_result, can_run=lambda: True, on_state=lambda text: None, server_cls=Server):
        self.cfg, self.on_result, self.can_run, self.on_state = cfg, on_result, can_run, on_state
        self.server_cls = server_cls
        self.jobs = OrderedDict()           # (prefix, n) -> job dict
        self.lock = threading.Condition()
        self.server = None
        self.current = None                 # (prefix, n) being read
        self.focus = None                   # the piece that is open: its pages go before any other piece's
        self.broken, self.restarts = "", 0
        self.stopping = False
        self.using = ""                     # what the running server reads with (see setup_for)
        self.no_graphics = False            # the graphics chip did not work: the processor is used until PageTurner is restarted
        self.speed = learnt(cfg).get(setup_for(cfg), 1.0)       # actual / usual time per area, learnt as it goes (time estimates)
        self.thread = threading.Thread(target=self._loop, daemon=True, name="deep-read")
        self.thread.start()

    # -------------------------------------------------- queue
    @property
    def enabled(self):
        return bool(self.cfg.get("deep_read", True)) and engine_paths(self.cfg) is not None

    def pending(self, prefix=None):
        """Chunks waiting: all pages, or one piece's."""
        with self.lock:
            return sum(len(j["chunks"]) - len(j["done"]) for k, j in self.jobs.items() if prefix in (None, k[0]))

    def _left(self, job):
        """Estimated seconds still needed for a job, going by the size of each area not yet read."""
        done = {d["i"] for d in job["done"]}
        return self.speed * sum(usual_seconds(b, job["line_h"]) for i, b in enumerate(job["chunks"]) if i not in done)

    def seconds_left(self, prefix=None):
        """Estimated reading time waiting: all pages, or one piece's."""
        with self.lock:
            return sum(self._left(j) for k, j in self.jobs.items() if prefix in (None, k[0]))

    def set_focus(self, prefix):
        with self.lock:
            self.focus = prefix
            self.lock.notify_all()

    def _order(self):
        """The queue in the order it will be read (call with the lock held)."""
        return sorted(self.jobs, key=lambda k: k[0] != self.focus)      # stable: otherwise as queued

    def waiting(self, prefix, n):
        with self.lock:
            j = self.jobs.get((prefix, n))
            return None if j is None else (len(j["chunks"]) - len(j["done"]))

    def submit(self, prefix, n, path, ocr, adjust=None, first=False, must=(), extra=False):
        """Queue a page. must: boxes always read (lines with a possible match). extra: read only those, and add the
        result to the page's earlier deep read (result["extra"] is True) instead of replacing it."""
        chunks = plan_chunks(ocr, float(self.cfg.get("deep_read_conf", POOR_CONF)), must=must, poor_lines=not extra)
        if not chunks:
            self.on_result(prefix, n, {"engine": ENGINE, "v": 1, "chunks": [], "lines": [], "seconds": 0.0,
                                       "rotation": ocr.get("rotation", "none"), "extra": extra})
            return 0
        job = {"prefix": prefix, "n": n, "path": str(path), "rot": ocr.get("rotation", "none"), "adjust": adjust,
               "chunks": chunks, "done": [], "t0": time.time(), "line_h": line_height(ocr), "extra": extra}
        with self.lock:
            self.jobs[(prefix, n)] = job
            if first:
                self.jobs.move_to_end((prefix, n), last=False)
            self.lock.notify_all()
        return len(chunks)

    def position(self, prefix, n):
        """Where a page is in the queue: {"index" (0 = next / being read), "ahead" (areas before it), "left" (its own
        areas still to read), "seconds" (estimated, until it is finished), "now" (being read now)}, or None if it is not waiting."""
        with self.lock:
            ahead, wait = 0, 0.0
            for i, key in enumerate(self._order()):
                j = self.jobs[key]
                left = len(j["chunks"]) - len(j["done"])
                wait += self._left(j)
                if key == (prefix, n):
                    return {"index": i, "ahead": ahead, "left": left, "total": len(j["chunks"]),
                            "seconds": wait, "now": self.current == key}
                ahead += left
        return None

    def prioritise(self, prefix, n):
        """Read this page next. If another page is being read, it pauses after the area it is on (keeping what it
        has read) and carries on afterwards."""
        with self.lock:
            if (prefix, n) not in self.jobs:
                return False
            self.jobs.move_to_end((prefix, n), last=False)
            self.lock.notify_all()
            return True

    def cancel(self, prefix, n):
        with self.lock:
            self.jobs.pop((prefix, n), None)

    def cancel_piece(self, prefix):
        with self.lock:
            for k in [k for k in self.jobs if k[0] == prefix]:
                del self.jobs[k]

    def cancel_all(self):
        with self.lock:
            self.jobs.clear()

    def wake(self):
        with self.lock:
            self.lock.notify_all()

    def stop(self):
        with self.lock:
            self.stopping = True
            self.lock.notify_all()
        server = self.server
        if server:
            server.stop()

    # -------------------------------------------------- worker
    def _next_job(self):
        since = time.time()
        while True:
            with self.lock:
                if self.stopping:
                    return None
                if self.jobs and self.enabled and not self.broken and self.can_run():
                    key = self._order()[0]
                    self.current = key
                    return self.jobs[key]
                rest = self.server and (not self.enabled or not self.jobs and time.time() - since > self.REST)
                if not rest:
                    self.lock.wait(2.0)          # can_run changes without notice: look again now and then
            if rest:                             # not while holding the lock: the window asks for the queue every second
                server, self.server = self.server, None
                server.stop()                    # started again when there is something to read

    def _ensure_server(self):
        setup = setup_for({**self.cfg, "deep_read_graphics": self.cfg.get("deep_read_graphics") and not self.no_graphics})
        if self.server and self.server.alive():
            if setup == self.using:
                return True
            self.server.stop()                   # the setting was changed: start again with it
        self.using, self.speed = setup, learnt(self.cfg).get(setup, self.speed)
        log = Path(self.cfg.get("base_dir", ".")) / "_deep" / "server.log"
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            log = None
        paths = engine_paths(self.cfg)
        if setup == GRAPHICS:
            paths = {**paths, "server": graphics_server(self.cfg), "layers": "99"}      # all of the model on the graphics chip
        self.server = self.server_cls(paths, int(self.cfg.get("deep_read_threads") or default_threads()), log)
        try:
            self.server.start()
            return True
        except Exception as e:
            self._failed(f"could not start ({e})")
            return False

    def _failed(self, why):
        if self.using == GRAPHICS:               # not a reason to give up: the processor can do it
            self.no_graphics = True
            self.server.stop()
            self.on_state(f"Deep read: the graphics chip did not work ({why}). Using the processor until PageTurner is restarted.")
            return
        self.restarts += 1
        if self.server:
            self.server.stop()
        if self.restarts >= self.RESTARTS:
            self.broken = why
            self.on_state(f"Deep read has stopped: {why}. Restart PageTurner to try again.")
        else:
            self.on_state(f"Deep read: {why}; trying again.")
            time.sleep(5)

    def _loop(self):
        while True:
            job = self._next_job()
            if job is None:
                return
            if not self._ensure_server():
                continue
            key = (job["prefix"], job["n"])
            try:
                img = imread(job["path"])
                if img is None:
                    raise FileNotFoundError(job["path"])
                img = adj.apply(img, job["adjust"])
            except Exception:
                self.cancel(*key)                # photo gone (discarded / retaken): nothing to read
                continue
            for i, band in enumerate(job["chunks"]):
                if i in {d["i"] for d in job["done"]}:
                    continue
                with self.lock:
                    if self.stopping or self.jobs.get(key) is not job:
                        break                    # cancelled, or the page was submitted again
                    if not self.can_run():
                        break                    # the fast reader has work: let it go first, resume later
                    if self._order()[0] != key:
                        break                    # another page is now first (moved up, or the open piece has one)
                t = time.time()
                try:
                    text = self.server.read(chunk_image(img, job["rot"], band),
                                            max_tokens=token_budget(band, job["line_h"]))
                except Exception as e:
                    if not self.server.alive():
                        self._failed(f"the reader stopped ({type(e).__name__})")
                        break
                    text = ""                     # one bad chunk: skip it, keep going
                took = time.time() - t
                if text:
                    ratio = min(4.0, max(0.25, took / usual_seconds(band, job["line_h"])))
                    self.speed = 0.8 * self.speed + 0.2 * ratio
                    self.cfg["deep_read_speeds"] = {**learnt(self.cfg), self.using: round(self.speed, 2)}       # saved with the other settings
                job["done"].append({"i": i, "band": band, "text": text, "seconds": round(took, 1)})
            with self.lock:
                finished = self.jobs.get(key) is job and len(job["done"]) == len(job["chunks"])
                if finished:
                    del self.jobs[key]
                self.current = None
            if finished:
                self.restarts = 0
                self.on_result(job["prefix"], job["n"], self._result(job))

    def _result(self, job):
        chunks, lines = [], []
        for d in sorted(job["done"], key=lambda d: d["i"]):
            ls = text_lines(d["text"])
            for l in chunk_lines(d["band"], ls, job["rot"]):
                lines.append({**l, "chunk": len(chunks)})
            chunks.append({"band": d["band"], "text": "\n".join(ls), "seconds": d["seconds"]})
        return {"engine": ENGINE, "v": 1, "chunks": chunks, "lines": lines, "rotation": job["rot"],
                "seconds": round(sum(c["seconds"] for c in chunks), 1), "extra": job["extra"]}
