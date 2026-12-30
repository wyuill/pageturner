""""I've finished", the warning on closing with pages to take again, and the question about a second copy on Home."""
import time

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QFileDialog

from pageturner.ui.leaving_dialog import LeavingDialog


def checked(app, ctl, d):
    end = time.time() + 20
    while not d.again.isEnabled() and time.time() < end:
        ctl._pump()
        app.processEvents()
        time.sleep(.01)
    return " ".join(t for _l, t in d.results)


def flag(ctl, n):
    """Page n has to be taken again, and the others are fine."""
    for k, p in ctl.pages.items():
        p.update(level="problem" if k == n else "ok", approved=k != n)


def test_pages_to_take_again_are_named_in_every_piece_and_lead_to_the_page(window):
    app, ctl, win = window
    flag(ctl, 2)
    d = LeavingDialog(ctl, win)
    said = checked(app, ctl, d)
    assert d.results[0][0] == "problem" and "Take again" in said and "BOOK, page 2</a>" in said and "needs you" in d.heading.text()
    ctl.set_book("OTHER")                                              # the same from another piece
    ctl._pump()
    d.run()
    assert "BOOK" in checked(app, ctl, d)
    win.show_workspace(1)
    d.result.linkActivated.emit(f"BOOK|{ctl.totals()['BOOK']['problem'][0]}")
    assert d.go and d.go[0] == "BOOK" and not d.isVisible()
    win.go_to(*d.go)
    ctl._pump()
    assert (ctl.eng.prefix, ctl.sel, win.current) == ("BOOK", d.go[1], 0)


def test_the_button_stops_taking_photos_and_the_pdf_is_there(window, monkeypatch):
    app, ctl, win = window
    cap = win.workspace("Capture")
    ctl.eng.running, made = True, []
    monkeypatch.setattr(ctl, "export", lambda: made.append(1))
    monkeypatch.setattr(LeavingDialog, "exec", lambda self: self.pdf.click())
    cap.actions.refresh()
    cap.actions.done.click()
    assert made and not ctl.eng.running


def test_closing_with_pages_to_take_again_asks_first(window):
    _app, ctl, win = window
    flag(ctl, 2)
    asked = []

    def close(answer):
        win._ask_retake = lambda left: asked.append(left) or answer
        e = QCloseEvent()
        win.closeEvent(e)
        return e.isAccepted()
    assert ctl.left_to_retake() == {}                                 # nothing was photographed today: not about that
    ctl.eng.shot_in.add("BOOK")
    win.show_workspace(1)
    assert not close("stay") and asked == [{"BOOK": [2]}] and win.current == 0 and ctl.sel == 2
    ctl.set_book("OTHER")
    ctl._pump()
    assert "BOOK" in ctl.left_to_retake()                             # the piece needs not be open
    ctl.set_book("BOOK")
    ctl._pump()
    flag(ctl, 2)
    assert close("now")


def test_home_asks_once_for_a_second_folder(window, monkeypatch, tmp_path):
    app, ctl, win = window
    home = win.workspace("Home")

    def look():
        win.show_workspace(1)
        win.show_home()
        end = time.time() + 5
        while (home.looking or not home.known) and time.time() < end:
            ctl._pump()
            time.sleep(.01)
        return not home.once.isHidden()
    assert look()
    home._no_backup()
    assert home.once.isHidden() and not look()                        # not again
    ctl.cfg["backup_asked"] = False
    said = []
    monkeypatch.setattr("pageturner.ui.main_window.QMessageBox.warning", lambda *a: said.append(a[2]))
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: ctl.cfg["base_dir"])
    home._backup()
    assert said and not ctl.cfg["backup_dir"] and look()              # the same folder is no second copy
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a: str(tmp_path / "usb"))
    home._backup()
    assert ctl.cfg["backup_dir"] == str(tmp_path / "usb") and home.once.isHidden()
    end = time.time() + 10
    while not (tmp_path / "usb" / "BOOK" / "BOOK_0001.jpg").exists() and time.time() < end:
        time.sleep(.02)
    assert (tmp_path / "usb" / "BOOK" / "BOOK_0001.jpg").exists()


def test_photos_still_on_the_phone_are_copied_from_the_same_window(window, monkeypatch):
    app, ctl, win = window
    from pageturner import leaving_check
    from pageturner.ui.leaving_dialog import LeavingDialog
    from types import SimpleNamespace
    left, asked = [SimpleNamespace(prefix="BOOK", pages=[2])], []
    monkeypatch.setattr(leaving_check.not_saved, "everywhere", lambda _base: left)
    monkeypatch.setattr(ctl, "copy_again", lambda: (asked.append(1), left.clear()))
    d = LeavingDialog(ctl, win)

    def look():
        end = time.time() + 10
        while (d._files is None or not d._counted) and time.time() < end:
            ctl._pump()
            app.processEvents()
            time.sleep(.01)
    look()
    assert not d.copy.isHidden() and "BOOK page 2" in d.result.text()
    d.copy.click()
    look()
    assert asked and d.copy.isHidden() and "not saved on this computer" not in d.result.text()
