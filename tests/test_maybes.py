"""Possible (MAYBE) matches: sent to the deep read, and accepted or removed in Review."""
from pageturner import deep_read as dr
from pageturner import results
from pageturner import wordlist
from pageturner.ocr import _unrotate
from pageturner.pages import update_meta


def line(y, conf, text="some words"):
    return {"text": text, "conf": conf, "box": [0.1, y, 0.6, y + 0.03]}


def hub_with(tmp_path, rows):
    hub = results.Results({"base_dir": str(tmp_path)})
    csv = tmp_path / "words.csv"
    csv.write_text("term,group,strength,needs_context,variants (use | between),source,note\n" + rows, encoding="utf-8")
    hub.terms = wordlist.load_word_list(str(csv))[0]
    return hub


def test_a_confidently_read_line_with_a_possible_match_is_still_deep_read():
    ocr = {"rotation": "none", "lines": [line(0.1 * i, 0.97) for i in range(1, 9)], "unread": []}
    assert dr.plan_chunks(ocr) == []
    chunks = dr.plan_chunks(ocr, must=[ocr["lines"][4]["box"]])
    assert len(chunks) == 1 and chunks[0][1] < 0.5 < 0.53 < chunks[0][3]
    deep = {"chunks": [{"band": chunks[0]}]}
    assert dr.covers(deep, ocr["lines"][4]["box"], "none") and not dr.covers(deep, ocr["lines"][0]["box"], "none")


def test_extra_reads_only_the_possible_match_lines():
    ocr = {"rotation": "none", "lines": [line(0.2, 0.5), line(0.7, 0.97)], "unread": [[0.1, 0.4, 0.5, 0.43]]}
    assert len(dr.plan_chunks(ocr)) == 2
    only = dr.plan_chunks(ocr, must=[ocr["lines"][1]["box"]], poor_lines=False)
    assert len(only) == 1 and only[0][1] < 0.7 < only[0][3]


def test_accepting_and_removing_possible_matches(tmp_path):
    hub = hub_with(tmp_path, "Northfield,place,HIT,no,,,\nHartley,surname,HIT,no,,,\n")
    ocr = {"rotation": "none", "rv": 2, "unread": [],
           "lines": [line(0.2, 0.9, "born in Northfeld"), line(0.4, 0.9, "Mr Hartly and")]}
    m = hub.add("P", 1, tmp_path / "P_0001.jpg", ocr)["match"]
    assert m["status"] == "MAYBE" and {h["term"] for h in m["hits"]} == {"Northfield", "Hartley"}
    # accept one, remove the other (the controller saves them in the page's _meta file first)
    update_meta(str(tmp_path), "P", 1, verdicts={"Northfield": "yes", "Hartley": "no"})
    m = hub.set_verdicts("P", 1, {"Northfield": "yes", "Hartley": "no"})["match"]
    assert m["status"] == "HIT" and m["summary"] == "Northfield" and m["removed"] == ["Hartley"]
    assert "accepted by you" in m["hits"][0]["notes"]
    # kept after a restart, and after the text is read again
    (tmp_path / "P" / "P_0001.jpg").write_bytes(b"")
    again = results.Results({"base_dir": str(tmp_path)})
    again.terms = hub.terms
    again.load_saved()
    assert again.get("P", 1)["match"]["summary"] == "Northfield"
    assert again.add("P", 1, tmp_path / "P_0001.jpg", ocr)["match"]["status"] == "HIT"
    # undo
    m = hub.set_verdicts("P", 1, {})["match"]
    assert m["status"] == "MAYBE" and len(m["hits"]) == 2
    # a new photo forgets the decisions
    hub.set_verdicts("P", 1, {"Hartley": "no"})
    hub.discard("P", 1)
    update_meta(str(tmp_path), "P", 1, verdicts=None)
    assert hub.add("P", 1, tmp_path / "P_0001.jpg", ocr)["match"]["status"] == "MAYBE"


