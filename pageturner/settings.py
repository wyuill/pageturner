"""Settings, shared constants and small helpers (config file, colours, file-name rules)."""
import json, logging, os, re, sys, threading
from pathlib import Path

from pageturner.pages import numbers, replace_file

VERSION = "0.3.2"
APP_DIR = Path(__file__).resolve().parents[1]
# what PageTurner writes for itself. As a program (tools/build_exe.py) not in its own folder, which a new version replaces
USER_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PageTurner" if getattr(sys, "frozen", False) else APP_DIR
CFG_PATH = USER_DIR / "capture_config.json"     # your own settings, saved as you change them (not shared)
SHARED_PATH = APP_DIR / "config.json"           # shared starting settings; Settings -> Export writes it
# Personal or machine-specific settings: never exported to config.json (it may be committed or shared).
PRIVATE_KEYS = ("base_dir", "backup_dir", "last_prefix", "word_list", "file_list", "adb_path", "serial",
                "deep_read_dir", "viewfinder_rect", "window_geometry", "capture_split", "capture_low", "live_ratio", "deepl_agreed",
                "deep_read_speeds", "deep_read_graphics", "deep_read_share", "ocr_seconds", "timeline_split", "recent", "last_screen", "had_pages", "backup_asked",
                "update_looked", "update_found", "update_skipped", "deep_paused")
