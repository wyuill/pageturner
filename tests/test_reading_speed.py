"""Less work for the readers: pages turned the likely way first, a stuck deep read stopped, its model put away when idle."""
import json
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import cv2
import numpy as np
import pytest

from pageturner import deep_read as dr
from pageturner import ocr
from test_deep_read import FakeServer, poor_page, wait_for


# ---------------------------------------------------------------- which way up
def sheet(tmp_path, up):
    """A page with a black corner: top left when it is the right way up. up: the turn that puts it right."""
    img = np.full((600, 400, 3), 255, np.uint8)
    img[:60, :60] = 0
    back = {"none": None, "cw": cv2.ROTATE_90_COUNTERCLOCKWISE, "ccw": cv2.ROTATE_90_CLOCKWISE, "180": cv2.ROTATE_180}[up]
    p = tmp_path / f"{up}.png"
    cv2.imwrite(str(p), img if back is None else cv2.rotate(img, back))
    return str(p)


def reader(calls, conf=0.95):
    """Reads well the right way up, badly upside down, and in tall lines when sideways."""
    def run(img):
        calls.append(img.shape[:2])
        h, w = img.shape[:2]
        dark = [img[y, x].mean() < 128 for y, x in ((20, 20), (20, w - 20), (h - 20, w - 20), (h - 20, 20))].index(True)
        c = (conf, conf, 0.6, conf)[dark]
        out = []
        for i in range(5):
            a, b = 50 + 60 * i, 80 + 60 * i
            box = (a, 50, b, 350) if dark in (1, 3) else (50, a, 350, b)
            out.append((np.array([[box[0], box[1]], [box[2], box[1]], [box[2], box[3]], [box[0], box[3]]], float), f"some words {i}", c))
        return out
    return run


OPTS = {"max_side": 1800, "retry_below": 0}


@pytest.mark.parametrize("up", ["cw", "ccw", "180"])
def test_a_page_turned_like_the_last_one_is_read_once(tmp_path, up):
    p, first, again = sheet(tmp_path, up), [], []
    a = ocr.run_ocr(p, reader(first), OPTS)
    b = ocr.run_ocr(p, reader(again), {**OPTS, "likely": up})
    assert a["rotation"] == b["rotation"] == up and a["lines"] == b["lines"]
    assert len(again) == 1 < len(first)


@pytest.mark.parametrize("up", ["none", "cw", "ccw", "180"])
@pytest.mark.parametrize("likely", [None, "none", "cw", "ccw", "180"])
@pytest.mark.parametrize("conf", [0.95, 0.76])                    # 0.76: too poor to be sure of, so every way is tried
def test_a_wrong_guess_changes_nothing(tmp_path, up, likely, conf):
    calls = []
    r = ocr.run_ocr(sheet(tmp_path, up), reader(calls, conf), {**OPTS, "likely": likely, "rot_180_conf": 0.7})
    assert r["rotation"] == up and len(calls) <= 4


def test_the_reader_remembers_the_last_pages_direction_but_not_the_live_pictures(monkeypatch):
    asked, used, turns = [], [], iter(["ccw", "cw", "ccw", "none"])

    def fake(path, run, opts, rated=True):
        asked.append(opts["likely"])
        return {"rotation": next(turns)}
    monkeypatch.setattr(ocr, "_lower_priority", lambda: None)
    monkeypatch.setattr(ocr, "_load_rapid", lambda threads: used.append(threads))
    monkeypatch.setattr(ocr, "run_ocr", fake)
    jobs, out = queue.Queue(), queue.Queue()
    for i, token in enumerate([("P", 1, "a"), ("__live__", 0, "b"), ("P", 2, "c"), ("P", 3, "d")]):
        jobs.put(((i, token), "x", "rapidocr", {"threads": 2} if i == 3 else {}))
    jobs.put(None)
    ocr.ocr_process_main(jobs, out)
    assert asked == [None, None, "ccw", "ccw"] and all(out.get()[2] is None for _ in range(4))
    assert used == [0, 2]                              # loaded again only when it may use another number of threads
    cv2.setNumThreads(-1)


# ---------------------------------------------------------------- a stuck deep read
def test_stuck_text_is_noticed_and_ordinary_lists_are_not():
    line = "C-5692, War Diaries with D.C. RUS - 747-\n"
    text = "INTELLIGENCE SUMMARY\n" + line * 3
    assert text[:dr.stuck(text)] in ("INTELLIGENCE SUMMARY\n" + line, "INTELLIGENCE SUMMARY\n" + line[:-1])
    block = "80d\n50d\nFermo Favier\n7 Feb 44.\nD. R. PETERSON, D.P.\n"
    assert dr.stuck("THURSDAY\n" + block * 3) and not dr.stuck("THURSDAY\n" + block * 2)
    assert dr.stuck("x " + "5 " * 70)
    assert not dr.stuck("Nil\n" * 12) and not dr.stuck("") and not dr.stuck("\n".join(f"Pte. Smith {i}" for i in range(40)))


