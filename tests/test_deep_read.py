"""Deep read: which parts are read again, and the background reader's queue (with a stand-in for llama-server)."""
import threading
import time

import numpy as np
import pytest

from pageturner import deep_read as dr
from pageturner import results
from pageturner import wordlist
from pageturner.ocr import _unrotate


@pytest.mark.parametrize("rot", ["none", "cw", "ccw", "180"])
def test_to_upright_undoes_unrotate(rot):
    b = [0.1, 0.2, 0.4, 0.3]
    assert np.allclose(dr.to_upright(_unrotate(*b, rot), rot), b)


def line(y, conf, x0=0.1, x1=0.6, h=0.03, text="some words"):
    return {"text": text, "conf": conf, "box": [x0, y, x1, y + h]}


def test_chunks_cover_poor_lines_as_wide_as_the_writing_and_skip_good_pages():
    good = {"rotation": "none", "lines": [line(0.1 * i, 0.97) for i in range(1, 9)], "unread": []}
    assert dr.plan_chunks(good) == []
    ocr = {"rotation": "none", "lines": [line(0.1, 0.97), line(0.3, 0.6), line(0.34, 0.7), line(0.34, 0.97, x0=0.65, x1=0.8), line(0.7, 0.95)],
           "unread": [[0.2, 0.8, 0.5, 0.83]]}
    ch = dr.plan_chunks(ocr)
    assert len(ch) == 2                                   # the two neighbouring poor lines share a band
    assert ch[0][0] == 0.08 and ch[0][2] == 0.82          # a form's label goes with its entry, but not the desk beside the page
    assert ch[1][0] == 0.18 and ch[1][2] == 0.52
    assert ch[0][1] < 0.3 and ch[0][3] > 0.37 and ch[1][1] < 0.8 and ch[1][3] > 0.83


def test_chunks_ignore_a_spiral_binding_and_specks():
    lines = [line(0.1 * i, 0.97) for i in range(1, 9)]
    unread = [[0.9, 0.05, 0.93, 0.95],                    # tall narrow: a spiral or margin, not writing
              [0.5, 0.5, 0.502, 0.502]]                   # a speck
    assert dr.plan_chunks({"rotation": "none", "lines": lines, "unread": unread}) == []


def test_many_poor_areas_are_merged_down_to_the_cap():
    lines = [line(0.03 + 0.09 * i, 0.5) for i in range(11)]
    assert len(dr.plan_chunks({"rotation": "none", "lines": lines, "unread": []}, max_chunks=4)) == 4


def test_areas_are_cut_between_lines_not_through_them():
    lines = [line(0.2 + 0.035 * i, 0.4 if i in (4, 5) else 0.97) for i in range(12)]          # close together: the margin reaches the neighbours
    (_x0, y0, _x1, y1), = dr.plan_chunks({"rotation": "none", "lines": lines, "unread": []})
    boxes = [l["box"] for l in lines]
    assert not any(b[1] < y < b[3] for b in boxes for y in (y0 + 1e-4, y1 - 1e-4))
    assert y0 <= boxes[4][1] and y1 >= boxes[5][3] and y1 - y0 < 0.09
    assert dr.between_lines(0.4, 0.5, [], 0.03) == (0.4, 0.5)
    tight = [[0, 0.1, 1, 0.14], [0, 0.13, 1, 0.17], [0, 0.16, 1, 0.2]]                        # overlapping: its own line is whole
    assert dr.between_lines(0.14, 0.16, tight, 0.04) == (0.13, 0.17)


def test_text_lines_drop_fences_blanks_and_runaway_repeats():
    assert dr.text_lines("```\nA\n\nB\nB\nB\nB\n```") == ["A", "B", "B"]
    assert dr.text_lines("y 5 7 " + "5 " * 40 + "\nI was born") == ["I was born"]


def test_bands_stay_small_even_when_poor_lines_run_down_the_page():
    lines = [line(0.05 + 0.035 * i, 0.5) for i in range(25)]
    ch = dr.plan_chunks({"rotation": "none", "lines": lines, "unread": []})
    assert all(c[3] - c[1] <= dr.MAX_BAND + 2 * 0.6 * 0.03 + 1e-6 for c in ch)       # cap plus the edge padding
    assert dr.token_budget([0, 0.1, 1, 0.14], 0.03) < dr.token_budget([0, 0.1, 1, 0.3], 0.03) <= 600


