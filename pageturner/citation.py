"""A reference you can paste into your own notes or a footnote, for the page(s) you are looking at.

The numbers are PageTurner's image numbers, not folio numbers written on the documents, so they are called "image".
"""

from pageturner.pages import ranges

DEFAULT_FORMAT = "{archive}, {reference}, {item}, {images}"
FIELDS = ("archive", "reference", "title", "item", "images")


def cite(numbers, reference, fmt=DEFAULT_FORMAT, archive="", title="", items=()):
    """fmt: comma-separated parts using {archive}, {reference}, {title}, {item}, {images}. A part whose fields are all
    empty is left out, so there are no stray commas. items: titles of the items the pages are in."""
    numbers = sorted(set(numbers))
    if not numbers:
        return ""
    values = {"archive": archive.strip(), "reference": reference.strip(), "title": title.strip(),
              "item": "; ".join(dict.fromkeys(t for t in items if t)),
              "images": f"image{'s' if len(numbers) > 1 else ''} {ranges(numbers, chr(0x2013))}"}
    parts = []
    for part in fmt.split(","):
        used = [f for f in FIELDS if "{" + f + "}" in part]
        if used and not any(values[f] for f in used):
            continue
        for f in FIELDS:                      # not str.format: a stray brace in a setting must not break copying
            part = part.replace("{" + f + "}", values[f])
        if part.strip():
            parts.append(part.strip())
    return ", ".join(parts)