DEFAULTS = {
    "adb_path": "adb",
    "serial": "",                                  # only needed with more than one device
    "camera_app": "pixel",
    "camera_dir": "/sdcard/DCIM/OpenCamera",       # Open Camera's save folder on the phone
    "shutter": "keyevent",                         # "keyevent" or "tap"
    "shutter_key": 24,                             # 24 = volume up, 27 = camera key
    "shutter_tap": [540, 2400],        # x, y of the shutter button if shutter = "tap"
    "base_dir": str(Path.home() / "PageTurner/output"),
    "backup_dir": "",
    "last_prefix": "",
    "recent": [],                  # the pieces opened, the last one first (see recent.py)
    "backup_asked": False,         # Home has asked for a backup folder, and the answer was "Not now"
    "look_for_updates": True,      # ask GitHub once a day whether there is a newer version (see updates.py)
    "update_looked": "",           # the day it was last asked,
    "update_found": "",            # the version it named,
    "update_skipped": "",          # and the one for which you pressed "Not now"
    "had_pages": False,            # there have been pages in the save folder: if it is gone, say so (see recent.lost)
    "last_screen": 0,              # where "Carry on" on the Home screen goes: 0 = Take photos, 1 = Check photos, 2 = Explore the text
    "poll_seconds": 0.10,
    "motion_threshold": 8.0,       # mean pixel change that counts as "page moved"
    "still_threshold": 1.5,        # below this the picture counts as still
    "still_seconds": 1.0,          # how long it must stay still before the shutter fires
    "cooldown": 1.5,               # ignore the screen for this long after a shot
    "motion_crop": [0.06, 0.22, 0.06, 0.18],  # left, top, right, bottom fractions of the screen to ignore
    "motion_crop_opencamera": [0.06, 0.22, 0.06, 0.18],
    "motion_crop_pixel": [0.0, 0.07, 0.0, 0.33],
    "min_sharpness": 60.0,         # below this a photo is flagged RETAKE (calibrate on test cards)
    "duplicate_threshold": 0.75,    # below this normalized diff, page is flagged as duplicate (0 = exact)
    "live_same_percent": 60,        # live view: at least this % alike the last page photographed = not turned yet
    "phone_banner": False,          # show the status banner on the phone too (needs Tasker: see Help)
    "wait_for_turn": True,          # auto: hold the shutter (up to 8 s) while the live view shows the same page
    "audio_cues": False,           # off by default for quiet archive reading rooms
    "manual_mode": False,
    "auto_ocr": True,
    "live_ocr": True,              # now and then, read the live picture to check the text will read (when the reader is idle)
    "live_ocr_seconds": 12,
    "highlight": "",               # on page photos: "all" (read, unread, matches), "matches" or "none"
    "show_text_areas": True,       # (0.1) used until "highlight" is chosen
    "suggest_items": True,         # suggest "this looks like a cover: start a new item?"
    "pdf_notes": False,            # number your pins on the PDF's pages and add a page of notes after each
    "archive_name": "",            # starts a copied citation, e.g. "TNA"
    "citation_format": "{archive}, {reference}, {item}, {images}",
    "split_spread": False,         # split each shot into Left (n) and Right (n+1) pages
    "spread_axis": "lr",           # "lr" = Left/Right split, "tb" = Top/Bottom split
    "two_pages": "warn",           # a photo of one page that looks like two: "warn", "auto" (split it) or "off"
    "layout_auto": True,           # with "auto": the Auto button is pressed, not "1 page"
    "spread_overlap": 0.03,        # 3% center gutter overlap so inner margin text isn't clipped
    "photo_timeout": 18,
    "ocr_engine": "rapidocr",      # "rapidocr" (tested) or "windows" (needs: pip install winocr)
    "ocr_max_side": 1800,          # OCR image size in pixels (longest side): smaller is faster, larger reads small print better
    "ocr_rot180_conf": 0.75,       # if upright OCR confidence is below this, test rotating 180 degrees
    "deep_read": True,             # read the hard parts again in the background (see deep_read.py)
    "deep_read_model": "glm",      # what it reads with: "glm" (GLM-OCR) or "qwen" (Qwen3-VL 2B), see deep_read.MODELS
    "deep_read_other": True,       # when the open piece is done, carry on with other pieces
    "deep_leave_out": True,        # leave out what the deep read seems to have made up (see deep_read.guesses)
    "deep_read_graphics": False,   # deep read on the graphics chip (needs a download, see Settings)
    "deep_read_share": 100,        # percent of the time the graphics chip may be kept working (100, 75, 50 or 25)
    "edit_read_seconds": 6,        # a page you turn, crop or brighten is read this long after your last change
    "deep_read_threads": 0,        # processor threads it may use (0 = a quarter of them, 1-4)
    "redo_threads": 0,             # the same for cropping and reading many pages again (0 = three eighths of them)
    "deep_read_conf": 0.85,        # fast-reader lines less sure than this are read again
    "deep_read_dir": "",           # where llama/, glm/ and qwen/ are ("" = %LOCALAPPDATA%/PageTurner/engines)
    "find_names": True,            # find people, places, organisations and dates in the background (see name_index.py)
    "names_place_level": "town",   # Network and Search: how near two places must be to count as one (see places.LEVELS)
    "names_date_size": "month",    # Network: how near two dates must be ("day", "week", "month", "quarter", "year")
    "translate": "manual",         # French and German pages: "manual" (when you ask) or "auto" (by themselves, once they are read)
    "deepl_agreed": False,         # you have been told that DeepL is sent the text of the page
    "word_list": "",
    "file_list": "",
    "check_blur": True,
    "check_framing": True,
    "check_duplicate": True,
    "pause_on_warning": False,     # also pause on amber "check" warnings (red problems use pause_on_problem)
    "pause_on_problem": True,      # stop auto-capture until a red problem is retaken or kept
    "auto_crop": True,             # flatten and crop each photo to the page edges (raw photo kept in _originals)
    "crop_sheet": False,           # crop to the one sheet with the writing on it (needs a download, see sheets.py)
    "straighten": True,            # level the lines of writing once a page has been read
    "crop_margin": 0.015,          # extra border kept around the detected page edge (fraction of page size)
    "check_obstruction": True,     # warn when something (a hand?) covers part of the page
    "wait_for_whole_page": True,   # auto mode: hold the shutter while the live view shows the page cut off
    "viewfinder_rect": None,       # l, t, r, b fractions of the phone screen holding the 4:3 camera picture
    "view_rotation": 0,            # rotate the live view (0/90/180/270) to match how you see the book
    "window_geometry": "",
    "find_similar": True,          # the Find box in Review and the big viewer also finds similar spellings
    "live_ratio": 0,               # shape of the camera picture last time, so the panels start the right size
    "capture_split": [],           # remembered panel sizes on the Capture screen
    "all_pieces_open": False,      # Check photos: the table of all pieces at the bottom
    "capture_low": [],             # the same: how high the photos are, and the buttons with the activity below them
}

# Status colours (engine banner states). The UI maps them to its theme.
IDLE, WAIT, CAPT, SAVED, RETAKE, ERR = "#495057", "#343a40", "#6f42c1", "#0d6efd", "#dc3545", "#b02a37"
HIT_C, MAYBE_C = "#198754", "#ffc107"        # OCR result colours (MAYBE gets dark text)
BACKUP_C = "#fd7e14"                         # backup trouble: orange, never red (the page itself is fine)
LOG_COLS = ["time", "prefix", "number", "file", "phone_file", "verdict", "sharpness", "notes", "backup", "replaced"]