class FakeServer:
    """Answers each chunk with a line naming the chunk's height, after a short delay."""
    started = 0

    def __init__(self, paths, threads, log_path=None):
        self.up = False

    def alive(self):
        return self.up

    def start(self):
        FakeServer.started += 1
        self.up = True

    def read(self, img, max_tokens=600):
        time.sleep(0.05)
        return f"John Henry SMITH\nrow {img.shape[0]}"

    def stop(self):
        self.up = False


def poor_page():
    return {"rotation": "none", "lines": [line(0.2, 0.6), line(0.6, 0.6)], "unread": []}


def wait_for(cond, t=5):
    end = time.time() + t
    while time.time() < end and not cond():
        time.sleep(0.02)
    return cond()


def test_reader_waits_for_the_fast_reader_then_reads_every_chunk(engine, tmp_path):
    got, busy = [], threading.Event()
    busy.set()
    r = dr.DeepReader({"base_dir": str(tmp_path)}, lambda *a: got.append(a), can_run=lambda: not busy.is_set(),
                      server_cls=FakeServer)
    try:
        assert r.submit("P", 1, engine, poor_page()) == 2
        time.sleep(0.3)
        assert not got and r.pending() == 2               # the fast reader is busy: nothing read yet
        busy.clear()
        r.wake()
        assert wait_for(lambda: got)
        prefix, n, res = got[0]
        assert (prefix, n) == ("P", 1) and len(res["chunks"]) == 2 and r.pending() == 0
        assert [l["chunk"] for l in res["lines"]] == [0, 0, 1, 1]
        assert all(0 <= v <= 1 for l in res["lines"] for v in l["box"])
    finally:
        r.stop()


def test_a_page_with_nothing_hard_is_finished_at_once(engine, tmp_path):
    got = []
    r = dr.DeepReader({"base_dir": str(tmp_path)}, lambda *a: got.append(a), server_cls=FakeServer)
    try:
        assert r.submit("P", 2, engine, {"rotation": "none", "lines": [line(0.2, 0.99)], "unread": []}) == 0
        assert got and got[0][2]["chunks"] == []
    finally:
        r.stop()


def test_cancelled_pages_are_not_reported(engine, tmp_path):
    got = []
    r = dr.DeepReader({"base_dir": str(tmp_path)}, lambda *a: got.append(a), can_run=lambda: False, server_cls=FakeServer)
    try:
        r.submit("P", 1, engine, poor_page())
        r.cancel("P", 1)
        assert r.pending() == 0 and r.waiting("P", 1) is None
    finally:
        r.stop()


def test_queue_position_and_fast_track(engine, tmp_path):
    got, busy = [], threading.Event()
    busy.set()
    r = dr.DeepReader({"base_dir": str(tmp_path)}, lambda *a: got.append(a), can_run=lambda: not busy.is_set(),
                      server_cls=FakeServer)
    try:
        for n in (1, 2, 3):
            r.submit("P", n, engine, poor_page())
        first = r.position("P", 1)
        assert first.pop("seconds") > 0 and first == {"index": 0, "ahead": 0, "left": 2, "total": 2, "now": False}
        assert r.position("P", 3)["index"] == 2 and r.position("P", 3)["ahead"] == 4
        assert r.position("P", 9) is None and not r.prioritise("P", 9)
        assert r.prioritise("P", 3)
        assert r.position("P", 3)["index"] == 0 and r.position("P", 1)["index"] == 1
        busy.clear()
        r.wake()
        assert wait_for(lambda: len(got) == 3)
        assert [g[1] for g in got] == [3, 1, 2]             # the fast-tracked page came out first
    finally:
        r.stop()


