"""The status banner shown on the phone too, over the camera app, by Tasker.

PageTurner sends an Android broadcast over adb each time the banner changes:
    am broadcast -a net.pageturner.STATUS -p net.dinglisch.android.taskerm
        --es pt_text "Page 12 saved - turn the page" --es pt_bg "#FF00703C" --es pt_fg "#FFFFFFFF" --es pt_hide 0
A Tasker profile (Event > Intent Received, that action) shows a Scene with the text on that colour; pt_hide 1
removes it. See the help (Phone banner) for setting it up in Tasker.

Sending runs on its own thread and only ever sends the newest state, so a slow phone never holds up the app."""
import shlex, threading

ACTION = "net.pageturner.STATUS"
# the phone's own colours (the same in either look, strong enough to see across the desk):
# blue = ready / waiting, white = taking the photo, green = turn the page, amber = check, red = problem
COLOURS = {"idle": ("#1d70b8", "#ffffff"), "info": ("#1d70b8", "#ffffff"), "taking": ("#ffffff", "#0b0c0c"),
           "ok": ("#00703c", "#ffffff"), "check": ("#f47738", "#0b0c0c"), "problem": ("#d4351c", "#ffffff")}
TASKER = "net.dinglisch.android.taskerm"


def argb(colour):
    """'#00703c' -> '#FF00703C' (Tasker colours are #AARRGGBB)."""
    c = (colour or "#000000").lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return "#" + ("FF" + c if len(c) == 6 else c).upper()


def phone_text(text):
    """Plain text for the phone: no symbols that might not survive the trip through adb, one line, not too long."""
    t = (text or "").replace("\u2014", "-").replace("\u2013", "-").replace("\u2026", "...").replace("\u00b7", "-")
    t = " ".join(t.split())
    return t if len(t) <= 80 else t[:77] + "..."


def broadcast_command(text, bg, fg, hide=False, action=ACTION, package=TASKER):
    """The shell command (one string, quoted for the phone's shell) that sends one update."""
    args = ["am", "broadcast", "-a", action]
    if package:
        args += ["-p", package]
    args += ["--es", "pt_text", phone_text(text), "--es", "pt_bg", argb(bg), "--es", "pt_fg", argb(fg),
             "--es", "pt_hide", "1" if hide else "0"]
    return " ".join(shlex.quote(a) for a in args)


class PhoneBanner:
    def __init__(self, phone, cfg, on_error=None):
        self.phone, self.cfg, self.on_error = phone, cfg, on_error
        self.last, self.want = None, None
        self.cv = threading.Condition()
        self.stopping = False
        self.failed = False
        threading.Thread(target=self._run, daemon=True).start()

    def enabled(self):
        return bool(self.cfg.get("phone_banner", False))

    def show(self, text, bg, fg):
        self._set((phone_text(text), argb(bg), argb(fg), False))

    def hide(self):
        self._set(("", "#FF000000", "#FFFFFFFF", True))

    def _set(self, state):
        with self.cv:
            if state != self.last:
                self.want = state
                self.cv.notify()

    def stop(self, hide=True):
        """On closing: take the banner off the phone (quickly, without waiting on the thread)."""
        with self.cv:
            self.stopping = True
            self.cv.notify()
        if hide and self.last is not None and not self.last[3]:
            self._send(("", "#FF000000", "#FFFFFFFF", True), timeout=3)

    def _run(self):
        while True:
            with self.cv:
                while self.want is None and not self.stopping:
                    self.cv.wait()
                if self.stopping:
                    return
                state, self.want = self.want, None
            self._send(state)

    def _send(self, state, timeout=5):
        text, bg, fg, hide = state
        try:
            self.phone.adb("shell", broadcast_command(text, bg, fg, hide, self.cfg.get("phone_banner_action", ACTION),
                                                      self.cfg.get("phone_banner_package", TASKER)), timeout=timeout)
            self.last, self.failed = state, False
        except Exception as e:                   # phone unplugged etc.: try again with the next change
            if not self.failed and self.on_error:
                self.on_error(f"Phone banner: could not reach the phone ({e})")
            self.failed = True
