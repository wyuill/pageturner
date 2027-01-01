"""Deep read: a second, slower but much better reader for the parts of a page the fast reader (RapidOCR) struggled
with - mostly handwriting, and form entries written over dotted lines.

It runs a small vision-language model (GLM-OCR, or another one of MODELS) through llama.cpp's llama-server, in the background:
 - only when the fast reader has nothing waiting, so captured pages are still read within seconds;
 - at idle priority and with a capped number of threads (cfg deep_read_threads), so capture never slows;
 - on bands of the page around the poorly read lines, as wide as the writing there, so a form's printed label and its
   handwritten entry are read together; a long job is resumed chunk by chunk, never lost. Not the whole width of the photo:
   with the desk and other papers in it the writing came out about 5 pixels high, too small to read, and was made up.

Its text is kept beside the fast reader's (never replacing it): the fast reader still gives the % read, the
outlines and the positions on the photo. A model like this can also guess plausibly wrong words, so its text is
always shown as "deep read - check against the photo". Shown writing it cannot make out at all (upside down, showing through
the paper), it makes something up, often about our own time. So how sure it was of each word is kept too, and what it was
only guessing is left out (see guesses).

Tested on 35 hard areas of real pages, scored against a careful reading by eye (words right / words made up, after leaving out
the guesses / seconds per area on the processor with 3 threads, and on the graphics chip of a laptop):
    GLM-OCR       88% / 39 / 7 / 3      sometimes leaves out handwriting beside print, without a sign of it
    Qwen3-VL 2B   85% / 55 / 12 / 7 to 10
A small test: on other pages it can be the other way round. Also tried, and no better: PaddleOCR-VL 1.8, Qwen3.5 2B, LightOnOCR 3
and Qwen3-VL 4B.
"""
import base64, ctypes, json, math, os, re, socket, subprocess, threading, time, urllib.request
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np

from pageturner import adjust as adj
from pageturner.image_checks import imread
from pageturner.ocr import _unrotate

VERSION = 2               # 2: cut to where the writing is, and with how sure the model was
SERVER = ("llama", "llama-server.exe" if os.name == "nt" else "llama-server")
# What it can read with; the first is used unless another is chosen in Settings. "pace": time per area, against Qwen3-VL 2B.
# deep_install.py says where the files come from.
MODELS = {
    "glm": {"name": "GLM-OCR", "engine": "glm-ocr", "mb": 1440, "pace": 0.5, "prompt": "OCR:",
            "files": {"model": ("glm", "GLM-OCR-Q8_0.gguf"), "mmproj": ("glm", "mmproj-GLM-OCR-Q8_0.gguf")}},
    "qwen": {"name": "Qwen3-VL 2B", "engine": "qwen3-vl-2b", "mb": 2300, "pace": 1.0,
             "prompt": "Transcribe all the text in this image exactly as written, line by line, including handwriting. "
                       "Keep the original spelling. Output only the text.",
             "files": {"model": ("qwen", "Qwen3VL-2B-Instruct-Q8_0.gguf"), "mmproj": ("qwen", "mmproj-Qwen3VL-2B-Instruct-Q8_0.gguf")}}}
POOR_CONF = 0.85          # fast-reader lines less sure than this are read again
MAX_CHUNKS = 10           # per page; more poor areas than this are merged into bigger bands
MAX_BAND = 0.22           # a band covers at most this share of the page height (before merging)
CHUNK_WIDTH = 1024        # pixels: chunks are sent at most this wide (keeps each one quick)
WIDEST = 1600             # unless the writing would then be too small to read:
LETTERS = 24              # pixels: a line should be at least this high
IDLE_PRIORITY = 0x40      # Windows priority class: only uses the CPU when nothing else wants it
NO_WINDOW = 0x08000000


def default_engine_dir():
    """Outside the app folder on purpose: the app may sit in a synced folder (OneDrive), and the model is 2 GB."""
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return Path(base) / "PageTurner" / "engines"


def engine_dir(cfg):
    return Path(cfg.get("deep_read_dir") or default_engine_dir())