def test_an_extra_deep_read_is_added_to_the_earlier_one(tmp_path):
    hub = hub_with(tmp_path, "Hartley,surname,HIT,no,,,\n")
    ocr = {"rotation": "none", "rv": 2, "unread": [], "lines": [line(0.2, 0.5, "xx"), line(0.6, 0.95, "Mr Hartly")]}
    hub.add("P", 1, tmp_path / "P_0001.jpg", ocr)
    first = {"engine": "glm-ocr", "v": 1, "rotation": "none", "seconds": 3.0,
             "chunks": [{"band": [0, 0.15, 1, 0.3], "text": "Age 21", "seconds": 3.0}],
             "lines": [{"text": "Age 21", "box": [0, 0.15, 1, 0.3], "chunk": 0}]}
    hub.add_deep("P", 1, first)
    extra = {"engine": "glm-ocr", "v": 1, "rotation": "none", "seconds": 2.0, "extra": True,
             "chunks": [{"band": [0, 0.55, 1, 0.68], "text": "Mr Hartley", "seconds": 2.0}],
             "lines": [{"text": "Mr Hartley", "box": [0, 0.55, 1, 0.68], "chunk": 0}]}
    pg = hub.add_deep("P", 1, extra)
    assert [c["text"] for c in pg["deep"]["chunks"]] == ["Age 21", "Mr Hartley"]
    assert pg["deep"]["lines"][1]["chunk"] == 1 and pg["deep"]["seconds"] == 5.0 and "extra" not in pg["deep"]
    assert pg["deep_match"]["status"] == "HIT"
    # an empty extra read changes nothing
    pg = hub.add_deep("P", 1, {**extra, "chunks": [], "lines": [], "seconds": 0.0, "extra": True})
    assert len(pg["deep"]["chunks"]) == 2


def test_possible_matches_only_the_deep_read_found_can_be_decided_too(tmp_path):
    from pageturner.ui.widgets.maybe_bar import deep_view, maybe_terms
    hub = hub_with(tmp_path, "Hartley,surname,HIT,no,,,\nEgypt,place,HIT,no,,,\n")
    ocr = {"rotation": "none", "rv": 2, "unread": [], "lines": [line(0.2, 0.5, "xx"), line(0.6, 0.95, "in Egypy")]}
    hub.add("P", 1, tmp_path / "P_0001.jpg", ocr)
    deep = {"engine": "glm-ocr", "v": 1, "rotation": "none", "seconds": 1.0,
            "chunks": [{"band": [0, 0.15, 1, 0.3], "text": "Mr Hartly", "seconds": 1.0}],
            "lines": [{"text": "Mr Hartly", "box": [0, 0.15, 1, 0.3], "chunk": 0}]}
    pg = hub.add_deep("P", 1, deep)
    assert maybe_terms(pg) == ["Egypt", "Hartley"]
    assert deep_view(pg, "Hartley") == "deep only" and deep_view(pg, "Egypt") == "waiting"
    pg = hub.set_verdicts("P", 1, {"Hartley": "no"})
    assert maybe_terms(pg) == ["Egypt"] and not pg["deep_match"]["hits"]


