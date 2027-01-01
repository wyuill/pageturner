"""Talking to the phone over adb: screen grabs, shutter, copying photos."""
import os, re, shutil, subprocess, time
from pathlib import Path

import cv2
import numpy as np

from pageturner.image_checks import imread, imwrite

# ---------------------------------------------------------------- phone (adb)
class PhoneError(Exception):
    pass


def adb_places():
    """Where adb.exe usually ends up: the Android SDK, an unzipped platform-tools download, next to the app."""
    home, local = Path.home(), Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    exact = [local / "Android" / "Sdk" / "platform-tools", Path("C:/platform-tools"), Path("C:/Android/platform-tools"),
             local / "PageTurner" / "platform-tools",                  # phone_tool.py
             home / "platform-tools", Path(__file__).resolve().parents[1] / "platform-tools"]
    for p in exact:
        yield p / "adb.exe"
    for top in (home / "Downloads", home / "Desktop", home / "OneDrive" / "Desktop", home / "Documents"):
        # an unzipped download: Downloads/platform-tools/adb.exe or Downloads/platform-tools-latest-windows/platform-tools/adb.exe
        for pattern in ("platform-tools*/adb.exe", "platform-tools*/platform-tools/adb.exe"):
            try:
                yield from sorted(top.glob(pattern), key=lambda f: -f.stat().st_mtime)
            except OSError:
                pass


def find_adb(setting="adb"):
    """The adb program to use: the setting if it works (a full path, or a name on the PATH), otherwise the first
    adb.exe found in the usual places. None if there is none."""
    setting = (setting or "adb").strip().strip('"')
    if Path(setting).is_file():
        return setting
    on_path = shutil.which(setting)
    if on_path:
        return on_path
    return next((str(f) for f in adb_places() if f.is_file()), None)


