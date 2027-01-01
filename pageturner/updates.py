"""Is there a newer PageTurner? GitHub is asked at most once a day, and told nothing but that somebody asks. Home then says so in one line. Nothing is
downloaded or installed by itself: the line opens the page to download it from."""
import http.client
import json
import re
import urllib.request

ASK = "https://api.github.com/repos/wyuill/pageturner/releases/latest"          # the last real release: no drafts, no trial versions
PAGE = "https://github.com/wyuill/pageturner/releases/latest"


def number(version):
    """ "v0.10.2" -> (0, 10, 2), or None if it is not a version."""
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)", str(version or "").strip())
    if not m:
        return None
    parts = [int(k) for k in m[1].split(".")]
    while parts and not parts[-1]:               # 0.3 is 0.3.0
        parts.pop()
    return tuple(parts)


def newer(version, than):
    a, b = number(version), number(than)
    return a is not None and b is not None and a > b


def latest(timeout=10):
    """The version of the last release, e.g. "0.4.0". Raises OSError or ValueError if it cannot be found out, e.g. without the internet."""
    req = urllib.request.Request(ASK, headers={"User-Agent": "PageTurner-updates", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            found = json.loads(r.read(1_000_000))
    except http.client.HTTPException as e:                    # the answer broke off: not an OSError by itself
        raise OSError(f"no answer from GitHub ({e!r})") from e
    tag = found.get("tag_name") if isinstance(found, dict) else None
    if number(tag) is None:
        raise ValueError(f"not a version: {tag!r}")
    return tag.strip().lstrip("v")
