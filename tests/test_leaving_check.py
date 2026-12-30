"""The "before you leave" check: backup really identical, and what is still unresolved."""
import shutil

from pageturner import leaving_check as lc


def piece(tmp_path):
    base, backup = tmp_path / "out", tmp_path / "bak"
    for name in ("P/P_0001.jpg", "P/P_0003.jpg", "P/_originals/a.jpg", "P/_meta/P_0001.json", "_notes/P.json",
                 "P/_discarded/old.jpg", "P/_export/P.pdf"):
        f = base / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(name)
    backup.mkdir()
    return base, backup


def test_missing_and_changed_copies_are_found(tmp_path):
    base, backup = piece(tmp_path)
    bad = lc.unsaved_backups(base, backup, "P")
    assert len(bad) == 5                                     # discarded pages and exports are not required
    for src, dst in bad:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    assert lc.unsaved_backups(base, backup, "P") == []
    (backup / "P" / "P_0001.jpg").write_text("X" * len("P/P_0001.jpg"))     # same size, different content
    assert [s.name for s, _ in lc.unsaved_backups(base, backup, "P")] == ["P_0001.jpg"]


def test_report(tmp_path):
    base, backup = piece(tmp_path)
    out = lc.check(base, "", "P")
    text = " ".join(t for _l, t in out)
    assert "one place only" in text and "P has no page 2." in text
    assert not any("has no" in t for _l, t in lc.check(base, "", "Q"))                  # gaps are only looked for in the open piece
    level, said = lc.check(base, str(tmp_path / "gone"), "P")[0]
    assert level == "problem" and "cannot be found" in said


def test_every_piece_is_looked_at_and_the_open_one_comes_first():
    none = {"problem": [], "check": [], "pages": 4, "read": 4}
    found = {"A": {**none, "problem": [2]}, "B": {**none, "check": [1, 2]}, "C": {**none, "problem": [3, 4], "read": 3}, "D": none}
    (red, take, a), (amber, look, b), (_l, unread, _none) = lc.to_do(found, "C")
    assert (red, take, a) == ("problem", "Take again", [("C", [3, 4]), ("A", [2])])
    assert (amber, look, b) == ("check", "Worth a look", [("B", [1, 2])]) and "of 1 page has not" in unread
    assert lc.to_do({"D": none}) == []
    assert lc.pages([3]) == "page 3" and lc.pages([1, 2, 5]) == "pages 1-2, 5"


def test_ranges_and_gaps():
    assert lc.ranges([7, 1, 2, 3]) == "1-3, 7"
    assert lc.missing_numbers([2, 5]) == [1, 3, 4] and lc.missing_numbers([]) == []


def test_a_damaged_file_never_replaces_a_good_backup(tmp_path):
    base, backup = piece(tmp_path)
    assert lc.repair(lc.not_backed_up(base, backup)) == 0
    good = (backup / "P" / "P_0001.jpg").read_text()
    (base / "P" / "P_0001.jpg").write_text("")                    # emptied by a fault
    assert lc.repair(lc.not_backed_up(base, backup)) == 1
    assert (backup / "P" / "P_0001.jpg").read_text() == good
    (base / "P" / "P_0001.jpg").write_text("truncated")
    assert lc.repair(lc.not_backed_up(base, backup)) == 0
    kept, = (backup / "P").glob("P_0001.jpg.earlier-*")
    assert kept.read_text() == good


def test_other_pieces_lost_files_and_a_backup_inside_the_save_folder(tmp_path):
    base, backup = piece(tmp_path)
    (base / "Q").mkdir()
    (base / "Q" / "Q_0001.jpg").write_text("q")
    assert "Q_0001.jpg" in [s.name for s, _d in lc.not_backed_up(base, backup)]
    (base / "P" / "_meta" / "P_0001.json").write_text('{"original": "_originals/a.jpg"}')
    (base / "P" / "_meta" / "P_0002.json").write_text('{"original": "_originals/gone.jpg"}')
    assert lc.lost_files(base, "P") == ["P_0002.jpg", "gone.jpg"]
    text = " ".join(t for _l, t in lc.check(base, str(base), "Q", waiting=True))
    assert "not a second copy" in text and "still being saved" in text and "gone.jpg" in text              # lost in P, though Q is open
