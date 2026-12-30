"""Downloading the deep reader: it says how far it is, and a connection that is lost or nearly stops is made again."""
import hashlib

import pytest

from pageturner import deep_install as g

GOOD = bytes(range(256)) * 40
SHA = hashlib.sha256(GOOD).hexdigest()


class Line:
    """A connection that sends some blocks, then ends as told."""

    def __init__(self, blocks, length, status=200, ends=None):
        self.blocks, self.status, self.headers, self.ends = list(blocks), status, {"Content-Length": str(length)}, ends

    def read1(self, _n):
        if self.blocks:
            return self.blocks.pop(0)
        if self.ends:
            raise self.ends
        return b""

    read = read1

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        pass


@pytest.fixture
def net(monkeypatch):
    asked, replies = [], []

    def opened(req, timeout=0):
        asked.append(req.headers.get("Range"))
        r = replies.pop(0) if len(replies) > 1 else replies[0]
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(g.urllib.request, "urlopen", opened)
    monkeypatch.setattr(g, "WAIT", 0)
    return asked, replies


def test_it_carries_on_by_itself_when_the_connection_is_lost(net, tmp_path):
    asked, replies = net
    replies += [Line([GOOD[:1000]], len(GOOD), ends=TimeoutError("timed out")), OSError("no network"),
                Line([GOOD[1000:3000]], len(GOOD) - 1000, 206), Line([GOOD[3000:]], len(GOOD) - 3000, 206)]
    g.download("http://x/f", tmp_path / "f", SHA)
    assert (tmp_path / "f").read_bytes() == GOOD and asked == [None, "bytes=1000-", "bytes=1000-", "bytes=3000-"]


def test_it_gives_up_when_it_gets_no_further(net, tmp_path):
    asked, replies = net
    replies.append(OSError("no network"))
    with pytest.raises(OSError, match="cut short.*no network"):
        g.download("http://x/f", tmp_path / "f", SHA)
    assert len(asked) == g.TRIES


def test_one_that_has_nearly_stopped_is_made_again(net, tmp_path, monkeypatch):
    asked, replies = net
    clock = iter(range(0, 10_000, 40))
    monkeypatch.setattr(g.time, "monotonic", lambda: next(clock))
    replies += [Line([GOOD[:10], GOOD[10:20], GOOD[20:30]], len(GOOD)), Line([GOOD[20:]], len(GOOD) - 20, 206)]
    g.download("http://x/f", tmp_path / "f", SHA)
    assert asked == [None, "bytes=20-"] and (tmp_path / "f").read_bytes() == GOOD


def test_closing_pageturner_stops_it_at_once(net, tmp_path):
    asked, replies = net
    replies.append(Line([GOOD], len(GOOD)))

    def closed(*_a):
        raise OSError("PageTurner was closed")
    with pytest.raises(OSError, match="was closed"):
        g.download("http://x/f", tmp_path / "f", SHA, closed)
    assert len(asked) == 1


def test_it_says_how_far_it_is(net, tmp_path, monkeypatch):
    monkeypatch.setattr(g.time, "monotonic", lambda: 100.0)          # no speed is shown in the first 2 seconds, however busy the computer is
    big, seen = b"x" * 40_000_000, []
    net[1].append(Line([big], len(big)))
    g.download("http://x/f", tmp_path / "f", hashlib.sha256(big).hexdigest(), lambda *a: seen.append(a), "the model")
    assert seen[0] == ("Downloading the model: 40 of 40 MB", 40, 40)
    assert [s for s in seen if s[0] == "Checking the model"][-1] == ("Checking the model", 40, 40) and len(seen) >= 3
