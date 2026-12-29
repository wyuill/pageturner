"""Only the page as it is now, its original photo and what was discarded are kept."""
import os
import shutil

from pageturner import leftovers
from pageturner.pages import update_meta


def old(path, when):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 1000)
    os.utime(path, (when, when))
    return path


def test_old_pictures_go_and_originals_stay(tmp_path):
    base = tmp_path / "out"
    d = base / "P"
    orig = old(d / "_originals" / "P_0001.jpg", 1000)
    old(d / "P_0001.jpg", 5000)
    update_meta(str(base), "P", 1, original="_originals/P_0001.jpg")
    update_meta(str(base), "P", 2, original="_originals/P_0002.jpg")
    old(d / "_originals" / "P_0002.jpg", 9000)                                    # taken again
    earlier = old(d / "_replaced" / "P_0002_original.jpg", 2000)
    gone = [old(d / "_replaced" / "P_0001.jpg", 1100), old(d / "_replaced" / "P_0001_1.jpg", 1200), old(d / "_replaced" / "P_0002.jpg", 2100)]
    kept = [old(d / "_replaced" / "P_0002_1.jpg", 1500),                          # older than either photo of the page
            old(d / "_replaced" / "P_0003.jpg", 1500), earlier, orig, old(d / "_discarded" / "P_0004_discarded.jpg", 1)]
    undo = old(d / "_redetect_undo" / "a" / "P_0001.jpg", 1).parent
    now = old(d / "_redetect_undo" / "b" / "P_0001.jpg", 1).parent
    count, size = leftovers.clear(str(base), in_use=lambda: [now])
    assert (count, size) == (4, 4000) and not any(f.exists() for f in gone) and not undo.exists()
    assert all(f.exists() for f in kept) and now.exists() and (d / "P_0001.jpg").exists()
    for f in kept[:3]:
        f.unlink()
    leftovers.clear(str(base))
    assert not (d / "_replaced").exists() and not (d / "_redetect_undo").exists() and leftovers.clear(str(base)) == (0, 0)


def test_a_new_crop_keeps_no_old_picture_unless_it_cannot_be_made_again(window):
    from pathlib import Path
    _app, ctl, _win = window
    d = Path(ctl.cfg["base_dir"]) / "BOOK"
    ctl.eng.process("BOOK", 1, str(ctl.eng.original_of(1)), crop=False)
    assert not (d / "_replaced").exists()
    photo = ctl.eng.original_of(2)
    away = shutil.copy2(photo, d.parent / "photo.jpg")
    update_meta(ctl.cfg["base_dir"], "BOOK", 2, original=None)                    # a page from before originals were kept
    ctl.eng.process("BOOK", 2, str(away), phone_name="new.jpg")
    assert [f.name for f in (d / "_replaced").glob("*")] == ["BOOK_0002.jpg"] or len(list((d / "_replaced").glob("BOOK_0002*"))) == 1


def test_the_copies_to_undo_with_go_when_it_is_closed(window):
    from pathlib import Path
    _app, ctl, win = window
    ctl.eng.redetect([1])
    folder = Path(ctl.cfg["base_dir"]) / "BOOK" / "_redetect_undo"
    assert list(folder.glob("*/*.jpg"))
    win._ask_unsaved = lambda _n: "now"
    win.close()
    assert not folder.exists() and ctl.pages[1]["path"]
