"""Things that once went wrong quietly: each must now be survived, and said."""
import hashlib
import os
import sys
import threading
from pathlib import Path

import pytest

from pageturner import backup
from pageturner import dates
from pageturner import deep_read as dr
from pageturner import leaving_check as lc
from pageturner import pages
from pageturner import search


# ---------------------------------------------------------------- search
def test_search_never_stops_on_odd_words():
    for q in ("-", "'", "h", "wh", "123", "\u00df", "(", "a-b", "\u2019s", "w", "gh", "\u6771"):
        search.Query(q).find("The Whole company, 123 men: a-b (part) Weiß's " + q)


def test_every_word_must_be_there():
    assert search.score_line("Smith Bari", "Capt Smith went to Bari")[0] >= 90
    assert search.score_line("Smith Bari", "Capt Smith went to Rome")[0] == 0
    assert search.score_line("Capt Smith", "Capt Smith went")[0] == 100 > search.score_line("Smith Capt", "Capt Smith went")[0]


def test_other_spellings_are_found_but_not_when_exact():
    assert search.score_line("Smith", "Lt Smyth")[0] and not search.score_line("Smith", "Lt Smyth", fuzzy=False)[0]


@pytest.mark.parametrize("text, found", [
    ("On the 5th of June 1944", [(1944, 6, 5)]), ("30 Apr/1 May 44", [(1944, 4, 30), (1944, 5, 1)]),
    ("31 Dec 44/1 Jan 45", [(1944, 12, 31), (1945, 1, 1)]), ("28th of May to 3rd of June 1944", [(1944, 5, 28), (1944, 6, 3)]),
    ("no date here", [])])
def test_dates_written_out(text, found):
    got = [dates.span(k) for k, _a, _b in dates.find_dates(text)]
    assert [dates.date.fromordinal(a).timetuple()[:3] for a, b in got] == found and all(a == b for a, b in got)


# ---------------------------------------------------------------- a page's record
def locked(monkeypatch, times):
    """The next `times` reads of a file fail, as when a sync program holds it."""
    real, left = Path.read_text, [times]

    def read(self, *a, **k):
        if self.suffix == ".json" and left[0]:
            left[0] -= 1
            raise PermissionError("in use")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", read)
    monkeypatch.setattr(pages.time, "sleep", lambda _s: None)


def test_a_record_in_use_is_waited_for_and_never_overwritten(tmp_path, monkeypatch):
    pages.save_meta(tmp_path, "P", 1, {"uid": "u1", "rotation": "cw"})
    locked(monkeypatch, 2)
    assert pages.update_meta(tmp_path, "P", 1, approved=True) == {"uid": "u1", "rotation": "cw", "approved": True}
    locked(monkeypatch, 99)
    with pytest.raises(OSError, match="cannot be read"):
        pages.update_meta(tmp_path, "P", 1, approved=False)
    assert pages.load_meta(tmp_path, "P", 1) == {}
    monkeypatch.undo()
    assert pages.load_meta(tmp_path, "P", 1) == {"uid": "u1", "rotation": "cw", "approved": True}


def test_a_page_whose_record_is_in_use_gets_no_new_identity(tmp_path, monkeypatch):
    from pageturner.notes import page_uid
    pages.save_meta(tmp_path, "P", 1, {"uid": "u1"})
    locked(monkeypatch, 99)
    assert page_uid(tmp_path, "P", 1, True) is None
    monkeypatch.undo()
    assert page_uid(tmp_path, "P", 1, True) == "u1"


def test_a_damaged_record_is_set_aside(tmp_path):
    p = pages.meta_path(tmp_path, "P", 1)
    p.parent.mkdir(parents=True)
    p.write_text("{half")
    assert pages.update_meta(tmp_path, "P", 1, uid="new") == {"uid": "new"}
    kept, = p.parent.glob("*.unreadable-*")
    assert kept.read_text() == "{half"


