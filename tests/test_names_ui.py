"""The Names, Network and Translation tabs, search by meaning, and their settings, in the real window."""
import csv

from test_names import page


def fill(ctl):
    for n, p in {1: page("Capt. J. Smith at 13 Corps 6 June 1944"), 2: page("Major J. Smith 20 June 1944", deep=["Capt. X. Invented"]),
                 3: page("XIII Corps 1 July 1944")}.items():
        ctl.hub.add("BOOK", n, ctl.pages[n]["path"], p["ocr"])
        ctl.hub.pages[("BOOK", n)]["deep"] = {"lines": [{**l, "chunk": 0} for l in p["deep"]["lines"]], "chunks": [{"band": [0, 0.97, 1, 1]}]}
    ctl.names.stop()                      # so that only the test runs it
    ctl.names.stopping, ctl.names.tools, ctl.names.gaz, ctl.names.finder = False, "test", None, None
    ctl.names.run_once()
    ctl._pump()


def open_tab(win, name):
    win.show_workspace(2)
    analysis = win.workspace("Analysis")
    tab = getattr(analysis, name)
    analysis.tabs.setCurrentWidget(tab)
    tab.refresh()
    return tab


def listed(tab):
    return {tab.table.item(r, 0).text(): int(tab.table.item(r, 1).text()) for r in range(tab.table.rowCount())}


def test_names_tab_lists_corrects_undoes_and_saves(window, tmp_path):
    app, ctl, win = window
    fill(ctl)
    tab = open_tab(win, "names")
    assert listed(tab) == {"J. Smith": 2, "13 Corps": 2, "6 June 1944": 1, "20 June 1944": 1, "1 July 1944": 1}
    tab.doubtful.setChecked(True)
    assert "X. Invented" in listed(tab)
    tab.doubtful.setChecked(False)
    tab.q.setText("smith")
    tab.refresh()
    assert list(listed(tab)) == ["J. Smith"]
    tab.table.selectRow(0)
    assert tab.keys == [("BOOK", 1), ("BOOK", 2)]
    tab._open("open:1")
    assert win.page_dlg.isVisible()
    win.page_dlg.close()

    from pageturner.ui.workspaces.names_tabs import CorrectionsDialog, write_csv
    write_csv(tmp_path / "names.csv", tab._wanted())
    rows = list(csv.DictReader(open(tmp_path / "names.csv", encoding="utf-8-sig")))
    assert [(r["name"], r["page"]) for r in rows] == [("J. Smith", "1"), ("J. Smith", "2")]

    name = tab.shown[0][0]
    from pageturner.entities import form_key
    tab.correct({form_key("person", f): "" for f in name.forms}, "removed")
    ctl.names.run_once()
    tab.refresh()
    assert not listed(tab)
    d = CorrectionsDialog(tab)
    d.list.selectAll()
    d._back()
    ctl.names.run_once()
    tab.refresh()
    assert list(listed(tab)) == ["J. Smith"] and not ctl.names.store.corrections()


def test_network_tab_draws_and_follows_the_sliders(window):
    app, ctl, win = window
    fill(ctl)
    tab = open_tab(win, "network")
    assert "Untick" in tab.info.text()                           # one piece: nothing is shared yet
    tab.docs.setCurrentIndex(2)                                  # pages as documents
    tab.date.slider.setValue(0)
    tab.refresh()
    labels = lambda: {i.node["label"] for i in tab.view.items_.values() if i.node["kind"] != "document"}      # noqa: E731
    assert labels() == {"J. Smith", "13 Corps"}
    tab.date.slider.setValue(2)
    tab.refresh()
    assert labels() == {"J. Smith", "13 Corps", "6 Jun \u2013 1 Jul 1944"} and ctl.cfg["names_date_size"] == "month"
    tab.kinds["person"].setChecked(False)
    tab.refresh()
    assert labels() == {"13 Corps", "6 Jun \u2013 1 Jul 1944"}
    corps = next(k for k, i in tab.view.items_.items() if i.node["label"] == "13 Corps")
    tab.view.choose(corps)
    assert "13 Corps" in tab.title.text() and tab.keys == [("BOOK", 1), ("BOOK", 3)]
    tab.find.setText("1 jul")
    tab._find()
    assert "1 Jul 1944" in tab.title.text()
    tab.mode.setCurrentIndex(1)
    tab.refresh()
    assert not tab.docs_shown and len(tab.view.lines) == 1       # both on pages 1 and 3
    tab.view.grab()                                              # paints without errors


