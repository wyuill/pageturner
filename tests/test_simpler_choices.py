"""Words to look for that are typed in, the filters of Check photos, the search options, and the settings most people need first."""
import time
from pathlib import Path

from pageturner import wordlist


def rematched(ctl, page, status, prefix="BOOK"):
    """Whether the page gets this status: looking for the words again is done in the background."""
    end = time.time() + 5
    while time.time() < end:
        ctl._pump()
        if ctl.hub.get(prefix, page)["match"]["status"] == status:
            return True
        time.sleep(.01)
    return False


def lines(*texts):
    return {"rotation": "none", "rv": 2, "unread": [], "lines": [{"text": t, "conf": .95, "box": [.1, .1 + .05 * i, .6, .13 + .05 * i]} for i, t in enumerate(texts)]}


def settings(ctl, win):
    from pageturner.ui.settings_dialog import LISTS, SettingsDialog
    return SettingsDialog(ctl, win, LISTS)


def test_words_typed_in_settings_are_looked_for(window, tmp_path):
    _app, ctl, win = window
    ctl.cfg["backup_dir"] = str(tmp_path / "copy")
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], lines("Captain Smith of Bari", "nothing else"))
    d = settings(ctl, win)
    assert d.typed.toPlainText() == "" and d.words.text() == ""
    d.typed.setPlainText("Smith\n\n  Bari, Italy \nSmith\n")
    d._save()
    mine = wordlist.typed_path(ctl.cfg["base_dir"])
    assert wordlist.typed(mine) == ["Smith", "Bari, Italy"] == ctl.typed_words() and ctl.cfg["word_list"] == str(mine)
    assert rematched(ctl, 1, "HIT")
    assert list((tmp_path / "copy").rglob(mine.name))                             # your own work: in the backup too
    d = settings(ctl, win)
    assert d.typed.toPlainText() == "Smith\nBari, Italy" and d.words.text() == ""  # not called a list of your own
    d.typed.clear()
    d._save()
    assert ctl.cfg["word_list"] == "" and ctl.typed_words() == [] and rematched(ctl, 1, "NOLIST")


def test_a_word_added_from_the_text_needs_no_list(window):
    _app, ctl, _win = window
    assert ctl.save_word_to_list("Bari") and ctl.save_word_to_list("bari") and ctl.save_word_to_list("Lecce")
    assert ctl.typed_words() == ["Bari", "Lecce"]


def test_a_list_of_your_own_and_words_typed_in(window, tmp_path):
    _app, ctl, win = window
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], lines("Captain Smith of Bari"))
    ctl.look_for(["Smith"])
    own = tmp_path / "mine.csv"
    own.write_text("term,strength\nLecce,HIT\n", encoding="utf-8")
    d = settings(ctl, win)
    d.words.setText(str(own))
    d._save()
    assert ctl.own_list() == str(own) and ctl.typed_words() is None and rematched(ctl, 1, "NONE")
    d = settings(ctl, win)
    assert d.typed.toPlainText() == "" and d.words.text() == str(own)
    d.typed.setPlainText("Bari")                                                 # added to the list of your own
    d._save()
    assert "Bari" in own.read_text(encoding="utf-8") and rematched(ctl, 1, "HIT")
    own.rename(tmp_path / "elsewhere.csv")
    assert not ctl.save_word_to_list("Rome") and ctl.own_list() == str(own)       # not quietly put in another list
    d = settings(ctl, win)
    d.words.clear()                                                              # no list of your own any more: the words typed in are back
    d._save()
    assert ctl.typed_words() == ["Smith"] and rematched(ctl, 1, "HIT")


def test_words_typed_in_go_along_to_another_save_folder(window, tmp_path):
    _app, ctl, _win = window
    ctl.look_for(["Smith"])
    ctl.cfg["base_dir"] = str(tmp_path / "other")
    wordlist.save_typed(wordlist.typed_path(ctl.cfg["base_dir"]), ["Rome"])
    assert ctl.typed_words() == ["Smith"] and ctl.look_for(["Smith"])
    assert ctl.typed_words() == ["Smith", "Rome"] and ctl.cfg["word_list"].startswith(str(tmp_path / "other"))


