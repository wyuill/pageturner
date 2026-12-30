"""Loading in the background, and what was asked for after using 0.2: work signs, find, copy, cite, tags, settings, help."""
import json
import threading
import time


from pageturner import results
from test_names import page
from test_names_ui import fill, open_tab
from pageturner.wordlist import word_term

TERMS = [word_term("Smith"), word_term("Corps")]


def text(*lines):
    return {"lines": [{"text": t, "box": [0.1, 0.1 * i, 0.9, 0.1 * i + 0.05], "conf": 0.9} for i, t in enumerate(lines, 1)], "rv": 2,
            "readable": 0.95}


# ---------------------------------------------------------------- loading
def test_saved_text_loads_the_open_piece_first_and_matches_once(cfg, monkeypatch):
    hub = results.Results(cfg)
    hub.terms = TERMS
    for piece in ("A", "B", "C"):
        hub.add(piece, 1, f"{piece}_0001.jpg", text(f"Capt. Smith of {piece}"))
    hub.flush()

    def load(terms):
        again, order, calls = results.Results(cfg), [], []
        again.terms = terms
        real = results.match_page
        monkeypatch.setattr(results, "match_page", lambda *a: calls.append(1) or real(*a))
        again.load_saved(first=lambda: "C", on_piece=order.append)
        monkeypatch.setattr(results, "match_page", real)
        return again, order, len(calls)
    first, order, calls = load(TERMS)
    assert order == ["C", "A", "B"] and calls == 3 and first.get("B", 1)["match"]["status"] == "HIT"
    again, _order, calls = load(TERMS)
    assert calls == 0 and again.get("B", 1)["match"] == first.get("B", 1)["match"]      # kept from last time
    other, _order, calls = load(TERMS[1:])
    assert calls == 3 and other.get("B", 1)["match"]["status"] == "NONE"                 # another word list


def test_a_damaged_match_store_is_only_slower(cfg):
    hub = results.Results(cfg)
    hub.terms = TERMS
    hub.add("A", 1, "A_0001.jpg", text("Smith"))
    hub.flush()
    hub._known_path().write_text("{oops", encoding="utf-8")
    again = results.Results(cfg)
    again.terms = TERMS
    again.load_saved()
    assert again.get("A", 1)["match"]["status"] == "HIT"
    assert "A/1" in json.loads(again._known_path().read_text(encoding="utf-8"))


def test_text_read_while_loading_is_not_replaced_by_the_old_and_the_lists_are_whole(cfg):
    hub = results.Results(cfg)
    hub.terms = TERMS
    hub.add("A", 1, "A_0001.jpg", text("Smith"))
    hub.add("B", 1, "B_0001.jpg", text("Smith"))
    hub.flush()
    again = results.Results(cfg)
    again.terms = TERMS
    again.load_saved(first=lambda: "A", on_piece=lambda p: again.add("B", 1, "B_0001.jpg", text("nobody")) if p == "A" else None)
    assert again.get("B", 1)["match"]["status"] == "NONE"
    again.flush()
    with open(cfg["base_dir"] + "/ocr_pages.csv", encoding="utf-8-sig") as f:
        assert len(f.readlines()) == 3


def test_matching_again_does_not_hold_up_the_window(cfg, monkeypatch):
    hub = results.Results(cfg)
    hub.terms = TERMS
    for n in range(1, 6):
        hub.add("A", n, f"A_{n:04d}.jpg", text(f"Smith {n}"))
    real = results.match_page
    monkeypatch.setattr(results, "match_page", lambda *a: time.sleep(0.05) or real(*a))
    t = threading.Thread(target=hub.rematch, args=(TERMS[1:],))
    t.start()
    longest = 0
    while t.is_alive():
        s = time.time()
        with hub.lock:
            pass
        longest = max(longest, time.time() - s)
        time.sleep(0.002)
    assert longest < 0.04


