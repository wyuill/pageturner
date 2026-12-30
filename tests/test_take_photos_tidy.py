"""Take photos with less on it: the line with what happened last, the coloured buttons, and what is only there if you ask."""


def test_a_warning_that_nothing_else_says_stays_until_it_was_seen(window):
    _app, ctl, win = window
    log = win.workspace("Capture").log
    line = log.pinned

    def said():
        ctl._pump()
        return line.says.toolTip() if line.stays else ""                  # all of it: the line itself may be too short
    ctl.eng.info("Page 3 saved.", "ok")
    assert not said() and line.isHidden() and "Page 3 saved." in log.list.item(log.list.count() - 1).text()
    ctl.eng._say_once("disk", True, "The disk is nearly full.", "problem")
    ctl.eng.info("Page 4 saved.", "ok")
    assert "disk is nearly full" in said() and not line.isHidden()
    full = next(it for i in range(log.list.count()) if "nearly full" in (it := log.list.item(i)).text())
    assert full.isHidden()                                                # not said twice
    ctl.eng.info("Backup of A_0001.jpg failed.", "check", stay=True)
    ctl.eng.info("Backup of A_0002.jpg failed.", "check", stay=True)       # the same about another page takes its place
    assert "A_0002" in said() and "next (1)" in line.ok.text()
    line.ok.click()
    assert "disk is nearly full" in said() and line.ok.text() == "OK"
    line.ok.click()
    assert line.isHidden() and not full.isHidden()                        # still to be found
    ctl.eng.info("Page 5: blurry", "check")                               # about a page: the banner and the strip say it too
    assert not said() and line.isHidden()


def test_the_activity_list_stays_put_while_you_look_further_up(window):
    app, _ctl, win = window
    win.show_workspace(0)
    log = win.workspace("Capture").log
    bar = log.list.verticalScrollBar()

    def add(k):
        for i in range(k):
            log.add(f"Message {i}")
        app.processEvents()
    add(20)
    assert bar.maximum() > 0 and bar.value() == bar.maximum()
    bar.setValue(0)
    add(3)
    assert bar.value() == 0
    log.looking -= 60                                                     # a minute later it follows again
    add(1)
    assert bar.value() == bar.maximum()


def test_the_coloured_buttons_go_round_the_pages(window):
    _app, ctl, win = window
    cap = win.workspace("Capture")
    first, last = min(ctl.pages), max(ctl.pages)
    for n, p in ctl.pages.items():
        p.update(level="ok", approved=True, ocr_status="HIT" if n in (first, last) else "NONE")
    cap._counts()
    assert cap.chips["hit"].text() == "2" and "2 matches" in cap.chips["hit"].toolTip() and not cap.chips["problem"].isEnabled()
    ctl.select(first)
    seen = []
    for _ in range(3):
        cap.chips["hit"].click()
        seen.append(ctl.sel)
    assert seen == [last, first, last]


def test_matches_and_maybes_are_beside_the_title(window):
    app, ctl, win = window
    cap = win.workspace("Capture")
    win.show_workspace(0)
    first, last = min(ctl.pages), max(ctl.pages)
    for n, p in ctl.pages.items():
        p.update(level="ok", codes=[], approved=False, readable=.9, text_final=False, ocr_status="MAYBE" if n == last else "NONE")
    cap._counts()
    app.processEvents()
    c = cap.chips
    assert c["maybe"].text() == "1" and "1 maybe match<" in c["maybe"].toolTip() and not c["hit"].isEnabled()
    ctl.select(first)
    c["maybe"].click()
    assert ctl.sel == last
    assert c["maybe"].y() < c["problem"].y() == c["check"].y()
    assert c["problem"].width() + c["check"].width() > .9 * cap.strip.width()              # the whole row is theirs


def test_the_reading_choice(window):
    _app, ctl, win = window
    r = win.workspace("Capture").reading
    assert r.buttons["off"].isChecked()
    r.buttons["light"].click()
    assert ctl.text_level() == "light" and r.buttons["light"].isChecked()
    r.installed = True
    r.buttons["deep"].click()
    assert ctl.text_level() == "deep" and ctl.cfg["deep_read"]
    r.buttons["off"].click()
    assert ctl.text_level() == "off"


