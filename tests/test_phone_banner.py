import shlex
import time

from pageturner import phone_banner as pb


def test_colours_and_text_are_made_safe_for_the_phone():
    assert pb.argb("#00703c") == "#FF00703C" and pb.argb("#fff") == "#FFFFFFFF"
    assert pb.phone_text("Still page 12 \u2014 turn the page\u2026") == "Still page 12 - turn the page..."
    cmd = pb.broadcast_command("Don't touch: it's 5 s", "#505a5f", "white" if False else "#ffffff")
    args = shlex.split(cmd)                     # what the phone's shell will see
    assert args[:6] == ["am", "broadcast", "-a", pb.ACTION, "-p", pb.TASKER]
    assert args[args.index("pt_text") + 1] == "Don't touch: it's 5 s"
    assert args[args.index("pt_bg") + 1] == "#FF505A5F" and args[args.index("pt_hide") + 1] == "0"


class FakePhone:
    def __init__(self):
        self.sent = []

    def adb(self, *args, timeout=20):
        self.sent.append(shlex.split(args[1]))
        time.sleep(0.05)
        return b""


def test_only_changes_are_sent_and_closing_takes_the_banner_off():
    ph = FakePhone()
    b = pb.PhoneBanner(ph, {"phone_banner": True})
    b.show("Turn the page", "#00703c", "#ffffff")
    time.sleep(0.2)
    b.show("Turn the page", "#00703c", "#ffffff")          # the same again: not sent
    time.sleep(0.2)
    b.show("Taking page 3 - hold still", "#505a5f", "#ffffff")
    time.sleep(0.2)
    b.stop()
    texts = [a[a.index("pt_text") + 1] for a in ph.sent]
    hides = [a[a.index("pt_hide") + 1] for a in ph.sent]
    assert texts == ["Turn the page", "Taking page 3 - hold still", ""] and hides == ["0", "0", "1"]