# ---------------------------------------------------------------- watching, and passing things on
def test_watching_goes_on_after_an_error(cfg, monkeypatch, caplog):
    import queue

    from pageturner.engine import Engine
    from pageturner.phone import FakePhone
    ev = queue.Queue()
    e, tries = Engine(cfg, FakePhone(cfg, []), ev), []

    def watch():
        tries.append(1)
        if len(tries) == 3:
            e.stop = True
            return
        raise RuntimeError("odd picture")
    monkeypatch.setattr(e, "_watch", watch)
    monkeypatch.setattr("pageturner.engine.time.sleep", lambda _s: None)
    e.loop()
    said = [x["text"] for x in ev.queue if x["type"] == "info"]
    assert len(tries) == 3 and len(said) == 1 and "odd picture" in said[0] and "odd picture" in caplog.text


# ---------------------------------------------------------------- the backup
@pytest.fixture
def saved(cfg, tmp_path):
    base = Path(cfg["base_dir"])
    cfg["backup_dir"] = str(tmp_path / "bak")
    (tmp_path / "bak").mkdir()
    for name in ("P/P_0001.jpg", "P/_meta/P_0001.json", "_notes/P.json", "_translations/P/P_0001.json", "_names/_corrections.json"):
        (base / name).parent.mkdir(parents=True, exist_ok=True)
        (base / name).write_text(name)
    return base, tmp_path / "bak"


def test_the_backup_has_your_own_work_and_agrees_with_the_leaving_check(cfg, saved):
    import queue

    from pageturner.engine import Engine
    from pageturner.phone import FakePhone
    base, bak = saved
    e = Engine(cfg, FakePhone(cfg, []), queue.Queue())
    assert len(lc.not_backed_up(base, bak)) == 5 and e.sync_backup() == (5, 0)
    assert lc.not_backed_up(base, bak) == [] and e.sync_backup() == (0, 0)
    f = base / "P" / "_meta" / "P_0001.json"
    was = f.stat()
    f.write_text("p/_meta/P_0001.json")                           # changed, but the same length and time
    os.utime(f, ns=(was.st_atime_ns, was.st_mtime_ns))
    assert e.sync_backup() == (1, 0) and (bak / "P" / "_meta" / "P_0001.json").read_text() == "p/_meta/P_0001.json"


def test_own_work_is_copied_as_it_is_saved(cfg, saved):
    base, bak = saved
    assert backup.copy_soon(cfg, base / "_notes" / "P.json") == "" and (bak / "_notes" / "P.json").exists()
    cfg["backup_dir"] = ""
    assert backup.copy_soon(cfg, base / "_notes" / "P.json") == ""


# ---------------------------------------------------------------- the deep read: what it makes up
def test_certainty_is_that_of_the_start_and_of_each_line():
    import math
    sure, unsure = math.log(0.9), math.log(0.2)
    opening, by_line = dr.certainty([("Bari", sure), (" 6 June\n", sure), ("xx", unsure), (" yy", unsure)])
    assert by_line == pytest.approx([0.9, 0.2]) and 0.2 < opening < 0.9
    assert dr.certainty([]) == (0.0, [0.0])


def area(*texts, sure=None, line_sure=None):
    return {"chunks": [{"band": [0, 0, 1, 0.2], **({} if sure is None else {"sure": sure})}],
            "lines": [{"text": t, "box": [0, 0, 1, 0.1], "chunk": 0, **({} if line_sure is None else {"sure": line_sure[i]})} for i, t in enumerate(texts)]}


@pytest.mark.parametrize("deep, left", [
    (area("Born 1st May", "in Hamburg", sure=0.25), {0, 1}),                                   # guessing from the start
    (area("0900 Conference", "with Smyth", sure=0.9, line_sure=[0.9, 0.2]), {1}),              # of one line
    (area("Visit www.example.com", "All of it"), {0, 1}),                                      # read before certainty was kept
    (area("0900 Conference", "with Smyth", sure=0.9, line_sure=[0.9, 0.9]), set()),
    (area("0900 Conference", "Ref 400000000000000", "Name ..............", sure=0.9, line_sure=[0.9, 0.9, 0.9]), {1}),
    (area("Dated 12.3.45", "File 2008", sure=0.9, line_sure=[0.9, 0.9]), set())])              # a number is not a year
