"""Combining names that are the same thing, words that mean the same, and choosing dates in the Search tab."""
from datetime import date

import pytest

from pageturner import dates
from pageturner import entities as E
from test_names import page
from test_names_ui import listed, open_tab


def build(pages, fixes=None):
    return E.build(pages, {k: E.page_mentions(p, None, None) for k, p in pages.items()}, fixes)


def orgs(names):
    return {n.label: len(n.mentions) for n in names if n.kind == "org"}


def of(*lines):
    """Pages as page_mentions() would leave them, with every line one organisation."""
    pages = {("A", i): page(t) for i, t in enumerate(lines, 1)}
    return pages, {k: [("org", "ocr", 0, 0, len(p["ocr"]["lines"][0]["text"]), "model", None)] for k, p in pages.items()}


def test_a_word_is_treated_as_another_in_every_name():
    pages, found = of("Laibach Garrison", "Ljubljana Garrison", "LAIBACH Tramways", "Harbour Board")
    assert len(orgs(E.build(pages, found))) == 4                  # nothing is joined until you say so
    fixes = E.same_word_changes("Laibach", "Ljubljana", {})
    assert orgs(E.build(pages, found, fixes)) == {"Ljubljana Garrison": 2, "Ljubljana Tramways": 1, "Harbour Board": 1}
    names = E.build(pages, found, fixes)
    assert len(E.related("Laibach Garrison", names, same=E.SameWords(fixes))[1]) == 2
    assert len(E.related("laibach tramways", names, same=E.SameWords(fixes))[1]) == 1


def test_words_follow_on_and_never_go_round_in_circles():
    same = E.SameWords({"word|aaaa": "word|Bbbb", "word|bbbb": "word|Cccc"})
    assert same.key("aaaa x") == "cccc x" and same.show("AAAA x") == "Cccc x"
    assert E.SameWords({"word|aaaa": "word|Bbbb", "word|bbbb": "word|Aaaa"}).key("aaaa") in ("aaaa", "bbbb")
    assert same.key("aaaab") == "aaaab"                            # whole words only
    # saying it the other way round replaces what you said before
    assert E.same_word_changes("Bbbb", "Aaaa", {"word|aaaa": "word|Bbbb"}) == {"word|bbbb": "word|Aaaa", "word|aaaa": None}
    assert E.SameWords({"word|red army": "word|Soviet Army"}).show("The RED  ARMY staff") == "The Soviet Army staff"


def test_joining_names_of_different_kinds_and_again():
    pages, found = of("Harbour Board", "Port Authority", "Dock Office")
    names = {n.label: n for n in E.build(pages, found)}
    a, b, c = (names[k] for k in ("Harbour Board", "Port Authority", "Dock Office"))
    fixes = E.join_changes([a, b], b.kind, b.label, {}, into=b)
    assert list(fixes) == ["org|harbour board"]
    got = E.build(pages, found, fixes)
    assert orgs(got) == {"Port Authority": 2, "Dock Office": 1}
    # the joined name is now called a place, and then joined to a third: every spelling goes with it
    port = next(n for n in got if n.label == "Port Authority")
    fixes.update(E.join_changes([port], "place", "Trieste", fixes))
    got = E.build(pages, found, fixes)
    port = next(n for n in got if n.kind == "place")
    assert len(port.mentions) == 2
    fixes.update(E.join_changes([port], "org", "Dock Office", fixes, into=c))
    assert orgs(E.build(pages, found, fixes)) == {"Dock Office": 3}


def test_a_spelling_you_set_apart_stays_apart():
    pages, found = of("Laibach Garrison", "Ljubljana Garrison")
    fixes = {**E.same_word_changes("Laibach", "Ljubljana", {}), "org|laibach garrison": "org|Laibach Garrison"}
    assert orgs(E.build(pages, found, fixes)) == {"Laibach Garrison": 1, "Ljubljana Garrison": 1}


def test_the_word_that_is_different():
    assert E.word_apart("Laibach Garrison", "Ljubljana Garrison") == ("Laibach", "Ljubljana")
    assert E.word_apart("13 Corps", "14 Corps") is None and E.word_apart("Harbour Board", "Port Authority") is None
    assert E.word_apart("Harbour Board", "Harbour") is None


