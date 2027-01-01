"""0.2: notes, pins, geometry, search hits, the word list, covers, per-piece rules, re-detect and export."""
import csv

import numpy as np
import pytest

from pageturner import covers
from pageturner import geometry
from pageturner import page_detect as pd
from pageturner import search
from pageturner.page_rules import piece_rules
from pageturner.notes import NotesStore, clean_tags, page_uid
from pageturner.pages import load_meta
from test_engine import engine, make_photos, pages, shoot
from pageturner.wordlist import append_term, word_term


def test_notes_round_trip_and_backup(cfg, tmp_path):
    cfg["backup_dir"] = str(tmp_path / "bak")
    s = NotesStore(cfg)
    s.update("P", "u1", 3, note="Mentions HQ", tags=["War Diary", "war diary", "  follow   up "])
    pin = s.add_pin("P", "u1", 3, 10.04, 20)
    s.change_pin("P", "u1", 3, pin, note="signature")
    e = NotesStore(cfg).entry("P", "u1")
    assert e["note"] == "Mentions HQ" and e["tags"] == ["War Diary", "follow up"]
    assert e["pins"] == [{"id": pin, "x": 10.0, "y": 20.0, "note": "signature"}]
    assert (tmp_path / "bak" / "_notes" / "P.json").exists()
    assert "follow up" in s.all_tags() and "nominal roll" in s.all_tags()
    s.delete_pin("P", "u1", 3, pin)
    s.update("P", "u1", 3, note="", tags=[])
    assert "u1" not in s.doc("P")["pages"]          # nothing left: no empty entries


def test_unreadable_notes_file_is_set_aside_not_overwritten(cfg):
    said = []
    s = NotesStore(cfg, on_error=said.append)
    s.path("P").parent.mkdir(parents=True)
    s.path("P").write_text("{broken", encoding="utf-8")
    s.update("P", "u1", 1, note="new")
    aside, = s.path("P").parent.glob("P.json.unreadable*")
    assert aside.read_text(encoding="utf-8") == "{broken"
    assert s.entry("P", "u1")["note"] == "new" and said


def test_discarded_notes_come_back_and_are_not_inherited(cfg):
    s = NotesStore(cfg)
    s.update("P", "old", 2, note="keep me")
    s.start_item("P", "old", "March")
    s.discard("P", "old")
    assert s.entry("P", "old")["note"] == "" and s.items("P") == []
    assert s.entry("P", "new")["note"] == ""
    s.restore("P", "old")
    assert s.entry("P", "old")["note"] == "keep me" and s.items("P")[0]["title"] == "March"


def test_item_ranges_follow_page_order(cfg):
    s = NotesStore(cfg)
    s.start_item("P", "b", "First")
    s.start_item("P", "d", "Second")
    got = s.item_ranges("P", {1: "a", 2: "b", 3: "c", 4: "d", 5: "e"})
    assert [(i["title"], ns) for i, ns in got] == [("First", [2, 3]), ("Second", [4, 5])]


def test_notes_csv(cfg, tmp_path):
    s = NotesStore(cfg)
    s.update("P", "u", 7, note="a, \"quoted\" note", tags=["cover"])
    s.add_pin("P", "u", 7, 1, 2)
    assert s.write_csv(tmp_path / "notes.csv", ["P"], {4: "u"})          # current number wins
    rows = list(csv.reader(open(tmp_path / "notes.csv", encoding="utf-8-sig")))
    assert rows[1] == ["P", "4", "note", "a, \"quoted\" note", "cover", ""] and rows[2][2] == "pin 1"


def test_clean_tags():
    assert clean_tags([" a ", "A", "", "b  c"]) == ["a", "b c"]


@pytest.mark.parametrize("rotation", ["none", "cw", "ccw", "180"])
def test_pin_positions_survive_the_round_trip(rotation):
    src = [[120, 200], [900, 230], [880, 1400], [100, 1380]]
    geom = geometry.make_geom((1000, 1500), src, (780, 1180), box=(0, 0, 780, 600))
    x, y = geometry.to_original(0.3, 0.7, geom, rotation)
    assert geometry.to_page(x, y, geom, rotation) == pytest.approx((0.3, 0.7), abs=1e-6)


def test_geom_of_a_page_saved_by_version_0_1():
    geom = geometry.from_meta({"cropped": False}, (400, 300))
    assert geometry.to_page(200, 150, geom) == pytest.approx((0.5, 0.5), abs=0.01)


def line(text, box=(0.0, 0.1, 1.0, 0.2)):
    return {"text": text, "box": list(box), "conf": 0.9}


def test_find_hits_in_reading_order_with_narrow_boxes():
    hits = search.find_hits("Smith", [("P", 2, {"ocr": [line("Cpl Smith and Smith")]}),
                                      ("P", 1, {"deep": [line("Smyth")], "notes": ["ask about smith"]})])
    assert [(h["n"], h["source"]) for h in hits] == [(1, "deep"), (1, "note"), (2, "ocr"), (2, "ocr")]
    assert hits[1]["box"] is None
    x0, _, x1, _ = hits[2]["box"]
    assert x0 == pytest.approx(4 / 19) and x1 == pytest.approx(9 / 19)
    assert search.find_hits("  ", []) == []


def test_word_term_and_append_keep_the_file_layout(tmp_path):
    assert word_term("Tito") and word_term("") is None
    path = tmp_path / "words.csv"
    path.write_bytes(b"\xef\xbb\xbfterm;group;strength\r\nalpha;one;HIT\r\n")
    assert append_term(path, "Bravo")
    data = path.read_bytes()
    assert data.startswith(b"\xef\xbb\xbfterm;group;strength\r\nalpha;one;HIT\r\n") and data.endswith(b"Bravo;added;HIT\r\n")
    assert not append_term(path, "bravo")