def test_what_is_left_out(deep, left):
    assert set(dr.guesses(deep, {"lines": []})) == left


def test_words_the_fast_reader_saw_too_are_kept():
    deep = area("Headquarters Corps", "Conference", sure=0.3)
    assert dr.guesses(deep, {"lines": [{"text": "Headquarters Corps Conference"}]}) == {}


def test_small_writing_is_sent_big_enough_to_read():
    import numpy as np
    img = np.zeros((3000, 4000, 3), np.uint8)
    ocr = {"lines": [{"text": "x", "box": [0.40, 0.5 + 0.01 * i, 0.70, 0.508 + 0.01 * i], "conf": 0.3} for i in range(4)]}
    (x0, _y0, x1, _y1), = dr.plan_chunks(ocr)
    assert 0.36 < x0 < 0.4 and 0.7 < x1 < 0.74                    # where the writing is, not the whole desk
    out = dr.chunk_image(img, "none", dr.plan_chunks(ocr)[0], dr.line_height(ocr))
    assert out.shape[1] <= dr.WIDEST and 0.008 * 3000 * out.shape[1] / (4000 * (x1 - x0)) >= min(dr.LETTERS, 0.008 * 3000) - 1


# ---------------------------------------------------------------- the PDF's summary
def test_a_long_summary_is_not_cut_off_without_saying_so():
    from pageturner import export_pdf as ep
    one = ep.render_cover(["P", ""] + ["Page 1 [HIT]: Smith"] * 10, "P")
    many = ep.render_cover(["P", ""] + [f"Page {i} [HIT]: Smith" for i in range(1000)], "P")
    assert len(one) == 1 and len(many) == ep.COVER_PAGES


def test_the_summary_has_what_the_deep_read_found(tmp_path):
    from pageturner import export_pdf as ep
    photo = tmp_path / "P_0001.jpg"
    photo.write_bytes(b"x")
    page = {"n": 1, "path": str(photo)}
    line = {"text": "Lt Smith wounded", "box": [0, 0, 1, 0.1], "chunk": 0}
    hit = {"term": "Smith", "strength": "HIT", "line": 0, "a": 3, "b": 8, "box": [0, 0, 1, 1]}
    pg = {"ocr": {"lines": []}, "deep": {"lines": [line], "chunks": []}, "match": {"status": "NONE", "hits": [], "summary": ""},
          "deep_match": {"status": "HIT", "hits": [hit], "summary": "Smith"}}
    text = "\n".join(ep.build_summary("P", [page], {1: pg}))
    assert "Page 1 [HIT]: Smith" in text and "Smith (HIT, deep read: check the photo)" in text
    line["edited"] = True                                         # you have checked and corrected it
    assert "check the photo" not in "\n".join(ep.build_summary("P", [page], {1: pg}))


# ---------------------------------------------------------------- the log
def test_errors_nobody_caught_are_in_the_log(tmp_path, monkeypatch):
    from pageturner import applog
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(sys, "excepthook", lambda *_a: None)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    before = list(applog.log.handlers)
    try:
        assert applog.start("0.0")
        try:
            raise ValueError("in the window")
        except ValueError as e:
            sys.excepthook(type(e), e, e.__traceback__)

        def fail():
            raise ValueError("in the background")
        t = threading.Thread(target=fail)
        t.start()
        t.join()
        text = applog.path().read_text(encoding="utf-8")
        assert "PageTurner 0.0 started" in text and "in the window" in text and "in the background" in text and "Traceback" in text
    finally:
        import faulthandler
        faulthandler.disable()
        for h in [h for h in applog.log.handlers if h not in before]:
            applog.log.removeHandler(h)
            h.close()
        if applog._crash:
            applog._crash.close()
            applog._crash = None


# ---------------------------------------------------------------- downloads
class Reply:
    def __init__(self, data, status=200):
        self.data, self.status, self.headers = data, status, {"Content-Length": str(len(data))}

    def read(self, n=-1):
        out, self.data = self.data[:n], self.data[n:]
        return out

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        pass