class Endless(BaseHTTPRequestHandler):
    wrote = 0

    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert asked["stream"] is True
        self.send_response(200)
        self.end_headers()
        try:
            for i in range(5000):
                word = "Heading\n" if i == 0 else ("the same line again", " and again\n")[i % 2]
                self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": {"content": word}}]}).encode() + b"\n\n")
                self.wfile.flush()
                Endless.wrote = i
                time.sleep(0.002)
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            pass                                                 # the reader hung up

    def log_message(self, *a):
        pass


def test_reading_stops_when_the_model_is_stuck():
    web = HTTPServer(("127.0.0.1", 0), Endless)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    try:
        s = dr.Server({}, 1)
        s.port = web.server_port
        text = s.read(np.full((40, 40, 3), 255, np.uint8))
        assert text.startswith("Heading\n") and len(text) < 60
        time.sleep(0.2)
        assert Endless.wrote < 400
    finally:
        web.shutdown()


# ---------------------------------------------------------------- memory and time estimates
def test_the_model_is_put_away_when_idle_and_comes_back(engine, tmp_path, monkeypatch):
    monkeypatch.setattr(dr.DeepReader, "REST", 0.1)
    got, cfg = [], {"base_dir": str(tmp_path), "deep_read_threads": 2, "deep_read_speeds": {"glm:1": 3.0, "glm:2": 2.0}}
    r = dr.DeepReader(cfg, lambda *a: got.append(a), server_cls=FakeServer)
    try:
        assert r.speed == 2.0                                    # as learnt last time
        r.submit("P", 1, engine, poor_page())
        assert wait_for(lambda: len(got) == 1)
        assert wait_for(lambda: r.server is None, 6)
        before = FakeServer.started
        r.submit("P", 1, engine, poor_page())
        assert wait_for(lambda: len(got) == 2) and FakeServer.started == before + 1
        assert cfg["deep_read_speeds"] == {"glm:1": 3.0, "glm:2": round(r.speed, 2)} and r.speed < 2.0
        cfg["deep_read_threads"] = 1                             # the setting is changed: used, and timed, from the next page
        r.submit("P", 1, engine, poor_page())
        assert wait_for(lambda: len(got) == 3) and FakeServer.started == before + 2
        assert r.using == "glm:1" and cfg["deep_read_speeds"]["glm:1"] < 3.0
        assert dr.measured(cfg).startswith("GLM-OCR: 1 thread about ") and ", 2 threads about " in dr.measured(cfg)
    finally:
        r.stop()


class Chip(FakeServer):
    """A graphics chip that fails to start, or to read."""
    fail, used = "", []

    def __init__(self, paths, threads, log_path=None):
        super().__init__(paths, threads, log_path)
        self.chip = paths.get("layers") == "99"
        Chip.used.append("chip" if self.chip else "processor")

    def start(self):
        if self.chip and Chip.fail == "start":
            raise RuntimeError("no driver")
        super().start()

    def read(self, img, max_tokens=600):
        if self.chip and Chip.fail == "read":
            self.up = False
            raise ConnectionResetError
        return super().read(img, max_tokens)


@pytest.mark.parametrize("fail", ["", "start", "read"])
def test_the_graphics_chip_is_used_if_chosen_and_the_processor_if_it_fails(engine, tmp_path, monkeypatch, fail):
    monkeypatch.setattr(dr, "graphics_server", lambda cfg: "chip.exe")
    Chip.fail, Chip.used = fail, []
    got, said = [], []
    cfg = {"base_dir": str(tmp_path), "deep_read_graphics": True, "deep_read_threads": 2, "deep_read_speeds": {"2": 1.5}}
    r = dr.DeepReader(cfg, lambda *a: got.append(a), on_state=said.append, server_cls=Chip)
    try:
        r.submit("P", 1, engine, poor_page())
        assert wait_for(lambda: got) and len(got[0][2]["chunks"]) == 2
        assert Chip.used == (["chip", "processor"] if fail else ["chip"])
        assert r.restarts == 0 and not r.broken and len(said) == bool(fail)
        assert ("glm:graphics" in cfg["deep_read_speeds"]) == (not fail)
    finally:
        r.stop()