def chosen_model(cfg):
    """Which of MODELS is chosen in Settings (it may not be downloaded yet)."""
    m = cfg.get("deep_read_model")
    return m if m in MODELS else next(iter(MODELS))


def model_paths(cfg, model):
    """{server, model, mmproj} paths of one of MODELS, or None when it is not all there."""
    d = engine_dir(cfg)
    p = {k: d / sub / name for k, (sub, name) in {"server": SERVER, **MODELS[model]["files"]}.items()}
    return p if all(v.exists() for v in p.values()) else None


def model_for(cfg):
    """Which of MODELS reads: the chosen one, or until that has been downloaded another one that is there."""
    chosen = chosen_model(cfg)
    return next((m for m in (chosen, *MODELS) if model_paths(cfg, m)), chosen)


def engine_paths(cfg):
    """{server, model, mmproj} paths, or None when the deep reader is not installed."""
    return model_paths(cfg, model_for(cfg))


def engine_name(engine):
    """A page's deep["engine"] as it is called in Settings."""
    return next((m["name"] for m in MODELS.values() if m["engine"] == engine), "")


def default_threads():
    return max(1, min(4, (os.cpu_count() or 4) // 4))


GRAPHICS = "graphics"


def graphics_server(cfg):
    """llama.cpp built for the graphics chip (language_models.install_graphics), or None when it is not installed."""
    p = engine_dir(cfg) / "llama-graphics" / SERVER[1]
    return p if p.exists() else None


def setup_for(cfg):
    """What reads: the model, and "graphics" (the graphics chip) or the number of processor threads: "glm:graphics", "glm:3"."""
    on = GRAPHICS if cfg.get("deep_read_graphics") and graphics_server(cfg) else int(cfg.get("deep_read_threads") or default_threads())
    return f"{model_for(cfg)}:{on}"


SHARES = (100, 75, 50, 25)     # percent of the time the graphics chip may be kept working, as chosen in Settings


def graphics_share(cfg):
    """0.25 to 1."""
    try:
        return min(1.0, max(0.25, float(cfg.get("deep_read_share") or 100) / 100))
    except (TypeError, ValueError):
        return 1.0


def _low_graphics_priority(proc):
    """Let everything else that draws on the screen go before the reader (Windows only; it does not matter if it cannot be done)."""
    try:
        ctypes.WinDLL("gdi32").D3DKMTSetProcessSchedulingPriorityClass(ctypes.c_void_p(int(proc._handle)), 0)      # 0: idle
    except (OSError, AttributeError):
        pass


@contextmanager
def paced(proc, share, period=0.1):
    """Keep a program working for only this share of the time, by holding it still in short turns. It has no setting of its own for
    how hard it uses the graphics chip, and this leaves gaps for the rest of the computer (measured: 0.5 took the chip from
    nearly all to about 60%, 0.25 to about 35%)."""
    if share >= 1 or os.name != "nt" or proc is None:
        yield
        return
    nt, handle, done = ctypes.WinDLL("ntdll"), ctypes.c_void_p(int(proc._handle)), threading.Event()

    def turns():
        while not done.wait(period * share):
            nt.NtSuspendProcess(handle)
            try:
                done.wait(period * (1 - share))
            finally:
                nt.NtResumeProcess(handle)
    t = threading.Thread(target=turns, daemon=True, name="deep-read-pace")
    t.start()
    try:
        yield
    finally:
        done.set()
        t.join(2)


def learnt(cfg):
    """How fast this computer has read so far: {setup: actual / usual time per area}."""
    out = {}
    try:
        for k, v in dict(cfg.get("deep_read_speeds") or {}).items():
            model, _, on = (str(k) if ":" in str(k) else f"qwen:{k}").partition(":")       # without a model: from when there was only one
            if model in MODELS and (on == GRAPHICS or on.isdigit()):
                out[f"{model}:{on}"] = pace(float(v))
    except (TypeError, ValueError):
        pass
    return out


def pace(ratio):
    """Actual / usual time, without the odd outlier."""
    return min(4.0, max(0.03, ratio))


def expected(cfg, setup):
    """Actual / usual time per area of a setup: as learnt, or else worked out from another model with the same setup."""
    known, (model, on) = learnt(cfg), setup.split(":")
    if setup in known:
        return known[setup]
    return MODELS[model]["pace"] * next((known[f"{m}:{on}"] / MODELS[m]["pace"] for m in MODELS if f"{m}:{on}" in known), 1.0)


def measured(cfg):
    """What has been learnt, for Settings: "GLM-OCR: 2 threads about 9 seconds, graphics chip about 4 seconds; Qwen3-VL 2B: ..."."""
    name = lambda k: "graphics chip" if k == GRAPHICS else f"{k} thread{'s' if k != '1' else ''}"
    known = [(*k.split(":"), v) for k, v in learnt(cfg).items()]
    each = {m: ", ".join(f"{name(on)} about {max(1, round(v * usual_seconds([0, 0, 1, 0.08], 0.02)))} seconds" for of, on, v in
                         sorted(known, key=lambda t: (t[1] == GRAPHICS, len(t[1]), t[1])) if of == m) for m in MODELS}
    return "; ".join(f"{MODELS[m]['name']}: {said}" for m, said in each.items() if said)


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
    """Bands (upright page coordinates [x0, y0, x1, y1]) around the lines the fast reader read poorly or not at all,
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
    writing = lambda b: 0.4 * h <= b[3] - b[1] <= 3 * h and (b[2] - b[0]) >= 0.6 * (b[3] - b[1])
    poor = [b for b in poor if writing(b)]
    asked = [to_upright(b, rot) for b in must]
    poor += asked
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
    out = []
    for y0, y1 in merged:                               # as wide as all the writing there, with a margin
        # the boxes in must count whatever their shape (writing up the margin): left outside, they would be read again at every start
        y0, y1 = between_lines(y0, y1, [b for b in every if writing(b)] + [b for b in asked if not writing(b)], h)
        there = [b for b in every if (writing(b) or b in poor) and y0 <= (b[1] + b[3]) / 2 <= y1] or [[0.0, y0, 1.0, y1]]
        out.append([round(max(0.0, min(b[0] for b in there) - 0.02), 4), round(y0, 4),
                    round(min(1.0, max(b[2] for b in there) + 0.02), 4), round(y1, 4)])
    return out


def between_lines(y0, y1, lines, h):
    """The band y0 to y1 with its edges moved so that they cut between lines of writing, not through them: a model shown half a
    line makes up the rest. The lines with their middle in the band stay in it, whole. lines: upright boxes; h: the usual height.
    (Moving the edges further, to where the least is cut off, read no more words right, made more up and took longer.)"""
    mine = [b for b in lines if y0 <= (b[1] + b[3]) / 2 <= y1]
    if not mine:
        return y0, y1
    first, last, gap = min(b[1] for b in mine), max(b[3] for b in mine), 0.25 * h
    top, bottom = first - gap, last + gap
    above = [b[3] for b in lines if (b[1] + b[3]) / 2 < y0 and b[3] > top]
    below = [b[1] for b in lines if (b[1] + b[3]) / 2 > y1 and b[1] < bottom]
    if above:
        top = min(first, max(above))
    if below:
        bottom = max(last, min(below))
    return max(0.0, top), min(1.0, bottom)


def asked_bands(band, ocr):
    """An area you drew (upright page coordinates), cut into bands the model can read: between lines of writing where it can."""
    x0, y0, x1, y1 = band
    k = max(1, math.ceil((y1 - y0) / MAX_BAND - 0.05))
    rot, step = ocr.get("rotation", "none"), (y1 - y0) / k
    seen = [to_upright(b, rot) for b in [l["box"] for l in ocr.get("lines", [])] + ocr.get("unread", []) + ocr.get("through", [])]
    seen = [b for b in seen if b[2] > x0 and b[0] < x1]
    cuts = [y0]
    for i in range(1, k):
        near = [y0 + step * (i + d / 20) for d in range(-5, 6)]
        cuts.append(min(near, key=lambda y: (sum(b[1] < y < b[3] for b in seen), abs(y - y0 - step * i))))
    return [[round(x0, 4), round(a, 4), round(x1, 4), round(b, 4)] for a, b in zip(cuts, [*cuts[1:], y1])]


def covers(deep, box, rot):
    """Whether a deep read included the line at `box` (fast-reader coordinates)."""
    b = to_upright(box, rot)
    cy = (b[1] + b[3]) / 2
    return any(c["band"][1] <= cy <= c["band"][3] for c in (deep or {}).get("chunks", []))


def in_place(ocr, deep):
    """The page in reading order, with the deep read in place of what the fast reader made of the same part:
    [("ocr", [lines]), ("deep", [lines]), ("under", [lines])], lines as places in that reader's lines. "under": the fast reader's lines
    that the deep read before it stands for."""
    fast, rot, read = ocr.get("lines", []), ocr.get("rotation", "none"), {}
    for j, l in enumerate((deep or {}).get("lines", [])):
        if l["text"].strip():
            read.setdefault(l["chunk"], []).append(j)
    bands = {k: deep["chunks"][k]["band"] for k in read}
    up = [to_upright(l["box"], rot) if any(l["box"]) else None for l in fast]
    mid = [b and ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in up]
    where = [next((k for k, b in bands.items() if m and b[0] <= m[0] <= b[2] and b[1] <= m[1] <= b[3]), None) for m in mid]
    at = {}
    for k, b in sorted(bands.items(), key=lambda t: t[1][1]):              # at its first line, or else before what is lower on the page
        first = next((i for i, w in enumerate(where) if w == k), None)
        if first is None:
            first = next((i for i, m in enumerate(mid) if m and where[i] is None and m[1] > (b[1] + b[3]) / 2), len(fast))
        at.setdefault(first, []).append(k)
    out = []
    for i in range(len(fast) + 1):
        for k in at.get(i, ()):
            out.append(("deep", read[k]))
            if k in where:
                out.append(("under", [j for j, w in enumerate(where) if w == k]))
        if i < len(fast) and where[i] is None:
            if not out or out[-1][0] != "ocr":
                out.append(("ocr", []))
            out[-1][1].append(i)
    return out


def chunk_image(img, rot, band, line_h=0):
    """The band cut from the (already adjusted) page photo, turned upright and scaled for the model. line_h: the height of a
    line of writing (of the page)."""
    code = {"cw": cv2.ROTATE_90_CLOCKWISE, "ccw": cv2.ROTATE_90_COUNTERCLOCKWISE, "180": cv2.ROTATE_180}.get(rot)
    if code is not None:
        img = cv2.rotate(img, code)
    H, W = img.shape[:2]
    crop = img[int(band[1] * H):max(int(band[3] * H), int(band[1] * H) + 2), int(band[0] * W):int(band[2] * W)]
    s = CHUNK_WIDTH / max(crop.shape[1], 1)
    if line_h and s * line_h * H < LETTERS:
        s = min(LETTERS / (line_h * H), WIDEST / max(crop.shape[1], 1))
    s = min(1.0, s)
    return cv2.resize(crop, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else crop


def text_lines(text):
    """The model's answer as lines; drops empty lines, code fences and runaway repeats."""
    return [t for _i, t in _good_lines(text)]


def _good_lines(text):
    """[(which line of the answer, its text)]"""
    out, at = [], []
    for i, t in enumerate((text or "").replace("\r", "").split("\n")):
        t = t.strip()
        if not t or t.startswith("```"):
            continue
        if len(out) >= 2 and out[-1] == t and out[-2] == t:
            continue                                     # the same line over and over: the model got stuck
        words = t.split()
        if len(words) >= 12 and max(words.count(w) for w in set(words)) > 0.5 * len(words):
            continue                                     # "5 5 5 5 5 ...": stuck on one word
        out.append(t)
        at.append(i)
    return list(zip(at, out))


# ---------------------------------------------------------------- how sure the model was
OPENING = 40              # pieces of words: once it is making things up it soon believes itself, so the start tells the most
SURE_OPENING = 0.5
SURE_LINE = 0.45


def certainty(tokens):
    """tokens: [(piece of text, log of its probability)] as the model gave them. Returns (how sure it was at the start, [how
    sure it was of each line]), 0 to 1."""
    mean = lambda ps: math.exp(sum(ps) / len(ps)) if ps else 0.0
    lines = [[]]
    for text, p in tokens:
        for k, part in enumerate(text.split("\n")):
            if k:
                lines.append([])
            if part.strip():
                lines[-1].append(p)
    return mean([p for _t, p in tokens[:OPENING]]), [mean(ps) for ps in lines]


_MODERN = re.compile(
    r"www\.|https?:|\.(?:com|org|edu|gov|net)\b|\.(?:co|ac)\.uk|\w@\w|[\u00a9]|all rights reserved|"                # our own time
    r"\b\d\d?[/.\-]\d\d?[/.\-](?:199\d|20[0-4]\d)\b|\b(?:199\d|20[0-4]\d)[/.\-]\d\d?(?:[/.\-]\d\d?)?\b|"
    r"\b(?:jan|feb|mar|apr|may|june?|july?|aug|sept?|oct|nov|dec)[a-z]*\.?,?\s+(?:\d\d?(?:st|nd|rd|th)?,?\s+)?(?:199\d|20[0-4]\d)\b|"
    r"\b(?:the (?:image|handwritten text)|text (?:in|appears|is handwritten)|transcription|not possible to determine)\b|"   # talks about its task
    r"\ba b c d e f g\b|\b1 2 3 4 5 6 7 8\b|0123456789|\*\*|"
    r"[\u0590-\u06ff\u0900-\u0e7f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", re.I)                                      # other scripts


_STUCK = re.compile(r"([^\W_])\1{9,}")                       # "40000000000": stuck on one letter or figure


def guesses(deep, ocr):
    """{line index: why} of the lines that were probably made up: the model was not sure of them, or they say something that no
    paper of the time could. An area that starts like that is left out whole, unless the fast reader saw the same words there."""
    lines, out = deep.get("lines", []), {}
    if not lines:
        return out
    seen = " ".join(l["text"].lower() for l in ocr.get("lines", []))
    areas = {}
    for i, l in enumerate(lines):
        areas.setdefault(l.get("chunk", 0), []).append(i)
    for k, idx in areas.items():
        opening = deep["chunks"][k].get("sure") if k < len(deep.get("chunks", [])) else None
        words = re.findall(r"[^\W\d_]{4,}", " ".join(lines[i]["text"].lower() for i in idx))
        agreed = sum(w in seen for w in words) / len(words) if words else 0.0
        modern = [i for i in idx if _MODERN.search(lines[i]["text"])]
        if opening is not None and opening < SURE_OPENING and agreed < 0.5:
            out.update((i, "it was guessing") for i in idx)
        elif modern and agreed < 0.3:
            out.update((i, "not of the time") for i in idx)
        else:
            out.update((i, "not of the time") for i in modern)
            out.update((i, "it was guessing") for i in idx if lines[i].get("sure", 1) < SURE_LINE or _STUCK.search(lines[i]["text"]))
            again = {lines[i]["text"] for i in idx if i in out}
            out.update((i, "it was guessing") for i in idx if lines[i]["text"] in again and i not in out)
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
        self.prompt = paths.get("prompt") or next(iter(MODELS.values()))["prompt"]
        self.proc, self.port = None, None
        self.tokens = []                    # what was read last, piece by piece, with how sure the model was (see certainty)
        self.share = 1.0                    # of the time it may work (see paced)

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
                if os.name == "nt" and self.paths.get("layers", "0") != "0":
                    _low_graphics_priority(self.proc)          # now: it is put back to normal when the chip is first opened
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
                    {"type": "text", "text": self.prompt}]}],
                "temperature": 0, "max_tokens": int(max_tokens), "repeat_penalty": 1.15, "repeat_last_n": 64, "stream": True,
                "logprobs": True, "top_logprobs": 1}
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        text, checked, end, self.tokens = "", 0, time.time() + timeout, []
        with paced(self.proc, self.share), urllib.request.urlopen(req, timeout=timeout) as r:      # closing it stops the model
            for line in r:
                if not line.startswith(b"data:") or line.strip() == b"data: [DONE]":
                    continue
                d = json.loads(line[5:])
                if "error" in d:
                    raise RuntimeError(str(d["error"])[:200])
                answer = (d.get("choices") or [{}])[0]
                text += (answer.get("delta") or {}).get("content") or ""
                self.tokens += [(t.get("token", ""), t.get("logprob", 0.0)) for t in (answer.get("logprobs") or {}).get("content") or []]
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
    keeps the chunks already read. ask() is for an area you drew on the photo: it goes first, needs only can_ask(), and is read
    also when the deep read is switched off. Each finished page goes to on_result(prefix, n, result) on the worker thread:
      {"engine", "v", "chunks": [{"band", "text", "seconds"}], "lines": [{"text", "box", "chunk", "sure"}], "seconds"}
    on_state(text) reports problems (not installed, crashed) for the activity list.
    """
    RESTARTS = 3
    REST = 120                              # seconds with nothing to read before the model (about 2 GB of memory) is put away

    def __init__(self, cfg, on_result, can_run=lambda: True, on_state=lambda text: None, server_cls=Server, can_ask=lambda: True):
        self.cfg, self.on_result, self.can_run, self.on_state, self.can_ask = cfg, on_result, can_run, on_state, can_ask
        self.asked_at = 0                   # when an area was last asked for: the model is kept ready for the next one
        self.server_cls = server_cls
        self.jobs = OrderedDict()           # (prefix, n) -> job dict
        self.lock = threading.Condition()
        self.server = None
        self.current = None                 # (prefix, n) being read
        self.focus = None                   # the piece that is open: its pages go before any other piece's
        self.broken, self.restarts = "", 0
        self.stopping = False
        self.away_until = 0                 # see make_room
        self.held = {}                      # (piece, page): a page part-way through when the deep read was paused (see hold)
        self.using = ""                     # what the running server reads with (see setup_for)
        self.model = model_for(cfg)         # the one of MODELS it has
        self.no_graphics = False            # the graphics chip did not work: the processor is used until PageTurner is restarted
        self.speed = expected(cfg, setup_for(cfg))       # actual / usual time per area, learnt as it goes (time estimates)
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
        share = graphics_share(self.cfg) if self._on_graphics() else 1.0
        return self.speed / share * sum(usual_seconds(b, job["line_h"]) for i, b in enumerate(job["chunks"]) if i not in done)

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
        return sorted(self.jobs, key=lambda k: (not self._asks(self.jobs[k]), k[0] != self.focus))      # stable: otherwise as queued

    @staticmethod
    def _asks(job):
        """The areas of a page that were asked for and are not read yet."""
        return job.get("asked", set()) - {d["i"] for d in job["done"]}

    def _may(self, job):
        """Whether an area of this page can be read just now (call with the lock held)."""
        if self.broken or time.time() < self.away_until:
            return False
        return bool(self._asks(job)) and self.can_ask() and engine_paths(self.cfg) is not None or self.enabled and self.can_run()

    def _next_area(self, job):
        """Which of a page's areas is next: those asked for first. None: they are all read, or have to wait."""
        done, asks = {d["i"] for d in job["done"]}, self._asks(job)
        if asks:
            return min(asks) if self.can_ask() else None
        return next((i for i in range(len(job["chunks"])) if i not in done), None) if self.enabled and self.can_run() else None

    def ask(self, prefix, n, path, ocr, band, adjust=None):
        """Read an area you drew on the photo (upright page coordinates) as soon as possible. Its text is added to the page's deep read."""
        with self.lock:
            job = self.jobs.get((prefix, n))
            if job is None:
                job = self.jobs[(prefix, n)] = {
                    "prefix": prefix, "n": n, "path": str(path), "rot": ocr.get("rotation", "none"), "adjust": adjust, "chunks": [],
                    "done": [], "asked": set(), "drawn": set(), "t0": time.time(), "line_h": line_height(ocr), "extra": True}
            for b in asked_bands(band, ocr):
                job["asked"].add(len(job["chunks"]))
                job["drawn"].add(len(job["chunks"]))
                job["chunks"].append(b)
            self.asked_at = time.time()
            self.lock.notify_all()

    def asked(self, prefix, n):
        """The areas drawn on a page that are not read yet (upright page coordinates)."""
        with self.lock:
            job = self.jobs.get((prefix, n))
            return [job["chunks"][i] for i in sorted(self._asks(job) & job["drawn"])] if job else []

    def waiting(self, prefix, n):
        with self.lock:
            j = self.jobs.get((prefix, n))
            return None if j is None else (len(j["chunks"]) - len(j["done"]))

    def submit(self, prefix, n, path, ocr, adjust=None, first=False, must=(), extra=False, anyway=False):
        """Queue a page. must: boxes always read (lines with a possible match). extra: read only those, and add the
        result to the page's earlier deep read (result["extra"] is True) instead of replacing it. anyway: also when the deep
        read is switched off."""
        chunks = plan_chunks(ocr, float(self.cfg.get("deep_read_conf", POOR_CONF)), must=must, poor_lines=not extra)
        if not chunks:
            self.on_result(prefix, n, {"engine": MODELS[self.model]["engine"], "v": VERSION, "chunks": [], "lines": [], "seconds": 0.0,
                                       "rotation": ocr.get("rotation", "none"), "extra": extra})
            return 0
        job = {"prefix": prefix, "n": n, "path": str(path), "rot": ocr.get("rotation", "none"), "adjust": adjust,
               "chunks": chunks, "done": [], "asked": set(range(len(chunks))) if anyway else set(), "drawn": set(), "t0": time.time(), "line_h": line_height(ocr), "extra": extra}
        with self.lock:
            kept = self.held.pop((prefix, n), None)
            if kept and all(kept[k] == job[k] for k in ("path", "rot", "adjust", "chunks", "extra")):
                job["done"] = kept["done"]                  # what was read before the pause is not read again
            old = self.jobs.get((prefix, n))
            for i in sorted(self._asks(old) & old["drawn"]) if old else ():               # what you asked for is still wanted
                job["asked"].add(len(job["chunks"]))
                job["drawn"].add(len(job["chunks"]))
                job["chunks"].append(old["chunks"][i])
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

    def hurried(self, prefix, n):
        """Whether all that is left of a queued page is read straight away."""
        with self.lock:
            job = self.jobs.get((prefix, n))
            return bool(job) and len(self._asks(job)) == len(job["chunks"]) - len(job["done"])

    def hurry(self, prefix, n):
        """Read a queued page straight away, as areas you ask for are: first, without waiting for the fast reader, and also
        with the deep read off. Returns False if it is not queued."""
        with self.lock:
            job = self.jobs.get((prefix, n))
            if job is None:
                return False
            job["asked"] = set(range(len(job["chunks"])))
            self.jobs.move_to_end((prefix, n), last=False)
            self.asked_at = time.time()
            self.lock.notify_all()
            return True

    def cancel(self, prefix, n):
        with self.lock:
            self.jobs.pop((prefix, n), None)
            self.held.pop((prefix, n), None)

    def cancel_piece(self, prefix):
        with self.lock:
            for k in [k for k in self.jobs if k[0] == prefix]:
                del self.jobs[k]
            for k in [k for k in self.held if k[0] == prefix]:
                del self.held[k]

    def cancel_all(self):
        with self.lock:
            self.jobs.clear()
            self.held.clear()

    def hold(self):
        """Paused: empty the queue, but keep what has been read of a page part-way through, for when it is queued again.
        Areas you asked for stay in the queue, as they are read all the same."""
        with self.lock:
            for k, job in list(self.jobs.items()):
                if not self._asks(job):
                    if job["done"]:
                        self.held[k] = job
                    del self.jobs[k]

    def make_room(self):
        """Something else needs the memory: put the model away, and leave it so for a minute. A page being read goes on after that."""
        with self.lock:
            self.away_until = time.time() + 60
            self.lock.notify_all()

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
                away = time.time() < self.away_until
                key = self._order()[0] if self.jobs else None
                if key and self._may(self.jobs[key]):
                    self.current = key
                    return self.jobs[key]
                unasked = time.time() - self.asked_at > self.REST
                rest = self.server and (away or unasked and (not self.enabled or not self.jobs and time.time() - since > self.REST))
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
        self.using, self.speed, self.model = setup, expected(self.cfg, setup), setup.split(":")[0]
        log = Path(self.cfg.get("base_dir", ".")) / "_deep" / "server.log"
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
        except Exception:
            log = None
        paths = engine_paths(self.cfg)
        paths = {**paths, "prompt": MODELS[self.model]["prompt"]}
        if self._on_graphics():
            paths = {**paths, "server": graphics_server(self.cfg), "layers": "99"}      # all of the model on the graphics chip
        self.server = self.server_cls(paths, int(self.cfg.get("deep_read_threads") or default_threads()), log)
        try:
            self.server.start()
            return True
        except Exception as e:
            self._failed(f"could not start ({e})")
            return False

    def _on_graphics(self):
        return self.using.endswith(":" + GRAPHICS)

    def _failed(self, why):
        if self._on_graphics():              # not a reason to give up: the processor can do it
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
                with self.lock:
                    self.current = None          # it is not being read: it waits
                continue
            key = (job["prefix"], job["n"])
            try:
                img = imread(job["path"])
                if img is None:
                    raise FileNotFoundError(job["path"])
                img = adj.apply(img, job["adjust"])
            except Exception:
                self.cancel(*key)                # photo gone (discarded / retaken): nothing to read
                with self.lock:
                    self.current = None
                continue
            while True:
                with self.lock:
                    if self.stopping or self.jobs.get(key) is not job:
                        break                    # cancelled, or the page was submitted again
                    if time.time() < self.away_until or self._order()[0] != key:
                        break                    # another page is now first (moved up, or the open piece has one)
                    i = self._next_area(job)
                    if i is None:
                        break                    # finished; or the fast reader has work: let it go first, resume later
                    band, asked = job["chunks"][i], i in job["asked"]
                share = self.server.share = graphics_share(self.cfg) if self._on_graphics() else 1.0
                t = time.time()
                try:
                    text = self.server.read(chunk_image(img, job["rot"], band, job["line_h"]),
                                            max_tokens=token_budget(band, job["line_h"]))
                except Exception as e:
                    if not self.server.alive():
                        self._failed(f"the reader stopped ({type(e).__name__})")
                        break
                    text = ""                     # one bad chunk: skip it, keep going
                took = time.time() - t
                if text:
                    ratio = pace(took * share / usual_seconds(band, job["line_h"]))
                    self.speed = 0.8 * self.speed + 0.2 * ratio
                    self.cfg["deep_read_speeds"] = {**learnt(self.cfg), self.using: round(self.speed, 2)}       # saved with the other settings
                job["done"].append({"i": i, "band": band, "text": text, "seconds": round(took, 1),
                                    "tokens": list(getattr(self.server, "tokens", ())) if text else []})
                if asked:
                    self.asked_at = time.time()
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
            good = _good_lines(d["text"])
            opening, sure = certainty(d["tokens"]) if d.get("tokens") else (None, [])
            for (i, _t), l in zip(good, chunk_lines(d["band"], [t for _i, t in good], job["rot"])):
                lines.append({**l, "chunk": len(chunks), **({"sure": round(sure[i], 2)} if i < len(sure) else {})})
            chunks.append({"band": d["band"], **({"asked": True} if d["i"] in job["drawn"] else {}), "text": "\n".join(t for _i, t in good), "seconds": d["seconds"],
                           **({"sure": round(opening, 2)} if opening is not None else {})})
        return {"engine": MODELS[self.model]["engine"], "v": VERSION, "chunks": chunks, "lines": lines, "rotation": job["rot"],
                "seconds": round(sum(c["seconds"] for c in chunks), 1), "extra": job["extra"]}