def test_search_by_meaning(window):
    app, ctl, win = window
    fill(ctl)
    tab = open_tab(win, "search")
    tab.fuzzy.setChecked(False)
    tab.q.setText("June 1944")
    tab.meaning.setChecked(False)
    tab.refresh()
    assert tab.keys == [("BOOK", 1), ("BOOK", 2)]
    tab.meaning.setChecked(True)
    tab.date.slider.setValue(0)                                  # June only
    tab.refresh()
    assert ("BOOK", 3) not in tab.keys
    tab.date.slider.setValue(1)                                  # give or take a week: 1 July too
    tab.refresh()
    assert ("BOOK", 3) in tab.keys
    tab.q.setText("13th Corps")
    tab.refresh()
    assert sorted(tab.keys) == [("BOOK", 1), ("BOOK", 3)]


def test_translation_is_sent_only_after_you_agree(window, monkeypatch):
    app, ctl, win = window
    from pageturner import secret
    from pageturner import translate as tr
    from PySide6.QtWidgets import QMessageBox
    fill(ctl)
    ctl.hub.add("BOOK", 1, ctl.pages[1]["path"], page("Il comando della divisione non è nella città ma le truppe sono con gli alleati.")["ocr"])
    tab = open_tab(win, "translation")
    assert tab.pages.count() == 1 and "Italian" in tab.pages.item(0).text()
    assert not tab.local.isEnabled()                             # Italian is not one of the languages on this computer
    sent, asked = [], []
    monkeypatch.setattr(tr, "deepl", lambda texts, key: sent.append(texts) or (["The command."] * len(texts), "it"))
    monkeypatch.setattr(QMessageBox, "information", lambda *a: asked.append("key"))
    tab.online.click()
    assert asked == ["key"] and not sent                         # no key yet
    monkeypatch.setattr(secret, "load", lambda _n: "k:fx")
    monkeypatch.setattr(QMessageBox, "question", lambda *a: asked.append("send") or QMessageBox.StandardButton.No)
    tab.online.click()
    assert asked == ["key", "send"] and not sent and not tab.busy
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    tab.online.click()
    import time
    end = time.time() + 10
    while tab.busy and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    assert len(sent) == 1 and "The command." in tab.list.toPlainText() and "translated" in tab.pages.item(0).text()


def test_download_button_reports_a_failure(window, monkeypatch):
    app, ctl, win = window
    import time

    from pageturner import language_models

    def fail(*_a):
        raise OSError("no internet")
    monkeypatch.setattr(language_models, "install", fail)
    tab = open_tab(win, "names")
    assert tab.install.isVisible() and "MB" in tab.install.btn.text()
    tab.install.btn.click()
    end = time.time() + 10
    while ctl.installing and time.time() < end:
        ctl._pump()
        time.sleep(0.01)
    assert "no internet" in tab.install.label.text() and tab.install.btn.isEnabled()


def test_names_settings_and_key_are_saved(window):
    app, ctl, win = window
    from pageturner import secret
    from pageturner.ui.settings_dialog import SettingsDialog
    d = SettingsDialog(ctl, win)
    d.deepl.setText("abc:fx")
    d.w["find_names"].setChecked(False)
    d._save()
    assert secret.load("deepl") == "abc:fx" and "abc:fx" not in str(ctl.cfg) and not ctl.names.enabled
