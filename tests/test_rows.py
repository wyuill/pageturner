"""Buttons beside each other are equally tall, on every screen."""
from PySide6.QtWidgets import QAbstractButton, QPushButton, QToolButton


def uneven(root, but=()):
    """[(button, height, button beside it, height)] of the buttons of one row that are not equally tall."""
    rows, out = {}, []
    for b in root.findChildren(QAbstractButton):
        if b.isVisible() and isinstance(b, (QPushButton, QToolButton)) and b.objectName() != "tab" and b not in but:
            rows.setdefault(b.parentWidget(), []).append(b)
    for bs in rows.values():
        for i, a in enumerate(bs):
            out += [(a.text() or a.accessibleName(), a.height(), b.text() or b.accessibleName(), b.height()) for b in bs[i + 1:]
                    if abs(a.geometry().center().y() - b.geometry().center().y()) < 8 and a.height() != b.height()]
    return out


def test_buttons_beside_each_other_are_equally_tall(review):
    from pageturner.ui import theme
    app, ctl, win, rev = review
    before = app.styleSheet()
    app.setStyleSheet(theme.QSS)
    try:
        cap, big = win.workspace("Capture"), []
        for i in range(3):
            win.show_workspace(i)
            if win.workspaces[i] is rev:
                rev.find.focus()
                rev.cover_bar.show()
                rev.two_bar.show()
                rev.maybe.show()
                ctl.select(1)
                rev.start_crop()
                rev.find.show()
            tabs = getattr(win.workspaces[i], "tabs", None)
            for t in range(tabs.count() if tabs else 1):
                if tabs:
                    tabs.setCurrentIndex(t)
                app.processEvents()
                big += uneven(win, but=[b for b in cap.findChildren(QPushButton) if b.property("big")])        # the one to press next
        win.open_page([("BOOK", 1), ("BOOK", 2)], 0)
        app.processEvents()
        big += uneven(win.page_dlg)
        win.page_dlg.close()
        assert not big
    finally:
        app.setStyleSheet(before)