@pytest.mark.parametrize("text, first, last", [
    ("6 June 1944", (1944, 6, 6), (1944, 6, 6)), ("6/6/44", (1944, 6, 6), (1944, 6, 6)), ("1944-06-06", (1944, 6, 6), (1944, 6, 6)),
    ("june 1944", (1944, 6, 1), (1944, 6, 30)), ("1944", (1944, 1, 1), (1944, 12, 31))])
def test_dates_you_type(text, first, last):
    assert dates.parse(text)[:2] == (date(*first).toordinal(), date(*last).toordinal())


def test_what_is_not_a_date():
    assert not any(dates.parse(t) for t in ("", "junk", "6 June", "31 February 1944", "1944-13-01", "194"))


def test_ways_to_choose_dates():
    june, sixth = dates.parse("June 1944"), dates.parse("6 June 1944")
    day = lambda *d: date(*d).toordinal()                                  # noqa: E731
    assert dates.window("before", june)[1] == day(1944, 5, 31) and dates.window("until", june)[1] == day(1944, 6, 30)
    assert dates.window("after", june)[0] == day(1944, 7, 1) and dates.window("from", june)[0] == day(1944, 6, 1)
    assert dates.window("between", june, sixth) == dates.window("between", sixth, june) == (day(1944, 6, 1), day(1944, 6, 6))
    assert dates.window("between", None, sixth) == (dates.EVER[0], day(1944, 6, 6))
    assert dates.window("around", sixth, give=7) == (day(1944, 5, 30), day(1944, 6, 13))
    assert dates.window("on") == dates.window("all") == dates.EVER
    assert dates.might((1944, 6, 0), *dates.window("before", sixth)) and not dates.might((1944, 6, 0), *june[:2])


def test_every_date_in_order_when_no_word_is_typed(window):
    app, ctl, win = window
    for n, text in {1: "3 May 1944 and 6 June 1944", 2: "June 1944", 3: "20 June 1944 and 2 January 1945"}.items():
        ctl.hub.add("BOOK", n, ctl.pages[n]["path"], page(text)["ocr"])
    tab = open_tab(win, "search")

    def shown(how, one="", two=""):
        tab.how.setCurrentIndex(tab.how.findData(how))
        tab.one.setText(one)
        tab.two.setText(two)
        tab._show()
        return len(tab.links)
    assert shown("all") == 5 and not tab.one.isVisible()
    assert shown("on", "6 June 1944") == 1 and shown("on", "June 1944") == 3 and shown("on", "1944") == 4
    assert shown("before", "6 June 1944") == 1 and "Include uncertain" in tab.info.text()
    tab.maybe.setChecked(True)
    assert len(tab.links) == 2
    tab.maybe.setChecked(False)
    assert shown("until", "6 June 1944") == 2 and shown("after", "6 June 1944") == 2 and shown("from", "6 June 1944") == 3
    assert shown("between", "1 June 1944", "30 June 1944") == 3 and tab.two.isVisible()
    assert shown("between", "", "31 May 1944") == 1 and shown("between", "1945", "") == 1
    tab.give.setCurrentIndex(tab.give.findData(14))
    assert shown("around", "6 June 1944") == 2
    assert shown("on", "junk") == 0 and "junk" in tab.info.text() and tab.one.objectName() == "wrong"
    assert shown("on", "") == 5 and tab.one.objectName() == ""
    tab.how.setCurrentIndex(tab.how.findData("year"))
    assert [tab.year.itemText(i) for i in range(tab.year.count())] == ["1944", "1945"]
    tab.year.setCurrentIndex(1)
    assert len(tab.links) == 1
    tab.refresh()                                                    # pages read meanwhile: the choice stays
    assert tab.year.currentData() == 1945 and len(tab.links) == 1