def test_settings_show_what_most_people_need_first(window):
    app, ctl, win = window
    from pageturner.ui.settings_dialog import MORE, SettingsDialog
    d = SettingsDialog(ctl, win)
    d.show()
    app.processEvents()
    assert MORE <= set(d.w)                                                       # each name in the list is a setting
    assert d.w["auto_crop"].isVisible() and not any(d.w[k].isVisible() for k in MORE)
    saving = d.sections[0]
    saving.more.click()
    assert d.w["crop_margin"].isVisible() and not d.w["adb_path"].isVisible()
    d.q.setText("adb")                                                           # found without opening anything
    assert d.w["adb_path"].isVisible() and not d.w["crop_margin"].isVisible()
    d.q.clear()
    assert d.w["crop_margin"].isVisible() and not d.w["adb_path"].isVisible()
    saving.more.click()
    assert not d.w["crop_margin"].isVisible() and not saving.bar.isHidden()
    was = ctl.cfg["crop_margin"]
    d._save()
    assert ctl.cfg["crop_margin"] == was                                          # out of sight, but saved as it was


def test_the_filters_of_check_photos_count_their_pages(window):
    app, ctl, win = window
    win.show_workspace(1)
    rev = win.workspace("Review")
    for n, p in ctl.pages.items():
        p.update(level="problem" if n == 2 else "ok", approved=n != 2, ocr_status="NONE")
    rev._counts()
    red, amber = ctl.issues()
    assert rev.fgroup.button(1).text() == "Retake 1" and not rev.fgroup.button(3).isEnabled()
    assert rev.look.text() == f"{len(red + amber)} page to look at: next" and not rev.look.isHidden()
    rev.look.click()
    assert ctl.sel == 2
    rev.fgroup.button(1).click()
    assert rev.grid.model_.rows == [2]
    assert not rev.other["unread"][0].isEnabled()                                # there are none
    rev._filter("unread")
    assert rev.others.isChecked() and rev.others.text() == "Unread" and rev.grid.model_.filter == "unread"
    rev.fgroup.button(0).click()
    assert rev.others.text() == "More" and not rev.others.isChecked() and len(rev.grid.model_.rows) == len(ctl.pages)
    ctl.pages[2].update(level="ok", approved=True)
    ctl.page_updated.emit(2)
    rev._counts()
    assert rev.look.isHidden() and rev.fine.text() == "No page needs a look"
    app.processEvents()


def test_the_pdf_is_made_from_check_photos(window):
    _app, ctl, win = window
    win.show_workspace(1)
    pdf = win.workspace("Review").pdf
    assert pdf.isEnabled()
    pdf.click()
    end = time.time() + 20
    while not list(Path(ctl.cfg["base_dir"]).rglob("*.pdf")) and time.time() < end:
        ctl._pump()
        time.sleep(.02)
    assert list(Path(ctl.cfg["base_dir"]).rglob("*.pdf"))


def test_search_options_say_when_they_are_changed_and_all_pieces_is_offered(window):
    app, ctl, win = window
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], lines("Captain Smith"))
    ctl.hub.add("OTHER", 1, ctl.pages[1]["path"], lines("Major Jones"))
    win.show_workspace(2)
    tab = win.workspace("Analysis").search
    win.workspace("Analysis").tabs.setCurrentWidget(tab)
    assert tab.meanings.isHidden() and tab.more.text() == "More options"
    tab.more.click()
    assert tab.meaning.isVisible()
    tab.date.slider.setValue(tab.date.slider.value() + 1)
    tab.meaning.setChecked(False)
    tab.more.click()
    assert tab.more.text() == "More options (2 changed)" and tab.meanings.isHidden()
    tab.q.setText("Smith")
    tab._show()
    assert tab.keys and tab.wider.isHidden()
    tab.q.setText("Jones")
    tab._show()
    assert not tab.keys and not tab.wider.isHidden()
    tab.wider.click()
    assert tab.all.isChecked() and tab.keys == [("OTHER", 1)] and tab.wider.isHidden()
    app.processEvents()
