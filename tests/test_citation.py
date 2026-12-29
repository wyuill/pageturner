"""Citations for the pages being looked at."""
from pageturner.citation import cite
from pageturner.pages import half, ranges


def test_ranges():
    assert ranges([9, 3, 5, 4, 4], "\u2013") == "3\u20135, 9"


def test_full_and_partial_citations():
    assert cite([4, 5], "WO 170/692", archive="TNA", items=["War Diary", "War Diary"]) == \
        "TNA, WO 170/692, War Diary, images 4\u20135"
    assert cite([7], "WO 170/692") == "WO 170/692, image 7"
    assert cite([], "X") == ""


def test_own_format_and_stray_braces():
    assert cite([1], "R", fmt="{reference} ({title}), {images}, {oops", title="Diary") == "R (Diary), image 1, {oops"


def test_halves_of_a_photo_split_later():
    assert cite([half(3, 1)], "X").endswith("image 3_1") and cite([2, half(3, 1), half(3, 2), 4], "X").endswith("images 2\u20134")
