"""What can be done with a page that has no button of its own: in the "..." under the photo in Check photos, and in the menu of a
page's small picture (filmstrip.py), so that the two cannot come to differ."""
from pageturner.ui import icons
from pageturner.ui.split_dialog import split


def add_rare(menu, ctl, n, parent):
    """Split, join, the crop to the whole open file, and reading again, as far as they apply to page n of the open piece."""
    p = ctl.page(n) or {}
    if ctl.cfg.get("crop_sheet") or p.get("how") == "sheet":             # otherwise it is the same as finding the edges
        menu.addAction(icons.icon("expand"), "Crop to the whole open file", lambda: ctl.recrop(n, whole_file=True))
    if ctl.can_split(n):
        menu.addAction(icons.icon("page_tb"), "Split into two pages\u2026", lambda: split(ctl, n, parent))
    if ctl.can_join(n):
        menu.addAction(icons.icon("page1"), "Make it one page again", lambda: ctl.join_page(n))
    menu.addAction(icons.icon("text"), "Read the text again", lambda: ctl.reread(n))


def add_discard(menu, discard):
    menu.addAction(icons.icon("delete"), "Discard page", discard)