@pytest.fixture
def getter(monkeypatch):
    from pageturner import deep_install as g
    g.asked = []

    def serve(data, status=200):
        def opened(req, timeout=0):
            g.asked.append(req.headers.get("Range"))
            return Reply(data, status)
        monkeypatch.setattr(g.urllib.request, "urlopen", opened)
    g.serve = serve
    yield g


def test_a_download_that_is_not_the_published_file_is_deleted(getter, tmp_path):
    good = b"the real program"
    sha = hashlib.sha256(good).hexdigest()
    getter.serve(b"something else!!")
    with pytest.raises(OSError, match="not the file expected"):
        getter.download("http://x/f", tmp_path / "f.zip", sha)
    assert not list(tmp_path.iterdir())
    getter.serve(good)
    getter.download("http://x/f", tmp_path / "f.zip", sha)
    assert (tmp_path / "f.zip").read_bytes() == good


def test_a_download_carries_on_where_it_stopped(getter, tmp_path):
    good = b"the real program"
    (tmp_path / "f.zip.part").write_bytes(good[:6])
    getter.serve(good[6:], 206)
    getter.download("http://x/f", tmp_path / "f.zip", hashlib.sha256(good).hexdigest())
    assert (tmp_path / "f.zip").read_bytes() == good and getter.asked == ["bytes=6-"]


def test_the_other_models_are_checked_too(tmp_path, monkeypatch):
    from pageturner import language_models as lm
    assert set(lm.SHA) == {f"{p}/{Path(f).name}" for p, (_r, _v, files) in lm.MODELS.items() for f in files}
    monkeypatch.setattr(lm.urllib.request, "urlopen", lambda *_a, **_k: Reply(b"abc"))
    with pytest.raises(OSError, match="not the one expected"):
        lm._fetch("http://x", tmp_path / "f", lambda _n: None, "0" * 64)
    assert not list(tmp_path.iterdir())
    lm._fetch("http://x", tmp_path / "f", lambda _n: None, hashlib.sha256(b"abc").hexdigest())
    assert (tmp_path / "f").read_bytes() == b"abc"


# ---------------------------------------------------------------- the file list and translations
def test_file_list(tmp_path):
    import openpyxl

    from pageturner import file_list
    p, wb = tmp_path / "plan.xlsx", openpyxl.Workbook()
    ws = wb.active
    for row in (["Rank", "Reference", "Title"], [2, "ABC 2", "Second"], [1, "ABC 1", None], [None, None, "no reference"], [None, "ABC 3", ""]):
        ws.append(row)
    wb.save(p)
    got = file_list.load_file_list(p)
    assert [(r["rank"], r["ref"], r["title"]) for r in got] == [(1, "ABC 1", ""), (2, "ABC 2", "Second"), (9999, "ABC 3", "")]
    p.unlink()                                                    # it is not kept open
    wb = openpyxl.Workbook()
    wb.save(p)
    with pytest.raises(ValueError, match="Reference"):
        file_list.load_file_list(p)


def test_a_correction_only_asks_for_the_sentences_it_changed(cfg):
    from pageturner import translate as tr
    page = lambda *t: {"file": "P_0001.jpg", "ocr": {"lines": [{"text": x, "box": [0.1, 0.1 + 0.2 * i, 0.9, 0.12 + 0.2 * i], "conf": 1} for i, x in enumerate(t)]}}
    a, b = "Le bataillon est parti.", "Il est arrivé à Bari."
    pg = page(a, b)
    tr.save(cfg, "P", pg, "DeepL", "fr", [[[s, s.upper()] for s in p] for p in tr.segments(pg)])
    assert tr.known(tr.saved(cfg, "P", pg), "DeepL") == {}                        # all there: asking again does it all again
    have = tr.saved(cfg, "P", page(a, "Il est arrivé à Barletta."))
    assert have["left"] == 1 and tr.known(have, "DeepL") == {a: a.upper()}
    assert tr.known(have, "this computer") == {} and tr.known(have, "DeepL", "de") == {}