def test_results_keep_the_deep_read_apart_and_spot_new_finds(tmp_path):
    hub = results.Results({"base_dir": str(tmp_path)})
    csv = tmp_path / "words.csv"
    csv.write_text("term,group,strength,needs_context,variants (use | between),source,note\nHartley,surname,HIT,no,,,\n",
                   encoding="utf-8")
    hub.terms = wordlist.load_word_list(str(csv))[0]
    ocr = {"rotation": "none", "lines": [{"text": "Surnans", "conf": 0.81, "box": [0, 0.2, 1, 0.25]}],
           "unread": [], "rv": 2}
    hub.add("P", 1, tmp_path / "P_0001.jpg", ocr)
    assert hub.get("P", 1)["match"]["status"] == "NONE"
    deep = {"engine": "glm-ocr", "v": 1, "chunks": [{"band": [0, 0.15, 1, 0.3], "text": "Surname HARTLEY", "seconds": 1}],
            "lines": [{"text": "Surname HARTLEY", "box": [0, 0.15, 1, 0.3], "chunk": 0}], "rotation": "none"}
    pg = hub.add_deep("P", 1, deep)
    assert results.new_deep_terms(pg) == ["Hartley"]
    hits = results.all_hits(pg)
    assert hits[-1]["deep"] and results.hit_line(pg, hits[-1])["text"] == "Surname HARTLEY"
    # saved and loaded again; reading the page again throws the old deep read away
    again = results.Results({"base_dir": str(tmp_path)})
    again.terms = hub.terms
    again.load_saved()
    assert again.get("P", 1)["deep"]["lines"][0]["text"] == "Surname HARTLEY"
    hub.add("P", 1, tmp_path / "P_0001.jpg", ocr)
    assert "deep" not in hub.get("P", 1) and not (tmp_path / "_deep" / "P" / "P_0001.json").exists()


def test_a_reader_that_cannot_start_gives_up_and_its_page_is_not_being_read(tmp_path, monkeypatch):
    class Bad:
        def __init__(self, *a):
            pass

        def alive(self):
            return False

        def start(self):
            raise RuntimeError("no memory")

        def stop(self):
            pass

    real = time.sleep
    monkeypatch.setattr(dr, "engine_paths", lambda cfg: {"server": "x", "model": "x", "mmproj": "x"})
    monkeypatch.setattr(dr.time, "sleep", lambda s: real(min(s, 0.01)))
    reader = dr.DeepReader({"base_dir": str(tmp_path)}, lambda *a: None, server_cls=Bad)
    try:
        reader.submit("P", 1, "x.jpg", {"lines": [{"text": "a", "conf": 0.3, "box": [0.1, 0.1, 0.9, 0.13]}]})
        end = time.time() + 10
        while (not reader.broken or reader.current) and time.time() < end:
            real(0.02)
        assert "no memory" in reader.broken
        assert reader.position("P", 1)["now"] is False
    finally:
        reader.stop()


def test_the_hard_parts_of_all_pieces_are_counted_from_the_start(window, monkeypatch):
    app, ctl, win = window
    ctl.cfg["deep_read_other"] = True
    monkeypatch.setattr(ctl, "deep_state", lambda: "")
    poor = lambda *ys: {"rotation": "none", "rv": 2, "readable": .5, "unread": [], "engine": "rapidocr",
                        "lines": [{"text": "xx", "box": [.1, y, .9, y + .03], "conf": .1} for y in ys] + [{"text": "good words", "box": [.1, .02, .9, .05], "conf": .99}]}
    for n, ys in ((1, (.2, .6)), (2, (.2, .5, .8)), (3, ())):
        ctl.hub.add("OTHER", n, f"OTHER_{n:04d}.jpg", poor(*ys))

    def says():
        return next(w for w in ctl.work_list() if w["key"] == "deep")["text"]
    assert ctl.deep_elsewhere()[0] == 5 and "5 hard parts to go" in says()
    ctl.deep_tried.add(("OTHER", 1))                                      # handed over: now it is counted by the reader
    monkeypatch.setattr(ctl.deep, "pending", lambda prefix=None: 2 if prefix is None else 0)
    assert ctl.deep_elsewhere()[0] == 3 and "5 hard parts to go" in says()
    monkeypatch.setattr(ctl.deep, "pending", lambda prefix=None: 1 if prefix is None else 0)
    assert "4 hard parts to go" in says()
    clock = iter(range(1000))
    ctl._parts_known.clear()
    monkeypatch.setattr("pageturner.ui.control.deep.time.time", lambda: next(clock))
    assert ctl.deep_elsewhere() is None and "counting the hard parts" in says()        # not a number that goes up