def test_the_window_starts_at_once_and_fills_in(window):
    app, ctl, win = window
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], text("Capt. Smith"))
    ctl.hub.flush()
    ctl.hub.pages.clear()
    ctl.svc.start = ctl.names.start = lambda: None
    ctl.hub.loading = True
    cap = win.workspace("Capture")
    win.show_workspace(1)
    ctl.select(1)
    page_text = win.workspace("Review").text.browser
    assert "loading" in page_text.toPlainText()
    cap.reading.refresh()
    assert "Loading" in cap.reading.bar.format()
    reading = next(w for w in ctl.work_list() if w["key"] == "read")
    assert reading["on"] and "loading" in reading["text"]
    ctl._load_saved()
    ctl._pump()
    assert "Capt. Smith" in page_text.toPlainText() and not ctl.hub.loading


# ---------------------------------------------------------------- the header
def test_work_signs_say_what_is_going_on(window):
    app, ctl, win = window
    work = {w["key"]: w for w in ctl.work_list()}
    assert list(work) == ["crop", "read", "deep", "names", "translate"]
    assert work["read"]["off"] and work["deep"]["off"]           # both are off in this test
    ctl.translating = ("BOOK, page 4", 3, 12)
    ctl._second()
    assert win.work.work["translate"]["on"] and "page 4: 3 of 12" in win.work.status()
    win.work.grab()


# ---------------------------------------------------------------- capture
def test_overlap_buttons_and_page_choices(window):
    app, ctl, win = window
    bar = win.workspace("Capture").actions
    assert bar.stepper.isHidden()                       # there is nothing to overlap
    next(b for b, v in bar.lay_b if v == "lr").click()
    assert ctl.cfg["split_spread"] and ctl.cfg["spread_axis"] == "lr" and bar.stepper.isEnabled() and not bar.stepper.isHidden()
    before = bar.ov.value()
    from PySide6.QtWidgets import QPushButton
    less, more = bar.stepper.findChildren(QPushButton)
    more.click()
    more.click()
    less.click()
    assert bar.ov.value() == before + 1 and ctl.cfg["spread_overlap"] == round((before + 1) / 100, 4)


def test_the_crop_can_be_undone_and_put_back(window):
    app, ctl, win = window
    bar = win.workspace("Capture").of_page

    def state():
        """(whether it can be chosen, whether it undoes the crop)"""
        bar.more.menu().aboutToShow.emit()
        return bar.whole.isEnabled(), "whole photo" in bar.whole.text()

    def finish():
        for job in iter(lambda: ctl.eng.jobs.get_nowait() if not ctl.eng.jobs.empty() else None, None):
            ctl.eng._do_recrop(*job[1:])
        ctl._pump()
        app.processEvents()
    n = next(k for k, p in ctl.pages.items() if p["cropped"])
    ctl.select(n)
    assert state() == (True, True)
    bar.whole.trigger()
    assert not state()[0]                                                 # being done
    finish()
    assert not ctl.pages[n]["cropped"] and state() == (True, False)
    corners = [[40.0, 40.0], [200.0, 44.0], [204.0, 300.0], [38.0, 296.0]]
    ctl.eng.recrop(n, quad=corners)                                       # corners set by hand...
    finish()
    assert state()[1]
    bar.whole.trigger()
    finish()
    assert not state()[1]
    bar.whole.trigger()                                                   # ...come back
    finish()
    from pageturner.pages import load_meta
    m = load_meta(ctl.cfg["base_dir"], "BOOK", n)
    assert state()[1] and m["manual_quad"] and m["quad"] == corners


