"""Your corrections to a page's text: laid over what was read, found again when the page is read again, and used everywhere."""
import csv
import json
from pathlib import Path

import pytest

from pageturner import textfix as tf
from pageturner.notes import NotesStore as Notes
from pageturner.results import Results, best_status, corrected


def lines(*texts, y=0.1):
    return [{"text": t, "box": [0.1, y + 0.05 * i, 0.9, y + 0.03 + 0.05 * i], "conf": 0.6} for i, t in enumerate(texts)]


def edit(read, texts, fixes=()):
    """The corrections after someone who sees the text with `fixes` types `texts`, and the text then shown."""
    shown, _ = tf.apply(read, list(fixes))
    new = tf.compare(read, shown, texts)
    out, lost = tf.apply(read, new)
    assert not lost
    return new, [l["text"] for l in out]


READ = lines("Headquarters 13 Corps", "Capt Srnith to Bari", "Two guns recieved")


@pytest.mark.parametrize("texts", [
    ["Headquarters 13 Corps", "Capt Smith to Bari", "Two guns received"],                      # typed over
    ["Headquarters 13 Corps", "Two guns recieved"],                                            # one removed
    ["Headquarters 13 Corps", "Capt Smith", "to Bari", "Two guns recieved"],                   # one split in two
    ["Top secret", "Headquarters 13 Corps", "Capt Srnith to Bari", "Two guns recieved"],       # one added at the top
    ["Headquarters 13 Corps", "Capt Srnith to Bari", "Two guns recieved", "Signed Brown"],     # and at the end
    [], ["Something else entirely"]])
def test_what_you_type_is_what_you_get(texts):
    fixes, shown = edit(READ, texts)
    assert shown == texts
    assert edit(READ, texts, fixes) == (fixes, texts)                    # saving again changes nothing
    assert edit(READ, [l["text"] for l in READ], fixes)[0] == []         # and typing the old text takes the corrections away


def test_only_changed_lines_are_marked_and_nothing_read_is_altered():
    before = json.dumps(READ)
    fixes, _ = edit(READ, ["Headquarters 13 Corps", "Capt Smith to Bari"])
    out, _ = tf.apply(READ, fixes)
    assert [bool(l.get("edited")) for l in out] == [False, True] and out[1]["conf"] == 1.0 and out[1]["box"] == READ[1]["box"]
    assert tf.changes(READ, out) == 2                                    # one typed over, one removed
    assert json.dumps(READ) == before


def test_corrections_find_their_line_when_the_page_is_read_again():
    fixes, _ = edit(READ, ["Headquarters 13 Corps", "Capt Smith to Bari", "Two guns recieved"])
    moved = lines("Headquarters 13 Corps", "Capt Srnith to Bari", y=0.13)                       # cropped a little differently
    assert [l["text"] for l in tf.apply(moved, fixes)[0]] == ["Headquarters 13 Corps", "Capt Smith to Bari"]
    again = lines("Headquarters 13 Corps", "Capt Smlth to Bari")                                # and read a little differently
    assert [l["text"] for l in tf.apply(again, fixes)[0]][1] == "Capt Smith to Bari"
    other = lines("Headquarters 13 Corps", "Nothing to report")
    out, lost = tf.apply(other, fixes)
    assert [l["text"] for l in out][1] == "Nothing to report" and lost == fixes                 # never put where it does not belong


def test_a_page_where_nothing_was_read_can_be_typed_in():
    fixes = tf.compare([], [], ["12 March 1945", ""])
    out, lost = tf.apply([], fixes)
    assert [l["text"] for l in out] == ["12 March 1945"] and not lost


def test_lines_the_person_never_saw_are_not_removed():
    fixes = tf.compare(READ, [{**READ[0], "src": 0}, {**READ[2], "src": 2}], ["Headquarters 13 Corps", "Two guns received"], hidden=(1,))
    assert [f["was"] for f in fixes] == ["Two guns recieved"]


# ---------------------------------------------------------------- everything that uses the text
def term(word, strength="HIT"):
    from pageturner.wordlist import word_term
    return {**word_term(word), "strength": strength}


