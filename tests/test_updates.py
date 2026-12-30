"""Whether there is a newer version: asked once a day, said in one line on Home. GitHub is never really asked here."""
import io
import json
import time

import pytest

from pageturner import updates
from pageturner.settings import VERSION


def test_which_version_is_newer():
    assert updates.newer("0.10.0", "0.9.9") and updates.newer("v1.0", "0.3.0") and updates.newer("0.3.1", "0.3")
    assert not updates.newer("0.3.0", "0.3") and not updates.newer("0.2.9", "0.3.0")
    assert not updates.newer("nightly", "0.3.0") and not updates.newer("", "0.3.0") and not updates.newer(None, "0.3.0")


def test_the_answer_is_read(monkeypatch):
    asked = []

    def answer(what):
        monkeypatch.setattr(updates.urllib.request, "urlopen", lambda req, timeout: asked.append(req) or io.BytesIO(json.dumps(what).encode()))
    answer({"tag_name": "v0.9.1", "html_url": "https://example.com"})
    assert updates.latest() == "0.9.1" and asked[0].full_url == updates.ASK and set(asked[0].headers) == {"User-agent", "Accept"}
    for odd in ({"message": "Not Found"}, [], {"tag_name": "<b>new</b>"}):
        answer(odd)
        with pytest.raises(ValueError):
            updates.latest()


def test_home_says_that_there_is_a_newer_version_until_you_say_not_now(window, monkeypatch):
    app, ctl, win = window
    home, asked, says = win.workspaces[3], [], ["99.0"]

    def latest():
        asked.append(1)
        if not says:
            raise OSError("no internet")
        return says[0]
    monkeypatch.setattr(updates, "latest", latest)
    monkeypatch.setattr(ctl, "demo", False)

    def look():
        k, end = len(asked), time.time() + 1
        ctl.look_for_update()
        while time.time() < end and (len(asked) == k or not ctl.cfg.get("update_looked")):
            ctl._pump()
            time.sleep(.01)
        ctl._pump()
    win.show_home()
    ctl.cfg["look_for_updates"] = False
    ctl.look_for_update()
    assert not asked and home.newer.isHidden()
    ctl.cfg["look_for_updates"] = True
    says.clear()                                                               # without the internet: nothing is said, and it is asked again
    look()
    assert asked == [1] and not ctl.cfg.get("update_looked") and home.newer.isHidden()
    says.append("99.0")
    look()
    assert len(asked) == 2 and not home.newer.isHidden() and "99.0" in home.newer_says.text() and VERSION in home.newer_says.text()
    ctl.look_for_update()                                                      # once a day
    assert len(asked) == 2
    home._skip_update()
    assert home.newer.isHidden() and ctl.update() == ""
    ctl.cfg["update_found"] = "99.1"                                           # the one after it is told again
    home._choices()
    assert not home.newer.isHidden()
    ctl.cfg["update_found"] = VERSION                                          # it was installed
    home._choices()
    assert home.newer.isHidden()
