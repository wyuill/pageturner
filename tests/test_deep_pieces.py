"""Changing piece: the open piece is deep read first, and other pieces when there is nothing else to do."""
import threading

import pytest

from pageturner import deep_read as dr
from test_deep_read import FakeServer, poor_page, wait_for


def test_the_open_piece_goes_first_and_others_keep_their_place(engine, tmp_path):
    got, busy = [], threading.Event()
    busy.set()
    r = dr.DeepReader({"base_dir": str(tmp_path)}, lambda *a: got.append(a[:2]), can_run=lambda: not busy.is_set(),
                      server_cls=FakeServer)
    try:
        r.submit("OLD", 1, engine, poor_page())
        r.set_focus("NEW")
        r.submit("NEW", 1, engine, poor_page())
        assert r.position("NEW", 1)["index"] == 0 and r.position("OLD", 1)["index"] == 1
        assert r.pending("OLD") == 2 and r.pending() == 4
        busy.clear()
        r.wake()
        assert wait_for(lambda: len(got) == 2)
        assert got == [("NEW", 1), ("OLD", 1)]
    finally:
        r.stop()


def test_controller_hands_over_other_pieces_only_when_idle(cfg, tmp_path, monkeypatch):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from pageturner.phone import FakePhone
    from pageturner.ui.controller import Controller
    monkeypatch.setattr(dr, "engine_paths", lambda cfg: ("x", "y", "z"))
    ctl = Controller(cfg, FakePhone(cfg, []), demo=True)
    try:
        ctl.deep.can_run = lambda: False                # keep jobs queued so they can be counted
        ctl.eng.prefix = "OPEN"
        for piece in ("OPEN", "OTHER"):
            folder = tmp_path / "out" / piece
            folder.mkdir(parents=True)
            (folder / f"{piece}_0001.jpg").write_bytes(b"x")
            ctl.hub.pages[(piece, 1)] = {"prefix": piece, "n": 1, "file": f"{piece}_0001.jpg",
                                         "ocr": {**poor_page(), "rv": 1}, "match": {"hits": []}}
        ctl.deep_other_pieces()
        assert ctl.deep.pending("OTHER") and not ctl.deep.pending("OPEN")    # the open piece is queued elsewhere
        ctl.deep_other_pieces()                                             # busy: nothing more is added
        assert len(ctl.deep.jobs) == 1
        ctl.deep_backlog()                                                  # switching keeps the other job
        assert ("OTHER", 1) in ctl.deep.jobs
        ctl.deep.cancel_all()
        ctl.deep_tried.clear()
        cfg["deep_read_other"] = False
        ctl.deep_other_pieces()
        assert not ctl.deep.jobs
    finally:
        ctl.deep.stop()
    del app


def test_time_estimate_goes_by_area_size():
    small, big = [0, 0.1, 1, 0.13], [0, 0.3, 1, 0.55]
    assert dr.usual_seconds(big, 0.02) > 2 * dr.usual_seconds(small, 0.02)
    r = dr.DeepReader({}, lambda *a: None, can_run=lambda: False)
    try:
        r.jobs[("A", 1)] = {"chunks": [small, big], "done": [], "line_h": 0.02}
        r.jobs[("B", 1)] = {"chunks": [small], "done": [], "line_h": 0.02}
        whole = r.seconds_left("A")
        assert r.position("B", 1)["seconds"] == r.seconds_left()
        r.jobs[("A", 1)]["done"].append({"i": 1})            # the big one is read: much less left
        assert r.seconds_left("A") < whole / 2
        r.speed = 2.0                                        # a computer half as fast
        assert r.seconds_left("A") == 2 * dr.usual_seconds(small, 0.02)
    finally:
        r.stop()


def test_a_find_in_another_piece_opens_that_piece(cfg):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from pageturner.phone import FakePhone
    from pageturner.ui.controller import Controller
    from pageturner.ui.widgets.activity_log import ActivityLog
    ctl = Controller(cfg, FakePhone(cfg, []), demo=True)
    try:
        ctl.eng.prefix = "OPEN"
        hit = {"term": "Smith", "strength": "HIT"}
        ctl.hub.pages[("OTHER", 5)] = {"ocr": {"lines": []}, "match": {"hits": []}, "deep_match": {"hits": [hit]}}
        logged, updated = [], []
        ctl.eng.info = lambda text, level="info": logged.append(text)
        ctl.page_updated.connect(updated.append)
        ctl._on_deep_done({"prefix": "OTHER", "n": 5})
        assert updated == []                                # the open piece's page 5 has not changed
        log, here, other = ActivityLog(), [], []
        log.page_clicked.connect(here.append)
        log.other_page_clicked.connect(lambda p, n: other.append((p, n)))
        log.add(logged[0], "hit")
        log.add("Page 5: saved")
        log._clicked(log.list.item(0))
        assert (here, other) == ([], [("OTHER", 5)])
        log._clicked(log.list.item(1))
        assert here == [5]
    finally:
        ctl.deep.stop()
    del app