def test_a_word_and_a_time_together(window):
    app, ctl, win = window
    for n, text in {1: "Smith, 3 May 1944 and 6 June 1944", 2: "Smith, June 1944", 3: "Smith, no day given", 4: "Jones, 6 June 1944"}.items():
        ctl.hub.add("BOOK", n, ctl.pages[n]["path"] if n in ctl.pages else ctl.pages[1]["path"], page(text)["ocr"])
    tab = open_tab(win, "search")
    tab.meaning.setChecked(False)

    def shown(q, how, one=""):
        tab.q.setText(q)
        tab.how.setCurrentIndex(tab.how.findData(how))
        tab.one.setText(one)
        tab._show()
        return [n for _p, n in tab.keys]
    assert shown("Smith", "all") == [1, 2, 3] and "with a date" not in tab.info.text()
    assert shown("Smith", "on", "June 1944") == [1, 2] and "found in 3 pages with a date in this time" in tab.info.text()
    assert "6 June 1944" in tab.list.toPlainText()
    assert shown("Smith", "on") == [1, 2, 3]                         # nothing typed for the date yet: nothing left out
    assert shown("Smith", "before", "6 June 1944") == [1] and "1 more page gives only a month" in tab.info.text()
    tab.maybe.setChecked(True)
    assert tab.keys == [("BOOK", 1), ("BOOK", 2)] and "more page" not in tab.info.text()
    tab.maybe.setChecked(False)
    assert shown("Smith", "on", "junk") == [] and "junk" in tab.info.text()
    assert shown("", "on", "junk") == [] and shown("", "on", "6 June 1944") == [1, 4]
    # a page read meanwhile is counted once the lists are told of it, whether or not a word is typed
    ctl.hub.add("BOOK", 3, ctl.pages[3]["path"], page("Smith, 6 June 1944")["ocr"])
    tab.mark_dirty()
    assert [n for _p, n in tab.keys] == [1, 3, 4] and shown("Smith", "on", "6 June 1944") == [1, 3]


def test_join_names_in_the_window(window, monkeypatch):
    from pageturner.ui.workspaces import names_tabs
    app, ctl, win = window
    texts = {1: "Capt. J. Laibach", 2: "Capt. K. Harbour", 3: "Major L. Dockside"}
    for n, text in texts.items():
        ctl.hub.add("BOOK", n, ctl.pages[n]["path"], page(text)["ocr"])
    ctl.names.stop()
    ctl.names.stopping, ctl.names.tools, ctl.names.gaz, ctl.names.finder = False, "test", None, None

    def again():
        ctl.names.run_once()
        ctl._pump()
        tab.refresh()
    tab = open_tab(win, "names")
    again()
    analysis = win.workspace("Analysis")
    assert analysis.tabs.tabText(analysis.tabs.indexOf(tab)) == "Entities"
    assert set(listed(tab)) == {"J. Laibach", "K. Harbour", "L. Dockside"}
    tab.table.selectAll()
    assert tab.join_btn.text() == "Combine 3\u2026"
    tab.refresh()                                                    # found more meanwhile: they stay selected
    assert len(tab._selected()) == 3 and tab.keys
    picked = [n for n in tab._selected() if n.label != "L. Dockside"]

    def answer(d):
        d.box.setEditText("K. Harbour")
        assert d.ok.isEnabled()
        return 1
    monkeypatch.setattr(names_tabs.JoinDialog, "exec", answer)
    tab.join(picked)
    again()
    assert listed(tab) == {"K. Harbour": 2, "L. Dockside": 1}

    d = names_tabs.JoinDialog(tab._selected() or [tab.shown[1][0]], ctl.names.names, tab)
    assert d.box.count() >= 1
    c = names_tabs.CorrectionsDialog(tab)
    c.written.setText("Dockside")
    c.shown.setText("Quayside")
    c._add()
    assert c.list.count() == 2 and any("in any name" in c.list.item(i).text() for i in range(2))
    again()
    assert "L. Quayside" in listed(tab)
    c.list.selectAll()
    c._back()
    again()
    assert set(listed(tab)) == {"J. Laibach", "K. Harbour", "L. Dockside"} and not ctl.names.store.corrections()


def test_join_window_offers_the_word_that_is_different(window):
    from pageturner.ui.workspaces.names_tabs import JoinDialog
    app, ctl, win = window
    pages, found = of("Laibach Garrison", "Ljubljana Garrison", "Harbour Board")
    names = E.build(pages, found)
    a = next(n for n in names if n.label == "Laibach Garrison")
    d = JoinDialog([a], names)
    assert not d.ok.isEnabled() and d.every_name.isHidden()
    d.box.setEditText("Ljubljana Garrison")
    assert d.chosen()[2].label == "Ljubljana Garrison" and not d.every_name.isHidden()
    assert d.word() is None                                          # only if you tick it
    d.every_name.setChecked(True)
    assert d.word() == ("Laibach", "Ljubljana")
    d.box.setEditText("Something Else Entirely")
    assert d.word() is None and d.chosen() == ("org", "Something Else Entirely", None)


