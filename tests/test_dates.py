"""Dates found on pages, for the chronological index."""
import pytest

from pageturner import dates


@pytest.mark.parametrize("text,expected", [
    ("On 12th March 1944 the unit moved", [(1944, 3, 12)]),
    ("3 Sept. 39", [(1939, 9, 3)]),
    ("dated 6/6/44.", [(1944, 6, 6)]),
    ("01.02.1945 and 2-3-45", [(1945, 2, 1), (1945, 3, 2)]),
    ("WAR DIARY March 1945", [(1945, 3, 0)]),
    ("Aug '44", [(1944, 8, 0)]),
    ("12 March", []),                       # no year: left out
    ("map ref 123/456 and 1.2.3.4", []),
    ("31/2/44", []),                        # not a real date
    ("Marching 1944 men", []),
    ("C.2118. 12/44", []),
    ("1.4.44-30.4.44", [(1944, 4, 1), (1944, 4, 30)]),
    ("1/4/44 - 30/4/44", [(1944, 4, 1), (1944, 4, 30)]),
    ("June 6th, 1944", [(1944, 6, 6)]),
    ("March 45", [(1945, 3, 0)]),
    ("6-12 June 1944", [(1944, 6, 6), (1944, 6, 12)]),
    ("12 march 15 miles", []),
    ("ref 1-2-12", []),
])
def test_find_dates(text, expected):
    assert [d for d, _a, _b in dates.find_dates(text)] == expected


def test_index_is_in_date_order_once_per_page():
    pages = [("P", 2, [{"text": "5 May 1944"}, {"text": "again 5/5/44"}]), ("P", 1, [{"text": "June 1944 then 1 May 1944"}])]
    got = dates.index(pages)
    assert [(dates.label(d), n) for d, _p, n, *_ in got] == [("1 May 1944", 1), ("5 May 1944", 2), ("June 1944", 1)]


def test_diary_entries_take_the_only_year_on_the_page():
    page = [{"text": "WAR DIARY March 1944"}, {"text": "12 Mar  patrol out"}, {"text": "march 2 miles"}]
    got = [(dates.label(d), assumed) for d, *_, assumed in dates.index([("P", 1, page)])]
    assert got == [("March 1944", False), ("12 March 1944", True)]
    two_years = page + [{"text": "January 1945"}]
    assert all(not row[-1] for row in dates.index([("P", 1, two_years)]))