def test_without_the_download_the_processor_is_used(tmp_path):
    cfg = {"deep_read_dir": str(tmp_path), "deep_read_graphics": True, "deep_read_threads": 3}
    assert dr.setup_for(cfg) == "glm:3"
    (tmp_path / "llama-graphics").mkdir()
    (tmp_path / "llama-graphics" / dr.SERVER[1]).write_text("")
    assert dr.setup_for(cfg) == "glm:graphics" and dr.setup_for({**cfg, "deep_read_graphics": False}) == "glm:3"


def have(folder, model):
    for sub, name in (dr.SERVER, *dr.MODELS[model]["files"].values()):
        (folder / sub).mkdir(exist_ok=True)
        (folder / sub / name).write_text("")


def test_the_other_model_reads_until_the_chosen_one_is_there(tmp_path):
    cfg = {"deep_read_dir": str(tmp_path)}
    assert dr.engine_paths(cfg) is None and dr.model_for(cfg) == "glm"
    have(tmp_path, "qwen")
    assert dr.model_for(cfg) == "qwen" and dr.engine_paths(cfg)["model"].name.startswith("Qwen")
    have(tmp_path, "glm")
    assert dr.model_for(cfg) == "glm" and dr.model_for({**cfg, "deep_read_model": "qwen"}) == "qwen"
    assert dr.model_for({**cfg, "deep_read_model": "gone"}) == "glm"


def test_the_time_of_a_new_model_is_worked_out_from_the_other():
    cfg = {"deep_read_speeds": {"3": 0.6, "graphics": 0.4, "rubbish": 1, "other:3": 1}}          # as saved when there was one model
    assert dr.learnt(cfg) == {"qwen:3": 0.6, "qwen:graphics": 0.4}
    assert dr.expected(cfg, "glm:3") == pytest.approx(0.3) and dr.expected(cfg, "qwen:3") == 0.6
    assert dr.expected(cfg, "glm:4") == 0.5 and dr.expected({}, "qwen:2") == 1


def test_the_model_can_be_changed_while_reading(engine, tmp_path, monkeypatch):
    used = []

    class Told(FakeServer):
        def __init__(self, paths, threads, log_path=None):
            super().__init__(paths, threads, log_path)
            used.append(paths["prompt"])
    monkeypatch.setattr(dr, "model_for", dr.chosen_model)
    got, cfg = [], {"base_dir": str(tmp_path)}
    r = dr.DeepReader(cfg, lambda *a: got.append(a), server_cls=Told)
    try:
        for i, m in enumerate(("glm", "qwen")):
            cfg["deep_read_model"] = m
            r.submit("P", 1, engine, poor_page())
            assert wait_for(lambda: len(got) == i + 1)
        assert [g[2]["engine"] for g in got] == ["glm-ocr", "qwen3-vl-2b"] and used == [dr.MODELS[m]["prompt"] for m in ("glm", "qwen")]
    finally:
        r.stop()


@pytest.mark.parametrize("chip, whole", [(True, True), (False, True), (True, False)])
def test_the_graphics_download_is_checked_before_it_is_used(tmp_path, monkeypatch, chip, whole):
    import hashlib
    import io
    import zipfile
    from pageturner import language_models as lm
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr(dr.SERVER[1], "program")
    data = data.getvalue()

    class Reply(io.BytesIO):
        headers = {"Content-Length": str(len(data))}
    monkeypatch.setattr(lm.urllib.request, "urlopen", lambda *_a, **_k: Reply(data))
    monkeypatch.setattr(lm, "GRAPHICS_SHA", hashlib.sha256(data if whole else b"other").hexdigest())
    monkeypatch.setattr(lm, "_has_graphics", lambda server: chip)
    cfg = {"deep_read_dir": str(tmp_path)}
    if chip and whole:
        lm.install_graphics(cfg)
        assert dr.graphics_server(cfg)
    else:
        with pytest.raises(OSError):
            lm.install_graphics(cfg)
        assert dr.graphics_server(cfg) is None
    assert [p.name for p in tmp_path.iterdir()] == (["llama-graphics"] if chip and whole else [])


def test_turning_the_deep_read_off_frees_the_memory_at_once(engine, tmp_path):
    got, cfg = [], {"base_dir": str(tmp_path)}
    r = dr.DeepReader(cfg, lambda *a: got.append(a), server_cls=FakeServer)
    try:
        r.submit("P", 1, engine, poor_page())
        assert wait_for(lambda: got) and r.server is not None
        cfg["deep_read"] = False
        r.wake()
        assert wait_for(lambda: r.server is None, 4)
    finally:
        r.stop()
