"""What the warnings on a page are, how serious, what to say about each, and which of them count."""
from pageturner import page_detect as pd

# Plain-English messages. Every problem says what to do about it.
PROBLEM_TEXT = {
    "covered": "A hand is over the page - move it away and retake",
    "copy_failed": "The photo is still only on the phone - check the cable, then copy it again",
    "file_failed": "The photo could not be read from its folder - check that it is there, then copy it again",
    "unreadable": "The photo could not be opened - copy it again, or retake",
    "processing": "Something went wrong saving this page - copy it again, or retake",
    "spread_cut": "The facing page in this photo is cut off - retake both pages",
}
CHECK_TEXT = {
    "blurry": "Text looks blurry - hold still and retake, or keep it if it reads fine",
    "duplicate": "Looks the same as the last page - did the page turn? Retake or keep",
    "not_found": "Couldn't find the page edges - the whole photo was saved",
    "uneven": "The page outline is very ragged - check nothing is covering it",
    "two_pages": "Looks like two pages in one photo - split it in Check photos, or keep it if it is one page",
}


def page_level(codes):
    if any(c.startswith("cut_") or c in PROBLEM_TEXT for c in codes):
        return "problem"
    return "check" if codes else "ok"


FAILED_CODES = ("copy_failed", "file_failed", "unreadable", "processing")    # the new photo did not become a page


def keeps_whole(meta):
    """True if this page is uncropped on purpose. Pages from 0.1 do not say: an uncropped page whose edges were
    not found was not a choice, any other uncropped one is left as it is."""
    return meta.get("whole", not meta.get("cropped", True) and "not_found" not in (meta.get("codes") or []))


def cropped_by_hand(meta):
    """True if you chose how this page is cropped: its corners, the whole photo, or the whole open file."""
    return bool(meta.get("manual_quad") or meta.get("whole_file") or keeps_whole(meta))


def code_family(code):
    """"cut_left" and "cut_top" are both "cut"; other codes are their own family."""
    return code.split("_")[0] if code.startswith(("cut_", "edge_")) else code


def piece_rules(codes, settings):
    """The warnings that count for a piece: "loose sheets" relaxes the outline checks, and warnings the user has
    said are fine for this piece are left out."""
    out = list(codes)
    if settings.get("loose_sheets"):
        out = [c for c in out if not c.startswith(("cut_", "edge_")) and c not in ("uneven", "spread_cut")]
    ignore = set(settings.get("ignore") or [])
    if "cut" in ignore:
        ignore.add("spread_cut")
    return [c for c in out if code_family(c) not in ignore]


def advice_for(codes, rot=0):
    """The one most useful sentence for a set of problem codes."""
    if "covered" in codes:                      # a hand in the way is the thing to fix first
        return PROBLEM_TEXT["covered"]
    for c in codes:
        if c in PROBLEM_TEXT:
            return PROBLEM_TEXT[c]
    cut = [c[4:] for c in codes if c.startswith("cut_")]
    if cut:
        return pd.advice(cut, rot) + " and retake"
    edge = [c[5:] for c in codes if c.startswith("edge_")]
    for c in codes:
        if c in CHECK_TEXT:
            return CHECK_TEXT[c]
    return pd.edge_advice(edge, rot) if edge else ""
