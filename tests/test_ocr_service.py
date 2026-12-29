"""The reader process is restarted when it dies or hangs, and no page is lost."""
import os
import threading
import time
from pathlib import Path

from pageturner import ocr


def fake_reader(in_q, out_q):
    """Stands in for the real OCR process. Path names say how to misbehave."""
    while True:
        job = in_q.get()
        if job is None:
            break
        token, path, _name, _opts = job
        name = Path(path).name
        if name.startswith("crash"):
            time.sleep(0.3)                     # as in real life: the last page's result has left the process by then
        if name.startswith("crash_always"):
            os._exit(3)
        if name.startswith("crash_once"):
            marker = Path(path + ".seen")
            if not marker.exists():
                marker.write_text("x")
                os._exit(3)
        if name.startswith("hang_once"):
            marker = Path(path + ".seen")
            if not marker.exists():
                marker.write_text("x")
                time.sleep(3600)
        out_q.put((token, {"lines": [], "path": path}, None))


def run(tmp_path, names, timeout=60, cfg=None):
    got, notes, done = {}, [], threading.Event()
    want = {n for n in names if not n.startswith("crash_always")}

    def on_result(token, res, err):
        if token in ("__note__", "__restarted__"):
            notes.append(err)
            return
        got[Path(token[2]).name] = err or "ok"
        if want <= {k for k, v in got.items() if v == "ok"} and all(n in got for n in names):
            done.set()

    svc = ocr.OcrService(cfg or {"ocr_timeout": 300}, on_result, target=fake_reader)
    svc.start()
    for i, n in enumerate(names):
        svc.submit("BOOK", i + 1, tmp_path / n)
    done.wait(timeout)
    svc.stop()
    return got, notes, svc


def test_crash_restarts_and_resends_waiting_pages(tmp_path):
    names = ["a.jpg", "crash_once.jpg", "b.jpg", "c.jpg"]
    got, notes, svc = run(tmp_path, names)
    assert got == {n: "ok" for n in names}, (got, notes)
    assert svc.restarts == 1 and svc.pending == 0
    assert any("restarted" in n for n in notes)


def test_page_that_always_crashes_is_skipped(tmp_path):
    names = ["a.jpg", "crash_always.jpg", "b.jpg"]
    got, notes, svc = run(tmp_path, names)
    assert got["a.jpg"] == "ok" and got["b.jpg"] == "ok", (got, notes)
    assert got["crash_always.jpg"] == ocr.GAVE_UP
    assert svc.pending == 0 and not svc.broken


def test_hung_reader_is_restarted(tmp_path):
    names = ["hang_once.jpg", "a.jpg"]
    got, notes, svc = run(tmp_path, names, cfg={"ocr_timeout": 4})
    assert got == {n: "ok" for n in names}, (got, notes)
    assert any("stopped responding" in n for n in notes)
