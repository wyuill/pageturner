from conftest import ROOT

from pageturner import search
from pageturner import wordlist


def lines(*texts):
    return [{"text": t, "box": [0.1, 0.1 * i, 0.9, 0.1 * i + 0.05]} for i, t in enumerate(texts)]


def test_word_list_template_matches():
    terms, problems = wordlist.load_word_list(ROOT / "word_list_template.csv")
    assert terms and not [p for p in problems if "skipped" in p]
    m = wordlist.match_page(lines("Pte. Smyth was posted", "to Aldershot in 1940"), terms)
    assert m["status"] == "HIT"
    assert {h["term"] for h in m["hits"]} >= {"Smith", "Aldershot"}
    m = wordlist.match_page(lines("Army Form B.103 service record"), terms)
    assert "Army Form B.103" in m["labels"] and m["status"] == "NONE"


def test_first_name_needs_surname():
    terms, _ = wordlist.load_word_list(ROOT / "word_list_template.csv")
    assert wordlist.match_page(lines("John Henry went home"), terms)["status"] == "NONE"
    assert wordlist.match_page(lines("John Henry Smith went home"), terms)["status"] == "HIT"


def test_search_exact_fuzzy_sound():
    pages = [("B", 1, {"lines": lines("William Smyth enlisted")}), ("B", 2, {"lines": lines("nothing here")})]
    r = search.search_pages("smyth", pages)
    assert r[0]["n"] == 1 and r[0]["tag"] == "exact"
    r = search.search_pages("smith", pages)
    assert r and r[0]["n"] == 1 and r[0]["tag"] != "exact"
    assert not search.search_pages("smith", pages, fuzzy=False)
    assert search.phonetic_key("Phillips") == search.phonetic_key("Filips")


def test_text_coverage_counts_only_text_areas():
    from pageturner.ocr import text_coverage
    read = ([0.1, 0.1, 0.5, 0.15], 0.95, "Dear Sir")
    unread = ([0.1, 0.2, 0.5, 0.25], 0.3, "x~:")
    doodle = ([0.6, 0.6, 0.9, 0.9], 0.9, "*")          # a drawing read as a symbol: not text, not counted
    r, boxes = text_coverage([read, unread, doodle])
    assert abs(r - 0.5) < 0.01
    assert boxes == [unread[0]]
    assert text_coverage([]) == (None, [])
    assert text_coverage([read])[0] == 1.0


def test_sentence_context_finds_the_whole_sentence():
    from pageturner.search import sentence_context
    lines = [{"text": "He went home. Then John", "box": [0, 0, 1, 0.02]},
             {"text": "Smith arrived at the farm. Later", "box": [0, 0.025, 1, 0.045]}]
    assert sentence_context(lines, 1, 0, 5) == ("Then John ", "Smith", " arrived at the farm.")
    before, m, after = sentence_context([{"text": "word " * 200 + "Smith " + "word " * 200, "box": [0, 0, 1, .02]}], 0, 1000, 1005)
    assert m == "Smith" and before.startswith("\u2026") and after.endswith("\u2026") and len(before + after) < 300