def test_page_text_heading_and_copy(window):
    app, ctl, win = window
    ctl.hub.terms = [word_term("Nobody")]
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], text("Capt. J. Smith", "13 Corps"))
    ctl.hub.pages[("BOOK", 1)]["deep"] = {"chunks": [{"band": [0, .98, 1, 1], "text": "written note"}], "lines": [{"text": "written note", "box": [0, 0, 1, 1], "chunk": 0, "conf": 1}]}
    win.open_page([("BOOK", 1)], 0)
    panel = win.page_dlg.text
    panel.title_lbl.setFixedWidth(1200)
    app.processEvents()
    panel._update_title()
    said = panel.title_lbl.text().replace("&nbsp;", " ")
    assert "95% READ" in said and "(5 words)" in said and "no matches" in said and "word-list" not in said
    panel.copy()
    got = app.clipboard().text()
    panel.title_lbl.setFixedWidth(170)
    app.processEvents()
    panel._update_title()
    assert "READ" in panel.title_lbl.text() and "words" not in panel.title_lbl.text()       # little room: the words go first
    assert "Capt. J. Smith" in got and "13 Corps" in got and "written note" in got


# ---------------------------------------------------------------- review and the pop-up
def test_fuzzy_can_be_turned_off_in_review(window):
    app, ctl, win = window
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], text("Smyth", "Smith"))
    win.show_workspace(1)
    ctl.select(1)
    find = win.workspace("Review").find
    find.q.setText("smith")
    find.search()
    assert len(find.hits) == 2
    find.similar.trigger()
    assert len(find.hits) == 1 and ctl.cfg["find_similar"] is False


def test_match_buttons_only_when_there_is_something_to_decide(window):
    app, ctl, win = window
    maybe = {**word_term("Smith"), "strength": "MAYBE"}
    ctl.hub.terms = [maybe]
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], text("Smith"))
    ctl.hub.add("BOOK", 2, ctl.pages[2]["path"], text("nobody"))
    win.show_workspace(1)
    review = win.workspace("Review")
    ctl.select(2)
    assert review.maybe.isHidden()
    ctl.select(1)
    assert not review.maybe.isHidden() and not review.maybe.yes.isHidden() and review.maybe.undo.isHidden()
    review.maybe.yes.click()
    assert not review.maybe.isHidden() and review.maybe.yes.isHidden() and not review.maybe.undo.isHidden()     # to take it back
    ctl.select(2)
    ctl.select(1)
    assert review.maybe.isHidden()
    assert review.page.isAncestorOf(review.text.pill_area) and "Smith" in review.text.flow.itemAt(0).widget().text()
    assert "Smith" not in review.page.checks.text()              # said once, by the pill


def test_popup_searches_the_page_and_cites_any_piece(window):
    app, ctl, win = window
    ctl.hub.add("OTHER", 7, "OTHER_0007.jpg", text("Smith"))
    ctl.notes.set_setting("OTHER", "reference", "WO 1/2")
    win.open_page([("OTHER", 7), ("BOOK", 1)], 0)
    d = win.page_dlg
    assert d.find.scope == "page"
    d.cite()
    assert app.clipboard().text() == "WO 1/2, image 7"
    d.find.set_scope("piece")
    d.close()
    win.open_page([("BOOK", 1)], 0)
    assert d.find.scope == "page"
    d.close()


def test_hidden_tabs_catch_up_when_shown_and_photos_are_kept(window):
    app, ctl, win = window
    review = win.workspace("Review")
    ctl.select(2)
    assert review.page.n != 2
    win.show_workspace(1)
    assert review.page.n == 2
    review.view.scale(3, 3)
    review.view.zoomed = True
    before = review.view.transform().m11()
    ctl.page_updated.emit(2)                                     # e.g. its deep read has finished: the zoom stays
    assert review.view.transform().m11() == before


def test_tags_from_other_pieces_are_suggested_while_typing(window):
    app, ctl, win = window
    from PySide6.QtTest import QTest
    ctl.set_tags("OTHER", 7, ["Court martial"])
    win.show_workspace(1)
    ctl.select(1)
    notes = win.workspace("Review").notes
    notes.tags.setText("")
    QTest.keyClicks(notes.tags, "x, cour")
    c = notes.tags.completer()
    assert c.completionCount() == 1 and c.pathFromIndex(c.completionModel().index(0, 0)) == "x, Court martial"