def test_a_possible_match_the_deep_read_finds_is_accepted(tmp_path):
    from pageturner.results import best_status
    from pageturner.ui.widgets.maybe_bar import maybe_terms
    hub = hub_with(tmp_path, "Hartley,surname,HIT,no,,,\nEgypt,place,HIT,no,,,\n")
    ocr = {"rotation": "none", "rv": 2, "unread": [], "lines": [line(0.2, 0.95, "Mr Hartly"), line(0.6, 0.95, "in Egypy")]}
    pg = hub.add("P", 1, tmp_path / "P_0001.jpg", ocr)
    assert maybe_terms(pg) == ["Hartley", "Egypt"]
    read = lambda words: {"engine": "glm-ocr", "v": 1, "rotation": "none", "seconds": 1.0, "chunks": [{"band": [0, 0.15, 1, 0.3], "text": words, "seconds": 1.0}],
                          "lines": [{"text": words, "box": [0, 0.15, 1, 0.3], "chunk": 0}]}
    pg = hub.add_deep("P", 1, read("Mr Hartley"))
    assert maybe_terms(pg) == ["Egypt"] and [(h["term"], h["strength"]) for h in pg["match"]["hits"]] == [("Hartley", "HIT"), ("Egypt", "MAYBE")]
    assert best_status(pg) == pg["match"]["status"] == "HIT" and "deep read" in pg["match"]["hits"][0]["notes"]
    pg = hub.set_verdicts("P", 1, {"Hartley": "no"})                      # what you said goes before it
    assert [h["term"] for h in pg["match"]["hits"]] == ["Egypt"] and not pg["deep_match"]["hits"]
    pg = hub.set_verdicts("P", 1, {})
    hub.rematch(hub.terms)                                                # and after a restart, or with another word list
    assert maybe_terms(hub.get("P", 1)) == ["Egypt"]
    pg = hub.add_deep("P", 1, read("Mr Harris"))                          # read again, and it is something else
    assert maybe_terms(pg) == ["Hartley", "Egypt"]


def test_every_possible_match_is_read_once_whatever_its_shape():
    """A line up the margin, or a very tall one, was left outside the area read for it: its page was deep read again at every start."""
    rows = [line(y, 0.97) for y in (0.08, 0.12, 0.16, 0.2, 0.32, 0.56, 0.8)]       # only part of its height has other lines beside it
    for box in ([0.92, 0.80, 0.95, 0.88], [0.45, 0.56, 0.48, 0.74], [0.13, 0.50, 0.60, 0.65], [0.1, 0.301, 0.6, 0.305]):
        for rot in ("none", "cw", "ccw", "180"):
            ocr = {"rotation": rot, "unread": [], "lines": [{**l, "box": list(_unrotate(*l["box"], rot))} for l in rows + [{"text": "x", "conf": 0.97, "box": box}]]}
            must = [ocr["lines"][-1]["box"], ocr["lines"][3]["box"]]
            for poor in (True, False):
                deep = {"chunks": [{"band": b} for b in dr.plan_chunks(ocr, must=must, poor_lines=poor)]}
                assert all(dr.covers(deep, b, rot) for b in must), (box, rot)


def test_areas_added_again_at_every_start_are_kept_once(tmp_path):
    hub = hub_with(tmp_path, "Hartley,surname,HIT,no,,,\n")
    hub.add("P", 1, tmp_path / "P_0001.jpg", {"rotation": "none", "rv": 2, "unread": [], "lines": [line(0.2, 0.5, "xx"), line(0.6, 0.95, "Mr Hartly")]})

    def read(*areas, **more):
        return {"engine": "glm-ocr", "v": 2, "rotation": "none", "seconds": 1.0, **more,
                "chunks": [{"band": [0, y, 1, y + 0.1], "text": t, "seconds": 1.0, **({"asked": True} if asked else {})} for y, t, asked in areas],
                "lines": [{"text": t, "box": [0, y, 1, y + 0.1], "chunk": i} for i, (y, t, _a) in enumerate(areas) if t]}
    again = (0.55, "Mr Hartley", False)
    hub.add_deep("P", 1, read((0.15, "Age 21", False), again, again, again, (0.15, "drawn by you", True)))
    pg = hub.add_deep("P", 1, read((0.75, "new", False), extra=True))
    assert [c["text"] for c in pg["deep"]["chunks"]] == ["Age 21", "Mr Hartley", "drawn by you", "new"]
    assert [(l["text"], l["chunk"]) for l in pg["deep"]["lines"]] == [("Age 21", 0), ("Mr Hartley", 1), ("drawn by you", 2), ("new", 3)]
    pg = hub.add_deep("P", 1, read((0.75, "", False), extra=True))                # nothing came of it this time: what there was is kept
    assert "new" in [l["text"] for l in pg["deep"]["lines"]]