class Phone:
    def __init__(self, cfg):
        self.cfg = cfg
        self._adb, self._adb_for = None, None
        self.no_adb = False                                    # it was looked for and is not there
        self.seen = "none"                                     # what connected() found, see there

    def adb_exe(self):
        setting = self.cfg.get("adb_path", "adb")
        if self._adb is None or self._adb_for != setting:      # look again if the setting was changed
            self._adb, self._adb_for = find_adb(setting), setting
        self.no_adb = not self._adb
        if not self._adb:
            raise PhoneError("adb not found: press Download under Ready to start?, or set where adb.exe is in Settings, Phone and camera")
        return self._adb

    def adb(self, *args, timeout=20):
        cmd = [self.adb_exe()] + (["-s", self.cfg["serial"]] if self.cfg["serial"] else []) + list(args)
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=timeout,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except FileNotFoundError:
            self._adb = None                                    # moved or deleted: look again next time
            raise PhoneError("adb not found: install Android platform-tools, or set where adb.exe is in Settings, Phone and camera")
        except subprocess.TimeoutExpired:
            raise PhoneError("adb timed out")
        if r.returncode:
            said = (r.stderr or r.stdout).decode(errors="replace").strip()[:200] or "adb failed"
            if "more than one" in said:
                said = "more than one phone is connected: unplug the others, or say which to use in Settings (Phone serial)"
            raise PhoneError(said)
        return r.stdout

    def screen(self):
        img = cv2.imdecode(np.frombuffer(self.adb("exec-out", "screencap", "-p"), np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise PhoneError("could not read the phone screen")
        return img

    def stay_awake(self):
        """Keep the screen on while plugged in; remember the old setting so it can be restored."""
        if getattr(self, "_stayon_prev", None) is None:
            try:
                was = self.adb("shell", "settings", "get", "global", "stay_on_while_plugged_in", timeout=5).decode().strip()
            except PhoneError:
                was = ""
            self._stayon_prev = was if was.isdigit() else "0"           # "null": it was never set
        self.adb("shell", "svc", "power", "stayon", "usb")

    def restore_stay_awake(self):
        prev = getattr(self, "_stayon_prev", None)
        if prev is not None:
            try:
                self.adb("shell", "settings", "put", "global", "stay_on_while_plugged_in", prev, timeout=5)
            except PhoneError:
                pass

    def launch_camera(self):
        self.stay_awake()
        if self.cfg.get("camera_app") == "pixel":
            self.adb("shell", "monkey", "-p", "com.google.android.GoogleCamera", "-c", "android.intent.category.LAUNCHER", "1")
        else:
            self.adb("shell", "monkey", "-p", "net.sourceforge.opencamera", "-c", "android.intent.category.LAUNCHER", "1")

    def list_photos(self):
        out = self.adb("shell", "ls", "-1", self.cfg["camera_dir"]).decode(errors="replace")
        return {
            l.strip() for l in out.splitlines()
            if l.strip().lower().endswith((".jpg", ".jpeg")) and not l.strip().startswith(".")
        }

    def foreground(self):
        for line in self.adb("shell", "dumpsys", "window", timeout=30).decode(errors="replace").splitlines():
            if "mCurrentFocus" in line:
                return line.strip()
        return ""

    def shoot_and_wait(self, known):
        """Fire the shutter, wait until a new photo has finished writing, return its name.

        The folder is listed right before the shutter fires, so photos that were already on the phone are
        never mistaken for the new one (even if `known` is empty because the phone was connected late)."""
        for i in range(3):
            try:
                known.update(self.list_photos())
                break
            except PhoneError as e:                       # without the list an older photo could be taken for the new one
                if i == 2:
                    raise PhoneError(f"the phone did not say which photos it has ({e})")
                time.sleep(0.3)
        if self.cfg["shutter"] == "tap":
            x, y = self.cfg["shutter_tap"]
            self.adb("shell", "input", "tap", str(x), str(y))
        else:
            self.adb("shell", "input", "keyevent", str(self.cfg["shutter_key"]))
        t0, last = time.time(), None
        while time.time() - t0 < self.cfg["photo_timeout"]:
            time.sleep(0.3)
            try:
                new = self.list_photos() - known
                if not new:
                    continue
                name = sorted(new)[-1]
                size = int(self.adb("shell", "stat", "-c", "%s", f"{self.cfg['camera_dir']}/{name}").strip() or 0)
            except (PhoneError, ValueError):
                continue                                  # file still being renamed/written: look again
            if size > 0 and size == last:
                known.update(new)
                return name
            last = size
        raise PhoneError("no new photo appeared on the phone: the shutter did not fire")

    def connected(self):
        """Whether the phone is there and has allowed USB debugging: the one chosen in Settings, if one is. In seen it says more: "ready",
        "unauthorized" (it asks whether to allow this computer), "offline" (it does not answer), "other" (only another phone is there) or "none"
        (no phone, a cable that only charges, or USB debugging is off: these cannot be told apart)."""
        self.seen = "none"
        try:
            rows = [l.split() for l in self.adb("devices", timeout=5).decode(errors="replace").splitlines()[1:]]
        except PhoneError:
            return False
        wanted = (self.cfg.get("serial") or "").strip()
        there = [r for r in rows if len(r) >= 2]
        said = [r[1] for r in there if wanted in ("", r[0])]
        self.seen = "ready" if "device" in said else "unauthorized" if "unauthorized" in said else "offline" if said else "other" if there else "none"
        return self.seen == "ready"

    def camera_in_front(self):
        fg = self.foreground().lower()
        if self.cfg.get("camera_app") == "pixel":
            return "camera" in fg
        return "opencamera" in fg

    def pull(self, name, dest):
        """Copy a photo from the phone. Raises PhoneError unless all of it has arrived: some camera apps write a photo twice, and half
        of one can still be opened."""
        there = f"{self.cfg['camera_dir']}/{name}"
        self.adb("pull", there, str(dest), timeout=90)
        try:
            size = int(self.adb("shell", "stat", "-c", "%s", there).strip() or 0)
        except ValueError:
            return                                        # this phone does not say
        have = Path(dest).stat().st_size if Path(dest).exists() else 0
        if have != size or not size:
            raise PhoneError(f"only {have} of {size} bytes were copied")

    def device_stats(self):
        """Return (battery_pct, temp_c, free_gb) over adb, or None on error."""
        try:
            bat_out = self.adb("shell", "dumpsys", "battery", timeout=5).decode(errors="replace")
            lvl = re.search(r"level:\s*(\d+)", bat_out)
            tmp = re.search(r"temperature:\s*(\d+)", bat_out)
            df_out = self.adb("shell", "df", "-k", self.cfg["camera_dir"], timeout=5).decode(errors="replace").splitlines()
            free_gb = None
            if len(df_out) >= 2:
                parts = df_out[-1].split()
                if len(parts) >= 4 and parts[3].isdigit():
                    free_gb = round(int(parts[3]) / (1024 * 1024), 1)
            pct = int(lvl.group(1)) if lvl else None
            tc = round(int(tmp.group(1)) / 10.0, 1) if tmp else None
            return pct, tc, free_gb
        except Exception:
            return None


# ---------------------------------------------------------------- demo / test phone
class FakePhone:
    """Stands in for a phone: shows example photos as the 'screen' and 'takes' them as photos.

    Used by `python app.py --demo` and the tests. Each shot advances to the next example image."""

    def __init__(self, cfg, images):
        self.cfg, self.images, self.i, self.shots = cfg, [str(p) for p in images], 0, {}
        self._screen_cache = {}
        self.turn_every = 5.0           # seconds between simulated page turns
        self.hold = lambda: False       # set by the app: True while capture is stopped or paused
        self._changed = time.time()

    def adb(self, *args, timeout=20):
        if args and args[0] == "devices":
            return b"List of devices attached\nDEMO\tdevice\n"
        return b""

    def connected(self):
        return True

    def camera_in_front(self):
        return True

    def foreground(self):
        return "mCurrentFocus=Window{demo com.google.android.GoogleCamera}"

    def _current(self):
        return self.images[self.i % len(self.images)] if self.images else None

    def screen(self):
        """A tall phone-shaped screenshot: black bars above and below a 4:3 picture of the current photo."""
        if self.hold():
            self._changed = time.time()
        elif time.time() - self._changed > self.turn_every:
            self.next_page()
        path = self._current()
        if path is None:
            raise PhoneError("no demo images")
        if path not in self._screen_cache:
            img = imread(path)
            if img is None:
                raise PhoneError(f"cannot read {path}")
            W = 540
            if img.shape[0] < img.shape[1]:
                img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
            pic = cv2.resize(img, (W, W * 4 // 3), interpolation=cv2.INTER_AREA)
            scr = np.zeros((1200, W, 3), np.uint8)
            y0 = 150
            scr[y0:y0 + pic.shape[0]] = pic
            cv2.circle(scr, (W // 2, 1110), 40, (230, 230, 230), -1)      # a shutter button
            self._screen_cache[path] = scr
        time.sleep(0.05)
        return self._screen_cache[path].copy()

    def stay_awake(self):
        pass

    def restore_stay_awake(self):
        pass

    def launch_camera(self):
        pass

    def list_photos(self):
        return set(self.shots)

    def shoot_and_wait(self, known):
        path = self._current()
        if path is None:
            raise PhoneError("no demo images")
        time.sleep(0.4)
        name = f"DEMO_{len(self.shots) + 1:05d}.jpg"
        self.shots[name] = path
        known.add(name)
        return name

    def next_page(self):
        """Demo helper: 'turn the page' to the next example image."""
        self.i += 1
        self._changed = time.time()

    def pull(self, name, dest):
        img = imread(self.shots[name]) if name in self.shots else None
        if img is None:
            raise PhoneError("demo image unreadable")
        if img.shape[0] < img.shape[1]:                  # match the portrait 'screen'
            img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        imwrite(dest, img, [cv2.IMWRITE_JPEG_QUALITY, 92])

    def device_stats(self):
        return 84, 31.5, 42.0