# ---------------------------------------------------------------- analysis
def test_rows_copy_tag_and_cite(window):
    app, ctl, win = window
    ctl.hub.terms = TERMS
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], text("Capt. Smith at 13 Corps"))
    ctl.hub.add("OTHER", 7, "OTHER_0007.jpg", text("Major Smith"))
    tab = open_tab(win, "matches")
    tab.all.setChecked(True)
    assert len(tab.links) == 3
    tab.term.choose(["Smith"])
    assert [k for k, _f in tab.links] == [("BOOK", 1), ("OTHER", 7)]
    tab.term.choose(["Smith", "Corps"])
    assert len(tab.links) == 3 and "2 terms" in tab.term.text()
    tab.term.choose([])
    assert len(tab.links) == 3 and "All terms" in tab.term.text()
    tab._open("copy:2")
    assert app.clipboard().text().strip() == "Major Smith"
    tab._open("cite:2")
    assert app.clipboard().text() == "OTHER, image 7"
    act = next(a for a in tab.tag_menu(("OTHER", 7)).actions() if a.text() == "follow up")
    act.trigger()
    assert ctl.tags_of("OTHER", 7) == ["follow up"]
    tab.refresh()
    assert "follow up" in tab.list.toPlainText().split("Major  Smith")[1]
    next(a for a in tab.tag_menu(("OTHER", 7)).actions() if a.text() == "follow up").trigger()
    assert ctl.tags_of("OTHER", 7) == []


def test_long_lists_are_drawn_as_they_are_scrolled_to(window):
    app, ctl, win = window
    ctl.hub.terms = TERMS
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], text(*["Smith"] * 9))
    for n in range(2, 14):
        ctl.hub.add("OTHER", n, f"OTHER_{n:04d}.jpg", text(*["Smith"] * 9))
    tab = open_tab(win, "matches")
    tab.all.setChecked(True)
    assert len(tab.links) == 13 * 9 and tab.list.drawn == 40
    sb = tab.list.verticalScrollBar()
    sb.setValue(sb.maximum())
    assert tab.list.drawn == 80
    at = sb.value()
    tab.mark_dirty()                                             # another page was read: the place in the list is kept
    assert tab.list.drawn == 80 and sb.value() == at
    for _ in range(3):
        sb.setValue(sb.maximum())
    assert tab.list.drawn == len(tab.links) and tab.list.toPlainText().count("Found: Smith") == len(tab.links)


def test_names_rows_can_be_copied(window):
    app, ctl, win = window
    fill(ctl)
    tab = open_tab(win, "names")
    tab.q.setText("smith")
    tab.refresh()
    tab.table.selectRow(0)
    tab._open("copy:0")
    assert "J. Smith" in app.clipboard().text()
    assert page("x")["ocr"]["lines"]


# ---------------------------------------------------------------- settings and help
def test_settings_can_be_searched(window):
    app, ctl, win = window
    from pageturner.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(ctl, win)
    d.show()
    d.q.setText("citation layout")
    shown = [s.title for s in d.sections if s.isVisible()]
    assert shown == ["Notes, citations and PDF"] and d.w["citation_format"].isVisible() and not d.w["pdf_notes"].isVisible()
    d.q.setText("zzz")
    assert d.none.isVisible()
    d.q.setText("")
    assert all(s.isVisible() for s in d.sections)
    d.nav.setCurrentRow(4)
    assert d.area.verticalScrollBar().value() > 0 and d.nav.currentRow() == 4
    d.w["still_seconds"].setValue(2.5)
    d._save()
    assert ctl.cfg["still_seconds"] == 2.5


def test_help_can_be_searched(window):
    app, ctl, win = window
    from pageturner.ui.help_dialog import HelpDialog
    d = HelpDialog(win)
    d.show()
    d.q.setText("deep read")
    d.find()
    assert len(d.hits) > 1 and d.count.text() == f"1 of {len(d.hits)}"
    d.step(-1)
    assert d.count.text() == f"{len(d.hits)} of {len(d.hits)}" and d.text.verticalScrollBar().value() > 0
    d.q.setText("zzzz")
    d.find()
    assert d.count.text() == "none" and not any(item.isHidden() for item in d.items)