@pytest.fixture
def hub(cfg):
    notes = Notes(cfg)
    r = Results(cfg, fixes_for=notes.text_fixes)
    r.terms, r.notes = [term("Smith"), term("Stanford")], notes
    photo = Path(cfg["base_dir"]) / "P" / "P_0001.jpg"
    photo.parent.mkdir(parents=True)
    photo.write_bytes(b"x")
    r.uids[("P", 1)], r.verdicts[("P", 1)] = "u1", {}
    r.add("P", 1, str(photo), {"lines": lines("Headquarters", "Capt Wxyz to Bari"), "readable": 0.7, "words": 5, "unread": []})
    return r


def deep(*texts, sure=0.9):
    return {"engine": "x", "v": 2, "seconds": 1, "chunks": [{"band": [0, 0.5, 1, 0.7], "text": "\n".join(texts), "seconds": 1, "sure": sure}],
            "lines": [{**l, "chunk": 0, "sure": sure} for l in lines(*texts, y=0.5)]}


def test_corrected_text_is_matched_kept_and_written_out(hub, cfg):
    assert best_status(hub.get("P", 1)) == "NONE"
    read = hub.get("P", 1)["ocr"]["lines"]
    assert hub.notes.set_text_fixes("P", "u1", {"ocr": tf.compare(read, read, ["Headquarters", "Capt Smith to Bari"])})
    pg = hub.correct("P", 1, "u1")
    assert [h["term"] for h in pg["match"]["hits"]] == ["Smith"] and corrected(pg) == 1
    hub.write_csvs()
    base = Path(cfg["base_dir"])
    row, = csv.DictReader(open(base / "ocr_pages.csv", encoding="utf-8-sig"))
    assert row["lines_corrected"] == "1" and row["status"] == "HIT"
    assert "Capt Smith to Bari" in (base / "matches.csv").read_text(encoding="utf-8-sig")
    on_disk = json.loads((base / "_ocr" / "P" / "P_0001.json").read_text(encoding="utf-8"))
    assert on_disk["ocr"]["lines"][1]["text"] == "Capt Wxyz to Bari"            # what was read is still there

    again = Results(cfg, fixes_for=Notes(cfg).text_fixes)                       # after a restart
    again.terms, again.uids[("P", 1)], again.verdicts[("P", 1)] = hub.terms, "u1", {}
    again.load_saved()
    assert again.get("P", 1)["ocr"]["lines"][1]["text"] == "Capt Smith to Bari"
    assert [h["term"] for h in again.get("P", 1)["match"]["hits"]] == ["Smith"]


def test_a_match_only_the_deep_read_found_counts(hub, cfg):
    hub.add_deep("P", 1, deep("Lt Smith wounded"))
    assert best_status(hub.get("P", 1)) == "HIT"
    hub.write_csvs()
    row, = csv.DictReader(open(Path(cfg["base_dir"]) / "ocr_pages.csv", encoding="utf-8-sig"))
    assert row["status"] == "HIT" and "Smith" in row["found_by_deep_read"]


def test_made_up_text_is_left_out_of_matches_until_you_say_it_is_right(hub, cfg):
    pg = hub.add_deep("P", 1, deep("Born at Stanford", "on the 3rd", sure=0.2))
    assert set(pg["left_out"]) == {0, 1} and not pg["deep"]["lines"] and best_status(pg) == "NONE"
    keep = tf.fix(pg["read"]["deep"]["lines"][0], ["Born at Stanford"], kept=True)
    hub.notes.set_text_fixes("P", "u1", {"deep": [keep]})
    pg = hub.correct("P", 1, "u1")
    assert [l["text"] for l in pg["deep"]["lines"]] == ["Born at Stanford"] and set(pg["left_out"]) == {1} and best_status(pg) == "HIT"
    cfg["deep_leave_out"] = False                                               # the setting
    seen = []
    hub.leave_out_again(seen.append)
    assert len(seen) == 1 and len(hub.get("P", 1)["deep"]["lines"]) == 2


def test_corrections_go_and_come_back_with_a_discarded_page(cfg):
    notes, fix = Notes(cfg), tf.fix(READ[1], ["Capt Smith to Bari"])
    notes.set_text_fixes("P", "u1", {"ocr": [fix]})
    notes.discard("P", "u1")
    assert notes.text_fixes("P", "u1") == {}
    notes.restore("P", "u1")
    assert notes.text_fixes("P", "u1") == {"ocr": [fix]}
    assert Notes(cfg).text_fixes("P", "u1") == {"ocr": [fix]}                   # and they are on disk