def read_json(path):
    r"""A settings file as a dict, or None if it is missing or unreadable. Hand-edited Windows paths with single
    backslashes ("C:\Users\...", which is not valid JSON) are read as meant."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError:
        return None
    # second try: every backslash is literal, except an already-escaped \\ or \" (so C:\new stays a path)
    fixed = re.sub(r'\\([\\"])|\\', lambda m: m.group(0) if m.group(1) else "\\\\", text)
    for t in (text, fixed):
        try:
            d = json.loads(t)
            return d if isinstance(d, dict) else None
        except ValueError:
            continue
    return None


def load_cfg():
    """Built-in defaults, then the shared config.json, then your own settings (CFG_PATH) on top."""
    cfg = dict(DEFAULTS)
    cfg.update(read_json(SHARED_PATH) or {})
    if CFG_PATH.exists():
        own = read_json(CFG_PATH)
        if own is None:                                 # keep a copy rather than overwrite it with the defaults
            bad = CFG_PATH.with_name(CFG_PATH.name + ".unreadable")
            try:
                os.replace(CFG_PATH, bad)
            except OSError:
                pass
        else:
            cfg.update(own)
    cfg.pop("theme", None)                              # a choice of looks, up to 0.2
    if cfg.get("camera_app") == "pixel":
        if cfg.get("camera_dir") == "/sdcard/DCIM/OpenCamera":
            cfg["camera_dir"] = "/sdcard/DCIM/Camera"
        if cfg.get("motion_crop") == [0.06, 0.22, 0.06, 0.18]:
            cfg["motion_crop"] = list(cfg.get("motion_crop_pixel", [0.0, 0.07, 0.0, 0.33]))
    save_cfg(cfg)
    return cfg


_cfg_lock = threading.Lock()


def _write_json(path, data):
    with _cfg_lock:                                     # write to a temp file, then swap: never a half-written config
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        replace_file(tmp, path)                         # a sync program can hold the file for a moment


def save_cfg(cfg):
    """Save your settings. Returns False if it cannot be done just now: they are used all the same, and saved with the next change."""
    try:
        _write_json(CFG_PATH, cfg)
        return True
    except OSError:
        logging.getLogger("pageturner").exception("saving the settings")
        return False


def redo_threads(cfg):
    """The processor threads that cropping and reading pages again may use."""
    return int(cfg.get("redo_threads") or max(1, (os.cpu_count() or 4) * 3 // 8))


def shareable(cfg):
    """The settings worth sharing: everything except PRIVATE_KEYS and internal (_) keys, in the order of DEFAULTS."""
    keys = list(DEFAULTS) + [k for k in cfg if k not in DEFAULTS]
    return {k: cfg[k] for k in keys if k in cfg and k not in PRIVATE_KEYS and not k.startswith("_")}


def export_cfg(cfg, path=None):
    """Write the shareable settings to config.json (the starting settings for a new install). Returns the path."""
    path = Path(path or SHARED_PATH)
    _write_json(path, shareable(cfg))
    return path


def _plain_name(text):
    """A reference without the characters that a folder's name cannot have."""
    t = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", text.strip())
    return re.sub(r"\s+", "_", t).strip("._")[:80].rstrip(".")          # Windows drops a dot at the end of a folder's name


def safe_prefix(text):
    t = _plain_name(text)
    return re.sub(r"^(con|prn|aux|nul|com\d|lpt\d)(?=$|\.)", r"\1-", t, flags=re.I)  # names of devices, which cannot be folders


def piece_name(base, text):
    """The folder name of a piece. Windows takes "wo_95" and "WO_95" to be the same folder, so if there is one its spelling is used.
    A folder made before a rule for names was added (a piece called "CON.1", say) is still the piece's folder."""
    name, plain = safe_prefix(text), _plain_name(text)
    if not name:
        return ""
    try:
        there = {d.name.lower(): d.name for d in Path(base).iterdir() if d.is_dir()}
    except OSError:
        return name
    return there.get(plain.lower()) or there.get(name.lower()) or name


def next_number(folder, prefix):
    return int(max(numbers(Path(folder).parent, prefix), default=0)) + 1
