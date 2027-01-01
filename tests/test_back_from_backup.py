"""What the help says to do after losing a computer: copy the backup to a new folder, and choose that as the save folder."""
import shutil

from pageturner.ui.help import pages


def test_a_copy_of_the_backup_is_a_save_folder(window, tmp_path):
    app, ctl, win = window
    ctl.cfg["backup_dir"] = str(tmp_path / "backup")
    uid = ctl.pages[1]["uid"] or ctl.uid_map()[1]
    ctl.notes.update("BOOK", uid, 1, note="Look at this again", tags=["cover"])
    sid = ctl.new_subject("Captain Rowe", "person")
    ctl.save_finding(sid, {"date": "1945", "text": "Arrived in Bari.", "source": ctl.as_source("BOOK", 1), "place": "Bari", "tags": []})
    ctl.discard(3)
    ctl.rotate(2)
    ctl._pump()
    copied, failed = ctl.eng.sync_backup()
    assert not failed
    before = {n: (p["level"], p["rotation"]) for n, p in ctl.pages.items()}

    shutil.copytree(tmp_path / "backup", tmp_path / "new computer")
    shutil.rmtree(tmp_path / "out")
    ctl.cfg.update(base_dir=str(tmp_path / "new computer"), backup_dir="")
    ctl.set_book("")
    ctl.set_book("BOOK")
    ctl._pump()
    assert {n: (p["level"], p["rotation"]) for n, p in ctl.pages.items()} == before          # and page 3 stays discarded
    assert ctl.notes.entry("BOOK", ctl.uid_map()[1])["note"] == "Look at this again"
    assert [d["name"] for _sid, d in ctl.subjects()] == ["Captain Rowe"]
    assert any((tmp_path / "new computer" / "BOOK" / "_originals").glob("*.jpg"))


def test_the_help_names_what_is_there(window):
    from PySide6.QtWidgets import QLabel

    from pageturner.ui.settings_dialog import SettingsDialog
    _app, ctl, win = window
    page = next(html for _g, key, _t, html in pages() if key == "restore")
    labels = " ".join(w.text() for w in SettingsDialog(ctl, win).findChildren(QLabel))
    for name in ("Save pages in", "Backup copy in"):
        assert name in page and name in labels
    assert win.workspace("Review").read_all.text() in page