def test_help_is_short_pages_that_link_to_each_other(window):
    import re
    from PySide6.QtCore import QUrl
    from pageturner.ui.guide import Guide
    from pageturner.ui.help import DO, pages
    from pageturner.ui.help_dialog import HelpDialog
    app, ctl, win = window
    all_pages = pages()
    keys = [key for _g, key, _t, _h in all_pages]
    assert len(set(keys)) == len(keys) and {"trouble", "phonebanner"} <= set(keys)          # Settings and messages name these
    for group, key, _title, html in all_pages:
        assert set(re.findall(r"href='#(\w+)'", html)) <= set(keys), key
        words = len(re.sub(r"<style>.*?</style>|<[^>]+>", " ", html, flags=re.S).split())
        assert words <= (300 if group == DO else 400), key
    for which, picture in re.findall(r"href='guide:(\w+)/([^']+)'", "".join(html for *_x, html in all_pages)):
        g = Guide(which, at=picture)                                            # it opens at that step
        assert g.steps[g.i][1] == picture and g.picture.there()
    d = HelpDialog(win)
    d.show()
    assert d.keys[d.at] == "start" and not d.back.isEnabled()
    d._link(QUrl("#finish"))
    assert d.keys[d.at] == "finish" and d.list.currentItem().text() == "Finish and leave"
    d.back.click()
    assert d.keys[d.at] == "start" and not d.back.isEnabled()
    d.list.setCurrentItem(d.items[keys.index("keys")])
    assert d.keys[d.at] == "keys" and "Retake the selected page" in d.text.toPlainText()
    d.q.setText("memory")                                                      # only the pages with it are left, and it is marked
    d.find()
    assert d.keys[d.at] == "update" and not d.items[keys.index("update")].isHidden() and d.items[keys.index("start")].isHidden()
    marked = d.text.extraSelections()
    assert marked and marked[0].cursor.selectedText() == "memory"
    d.q.setText("How do I split a photo with two pages?")                      # a question: the pages with all its words
    d.find()
    assert d.hits and not d.items[keys.index("two")].isHidden()


def test_arrows_to_the_next_possible_match(window):
    app, ctl, win = window
    ctl.hub.terms = [{**word_term(w), "strength": "MAYBE"} for w in ("Smith", "Jones")]
    for n, words in ((1, "Smith Jones"), (2, "nobody"), (3, "Jones")):
        if n in ctl.pages:
            ctl.hub.add("BOOK", n, ctl.pages[n]["path"], text(words))
    win.show_workspace(1)
    review, last = win.workspace("Review"), max(ctl.pages)
    bar = review.maybe
    ctl.hub.add("BOOK", last, ctl.pages[last]["path"], text("Jones"))
    ctl.select(1)
    first = bar.term
    assert not bar.back.isEnabled() and bar.next.isEnabled() and "found only" not in bar.lbl.text()
    bar.next.click()
    assert ctl.sel == 1 and bar.term != first and review.text.hits[review.text.focus]["term"] == bar.term        # and shown in the text and on the photo
    bar.next.click()
    assert ctl.sel == last and bar.term == "Jones" and not bar.next.isEnabled() and review.text.focus == 0
    bar.back.click()
    assert ctl.sel == 1 and bar.term != first


def test_the_deep_read_sign_names_the_piece_and_the_page(window, monkeypatch):
    app, ctl, win = window
    monkeypatch.setattr(ctl.deep, "pending", lambda prefix=None: 3)
    monkeypatch.setattr(ctl, "deep_state", lambda: "")
    monkeypatch.setattr(ctl.deep, "current", ("BOOK", 2))
    assert "Now on BOOK, page 2" in next(w for w in ctl.work_list() if w["key"] == "deep")["text"]
    ctl.translating = ("BOOK, page 2", 1, 4)
    assert "Translating BOOK, page 2: 1 of 4" in next(w for w in ctl.work_list() if w["key"] == "translate")["text"]
