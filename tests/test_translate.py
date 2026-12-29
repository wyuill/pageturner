"""Translation: the language of a page, DeepL (against a stand-in on this computer), what is kept, and the downloads."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from pageturner import language_models as lm
from pageturner import translate as tr


@pytest.mark.parametrize("text, lang", [
    ("The enemy has been seen on the road to the north and it is not known if they will stay", "en"),
    ("Le commandant de la division est arrivé dans la ville avec les troupes qui ont été relevées", "fr"),
    ("Der Kommandeur ist mit den Truppen in die Stadt gekommen und wird auch am Montag nicht abreisen", "de"),
    ("Il comando della divisione non è nella città ma le truppe sono con gli alleati e la popolazione", "it"),
    ("13 CORPS 4471 BARI", ""), ("", "")])
def test_detect(text, lang):
    assert tr.detect(text) == lang


def _lines(*texts):
    return [{"text": t, "box": [0.1, 0.1 + 0.03 * i, 0.9, 0.12 + 0.03 * i], "conf": 0.9} for i, t in enumerate(texts)]


def test_segments_do_not_split_after_abbreviations_or_day_numbers():
    parts = [s for p in tr.segments({"ocr": {"lines": _lines("Am 13. Dezember kam Lt. Smith heute. Er blieb zwei Tage.")}}) for s in p]
    assert parts == ["Am 13. Dezember kam Lt. Smith heute.", "Er blieb zwei Tage."]


@pytest.fixture
def server():
    """Answers as DeepL does, and remembers what it was sent. answer: an HTTP error code to give instead."""
    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            srv.got.append((dict(self.headers), body))
            self.send_response(srv.answer or 200)
            self.end_headers()
            if not srv.answer:
                self.wfile.write(json.dumps({"translations": [{"text": t.upper(), "detected_source_language": "IT"} for t in body["text"]]}).encode())

        def log_message(self, *_a):
            pass
    srv = HTTPServer(("127.0.0.1", 0), H)
    srv.got, srv.answer, srv.url = [], 0, f"http://127.0.0.1:{srv.server_port}/v2/translate"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def test_deepl_sends_only_the_text_fifty_at_a_time(server):
    texts = [f"frase {i}" for i in range(120)]
    assert tr.deepl(texts, "k:fx", server.url) == ([t.upper() for t in texts], "it")
    assert [len(b["text"]) for _h, b in server.got] == [50, 50, 20]
    assert all(set(b) == {"text", "target_lang"} for _h, b in server.got)
    assert server.got[0][0]["Authorization"] == "DeepL-Auth-Key k:fx"


@pytest.mark.parametrize("code, words", [(403, "did not accept the key"), (456, "used up"), (429, "busy"), (500, "500")])
def test_deepl_says_what_went_wrong(server, code, words):
    server.answer = code
    with pytest.raises(tr.DeepLError, match=words):
        tr.deepl(["x"], "k", server.url)


def test_deepl_out_of_reach():
    with pytest.raises(tr.DeepLError, match="could not be reached"):
        tr.deepl(["x"], "k", "http://127.0.0.1:9/")


def test_a_translation_is_kept_until_the_page_is_read_again(cfg):
    pg = {"file": "P_0001.jpg", "ocr": {"lines": _lines("Bonjour.")}}
    assert tr.saved(cfg, "P", pg) is None
    tr.save(cfg, "P", pg, "DeepL", "fr", [[["Bonjour.", "Hello."]]])
    assert tr.saved(cfg, "P", pg)["paragraphs"] == [[["Bonjour.", "Hello."]]]
    assert tr.saved(cfg, "P", {**pg, "ocr": {"lines": _lines("Bonsoir.")}}) is None


@pytest.mark.skipif(os.name != "nt", reason="uses Windows' own encryption")
def test_the_key_is_encrypted_on_disk(tmp_path):
    from pageturner import secret
    assert secret.load("deepl") == ""
    secret.save("deepl", "abc-123:fx")
    assert secret.load("deepl") == "abc-123:fx" and b"abc-123" not in secret._path("deepl").read_bytes()
    secret.save("deepl", "")
    assert secret.load("deepl") == "" and not secret._path("deepl").exists()


def test_only_missing_files_are_downloaded(cfg, monkeypatch):
    asked = []

    def fetch(url, target, progress, sha=None):
        assert sha
        asked.append(target.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"x")
        progress(1)
    monkeypatch.setattr(lm, "_fetch", fetch)
    assert lm.missing(cfg, ["fr", "de"]) == ["fr", "de"]
    lm.install(cfg, ["fr"])
    assert len(asked) == 4 and lm.missing(cfg, ["fr", "de"]) == ["de"]
    (lm.folder(cfg) / "fr" / "config.json").unlink()             # a part that was not finished
    lm.install(cfg, ["fr"])
    assert asked[4:] == ["config.json"]


def test_a_download_that_stops_short_leaves_nothing_behind(tmp_path, monkeypatch):
    import io

    class R(io.BytesIO):
        headers = {"Content-Length": "10"}
    monkeypatch.setattr(lm.urllib.request, "urlopen", lambda *_a, **_k: R(b"half"))
    with pytest.raises(OSError, match="cut short"):
        lm._fetch("http://x", tmp_path / "f", lambda _n: None)
    assert not list(tmp_path.glob("f*"))


def test_agreeing_to_deepl_is_not_shared_with_other_copies():
    from pageturner import settings
    assert "deepl_agreed" not in settings.shareable({**settings.DEFAULTS, "deepl_agreed": True})