def test_tags_are_entities_until_combined():
    pages, found = of("Harbour Board", "Port Authority")
    tags = {("A", 1): ["Docks", "docks to check"], ("A", 2): ["docks"], ("B", 7): ["Docks"]}      # B 7 has not been read
    names = E.build(pages, found, tags=tags)
    docks = next(n for n in names if n.kind == "tag" and n.label == "Docks")
    assert len(docks.mentions) == 3 and not docks.doubtful()
    assert {n.label for n in names if n.kind == "tag"} == {"Docks", "docks to check"}
    board = next(n for n in names if n.label == "Harbour Board")
    fixes = E.join_changes([docks], board.kind, board.label, {}, into=board)
    names = E.build(pages, found, fixes, tags=tags)
    board = next(n for n in names if n.label == "Harbour Board")
    assert board.kind == "org" and set(board.pages()) == {("A", 1), ("A", 2), ("B", 7)}
    nodes, links = E.network(E.regroup(names), lambda p, n: (p, p))
    assert nodes[board.id]["documents"] == 2 and links[(board.id, "doc:A")] == 3        # and so in the network
    assert len(E.related("docks", names)[1]) == 4
    for shared in (True, False):                                     # tags show however few their mentions or documents
        nodes, _links = E.network(names, lambda p, n: (p, p), top=1, shared_only=shared)
        assert [v["label"] for v in nodes.values() if v["kind"] != "document"] == ["Harbour Board", "docks to check"]
    nodes, _links = E.network(names, lambda p, n: (p, p) if p == "B" else None)
    assert [v["label"] for v in nodes.values() if v["kind"] != "document"] == ["Harbour Board"]      # not tags on pages left out


def test_tags_in_the_window_and_what_a_search_found(window):
    app, ctl, win = window
    for n, text in {1: "Harbour Board met", 2: "Nothing here"}.items():
        ctl.hub.add("BOOK", n, ctl.pages[n]["path"], page(text)["ocr"])
    ctl.update_notes(1, note="Ask about the harbour")
    ctl.update_notes(2, note="See the harbour plan", tags=["Quayside", "to check"])
    ctl.update_notes(3, tags=["harbour"])                            # page 3 has not been read
    ctl.start_item(2, "Lighthouse diary")
    ctl.names.stop()
    ctl.names.stopping, ctl.names.tools, ctl.names.gaz, ctl.names.finder = False, "test", None, None
    assert ctl.page_tags() == {("BOOK", 2): ["Quayside", "to check"], ("BOOK", 3): ["harbour"]}
    ctl.names.set_tags(ctl.page_tags())
    ctl.names.run_once()
    ctl._pump()
    tab = open_tab(win, "names")
    tab.kind.setCurrentIndex(tab.kind.findData("tag"))
    assert listed(tab) == {"Quayside": 1, "to check": 1, "harbour": 1}
    tab.table.selectRow(next(i for i, (n, _p) in enumerate(tab.shown) if n.label == "harbour"))
    assert tab.keys == [("BOOK", 3)] and "Your tag" in tab.list.toPlainText()

    net = open_tab(win, "network")
    net.refresh()
    assert net.shared.isChecked() and "tag:harbour" in net.view.items_ and "Untick" in net.info.text()
    net._picked("tag:harbour")
    assert net.keys == [("BOOK", 3)]
    net.kinds["tag"].setChecked(False)
    net.refresh()
    assert "tag:harbour" not in net.view.items_

    search = open_tab(win, "search")

    def found(q):
        search.q.setText(q)
        search.refresh()
        return search.list.toPlainText()
    text = found("harbour")
    assert set(search.keys) == {("BOOK", 1), ("BOOK", 2), ("BOOK", 3)}
    assert "also in your note" in text and "In your note" in text and "Your tag" in text and "3 of them" in search.info.text()
    assert "Item title" in found("lighthouse") and search.keys == [("BOOK", 2)]
    text = found("nothing")
    assert search.keys == [("BOOK", 2)] and "our note" not in text and "what you added" not in search.info.text()