def test_append_keeps_an_excel_cp1252_file(tmp_path):
    path = tmp_path / "words.csv"
    path.write_bytes("term,strength\ncaf\xe9,HIT\n".encode("cp1252"))
    append_term(path, "Zo\xeb")
    assert "caf\xe9" in path.read_bytes().decode("cp1252") and "Zo\xeb".encode("cp1252") in path.read_bytes()


def test_a_diary_cover_is_suggested_and_a_full_page_is_not():
    cover = [line("WAR DIARY", (0.2, 0.2, 0.8, 0.32)), line("March 1945", (0.3, 0.4, 0.7, 0.45)),
             line("2nd Battalion", (0.3, 0.5, 0.7, 0.55))]
    s = covers.suggest(cover)
    assert s and s["title"] == "War Diary, March 1945"
    full = [line("Intelligence Summary patrol reported nothing of note during the night " * 2)] * 12
    assert covers.suggest(full) is None


def test_piece_rules():
    codes = ["cut_left", "edge_top", "covered", "blurry", "uneven", "spread_cut"]
    assert piece_rules(codes, {"loose_sheets": True}) == ["covered", "blurry"]
    assert piece_rules(codes, {"ignore": ["cut", "blurry"]}) == ["edge_top", "covered", "uneven"]
    assert piece_rules(codes, {}) == codes


def found(quad, confident=True, size=(1000, 1400)):
    return pd.PageFind(quad=np.float32(quad), cut=[], edge=[], covered=False, uneven=False, confident=confident,
                       solidity=1.0, area_frac=0.5, size=size)


def test_only_confident_plausible_outlines_are_warped():
    quad = [[100, 100], [900, 110], [890, 1300], [110, 1290]]
    assert pd.source_quad(found(quad))[1] == "warp"
    assert pd.source_quad(found(quad, confident=False))[1] == "box"
    assert pd.source_quad(found(quad), mode="rotate")[1] == "rotate"
    assert pd.source_quad(found(quad), mode="box")[1] == "box"
    assert pd.source_quad(found(quad), mode="off")[1] == "none"
    assert pd.source_quad(found(quad), usual=(0, 0, 200, 200))[1] == "box"          # a big jump from the usual place
    assert pd.plausible(quad)
    assert not pd.plausible([[100, 100], [900, 100], [600, 1300], [400, 1300]])     # extreme keystone


def test_notes_stay_with_the_page_through_retake_discard_and_redetect(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    uid = page_uid(cfg["base_dir"], "BOOK", 1, create=False)
    assert uid
    e.notes.update("BOOK", uid, 1, note="mine")
    e.notes.add_pin("BOOK", uid, 1, 500, 500)

    assert e.redetect_candidates([1]) == [1]
    assert e.redetect([1]) == [1]
    assert load_meta(cfg["base_dir"], "BOOK", 1)["uid"] == uid
    assert e.undo_redetect() == [("BOOK", 1)]
    assert e.notes.entry("BOOK", uid)["note"] == "mine"

    moved = e.discard_page(1)
    assert e.notes.entry("BOOK", uid)["note"] == ""
    assert e.undo_discard(1, moved)
    assert e.notes.entry("BOOK", uid)["note"] == "mine" and load_meta(cfg["base_dir"], "BOOK", 1)["uid"] == uid

    e.discard_page(1)
    shoot(e, 0)                                     # a new page that reuses the number
    new = page_uid(cfg["base_dir"], "BOOK", 1, create=False)
    assert new != uid and e.notes.entry("BOOK", new)["note"] == ""


def test_pins_stay_through_recrop_and_retake(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    shoot(e, 0)
    uid = page_uid(cfg["base_dir"], "BOOK", 1, create=False)
    e.notes.add_pin("BOOK", uid, 1, 500, 600)
    assert e.recrop(1, crop=False)
    e._do_recrop(*e.jobs.get_nowait()[1:])
    assert page_uid(cfg["base_dir"], "BOOK", 1, create=False) == uid
    assert not e.notes.entry("BOOK", uid)["needs_review"]       # same photo: the pins still line up
    assert e.request_retake(1)
    shoot(e, 0)
    entry = e.notes.entry("BOOK", uid)
    assert entry["pins"][0]["x"] == 500 and entry["needs_review"]


def test_loose_sheets_never_pauses(cfg, tmp_path):
    e, ev = engine(cfg, make_photos(tmp_path))
    e.notes.set_setting("BOOK", "loose_sheets", True)
    shoot(e, 1)                                     # the cut-off page
    p = pages(ev)[-1]
    assert p["level"] == "ok" and any(c.startswith("cut_") for c in p["raw_codes"])
    assert not e.paused


def test_pdf_gets_bookmarks_and_a_notes_page(tmp_path):
    pikepdf = pytest.importorskip("pikepdf")
    from PIL import Image

    from pageturner.export_pdf import build_pdf
    photo = tmp_path / "p.jpg"
    Image.new("RGB", (600, 800), "white").save(photo)
    out = tmp_path / "out"
    out.mkdir()
    files = build_pdf([(photo, "none")], Image.new("RGB", (600, 800), "white"), out, "P",
                      extras={1: {"n": 1, "pins": [(0.5, 0.5, "seal")], "note": "hello", "tags": ["cover"]}},
                      bookmarks=[("War Diary", 1)])
    with pikepdf.open(files[0]) as doc:
        assert len(doc.pages) == 3                  # cover, page, notes
        with doc.open_outline() as outline:
            assert [i.title for i in outline.root] == ["War Diary"]