def test_the_pages_are_in_a_column_with_the_newest_in_view(window):
    app, ctl, win = window
    cap = win.workspace("Capture")
    win.show_workspace(0)
    app.processEvents()
    strip = cap.strip
    assert strip.height() > strip.width() * .8 and strip.geometry().left() >= 0
    first, second = (strip.visualRect(strip.model_.index(i)) for i in (0, 1))
    assert first.top() == second.top() and first.right() < second.right() <= strip.viewport().width()             # two beside each other
    strip.setFixedHeight(100)
    app.processEvents()
    ctl.select(1)
    ctl.select(max(ctl.pages))
    app.processEvents()
    last = strip.visualRect(strip.model_.index(len(strip.model_.rows) - 1))
    assert strip.viewport().rect().intersects(last)


def test_what_the_banner_says_is_not_said_again_under_the_photo(window):
    app, ctl, win = window
    cap = win.workspace("Capture")
    red = next(n for n, p in ctl.pages.items() if p["level"] == "problem")
    ctl.problem = red
    ctl.select(red)
    app.processEvents()
    assert cap.page.status.text() == "" and cap.page.view.status == ("problem", "") and cap.page.checks.text()
    ctl.problem = 0
    cap._show_page(red)
    assert cap.page.status.text()                                         # another page is in the banner: then it is said here


def test_the_buttons_for_a_page_are_with_the_page(window):
    app, ctl, win = window
    cap = win.workspace("Capture")
    win.show_workspace(0)
    for n, p in ctl.pages.items():
        p.update(level="check" if n == 2 else "ok", approved=False, ocr_status="NONE")
    ctl.select(1)
    app.processEvents()
    of = cap.of_page
    assert cap.page.isAncestorOf(of) and cap.actions.isAncestorOf(cap.reading) and not cap.actions.isAncestorOf(of)
    assert of.retake.isEnabled() and not of.keep.isEnabled()
    ctl.select(2)
    assert of.keep.isEnabled()
    of.keep.click()
    ctl._pump()
    assert ctl.pages[2]["approved"] and not of.keep.isEnabled()
    ctl.set_book("EMPTY")
    ctl._pump()
    app.processEvents()
    assert of.isHidden() and cap.actions.add.isEnabled()                       # no page, but photos can be added to the piece


def test_how_two_pages_lie_is_only_asked_when_there_are_two(window):
    app, ctl, win = window
    bar = win.workspace("Capture").actions
    one, two = (next(b for b, v in bar.lay_b if v == w) for w in ("one", "two"))
    beside, above = (b for b, _v in bar.way_b)
    win.show_workspace(0)
    app.processEvents()
    was = bar.geometry(), win.workspace("Capture").log.geometry()
    assert one.isChecked() and bar.way_w.isHidden() and bar.stepper.isHidden()
    two.click()
    app.processEvents()
    assert was == (bar.geometry(), win.workspace("Capture").log.geometry()) and bar.layout().sizeHint().width() <= bar.width()        # nothing jumps
    assert ctl.cfg["split_spread"] and beside.isChecked() and not bar.way_w.isHidden() and not bar.stepper.isHidden()
    above.click()
    assert ctl.cfg["spread_axis"] == "tb" and ctl.cfg["split_spread"]
    one.click()
    assert not ctl.cfg["split_spread"] and bar.way_w.isHidden() and bar.stepper.isHidden()
    two.click()                                                                # as it was last time
    assert ctl.cfg["split_spread"] and ctl.cfg["spread_axis"] == "tb" and above.isChecked()


def test_auto_is_one_switch_and_only_what_is_wrong_is_said(window):
    app, ctl, win = window
    cap = win.workspace("Capture")
    win.show_workspace(0)
    auto = cap.of_camera.auto
    assert auto.isChecked() and not ctl.cfg.get("manual_mode")
    auto.click()
    assert ctl.cfg["manual_mode"] and not auto.isChecked()
    ctl.set_option("manual_mode", False)                                       # changed elsewhere
    assert auto.isChecked()
    ctl.pages[1].update(level="ok", codes=[], approved=False, ocr_status="NONE", sharpness=900)
    ctl.pages[2].update(level="check", codes=["blurry"], approved=False, sharpness=5)
    cap._counts()
    ctl.select(1)
    assert cap.page.checks.text() == "" and "Sharp" in cap.page.checks.toolTip()
    ctl.select(2)
    assert "Blurry" in cap.page.checks.text() and "found" not in cap.page.checks.text()
    assert cap.chips["check"].styleSheet() and not cap.chips["hit"].styleSheet()
    app.processEvents()
