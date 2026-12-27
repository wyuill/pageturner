"""Markdown in what you type: headings, lists, **bold**, tables and links.

Notes are also full of things that only look like Markdown: "12. Smith" in a list that starts at 12, "19. 4. 44", "5*6", "[sic](?)", a
line of dashes under a name. Read strictly, Markdown would give these other numbers, run lines together, or leave words out. So before
Qt is given the text, whatever is not plainly meant as Markdown is marked to be shown as it was typed."""
import re

LINE = "\u2028"                                          # a new line within a paragraph, for places where Qt would start a new list item
GAP = "\u00a0"
_FENCE = re.compile(r"\s{0,3}(```+|~~~+)")
_RULE = re.compile(r"\s*([-*])\1{2,}\s*$")            # not ____, which is a blank to be filled in
_BLANK = re.compile(r"\s*_+\s*$")
_MARKS = re.compile(r"\\.|\*+|(?<!\w)_+|_+(?!\w)")        # what could start or end bold or italics
_UNDERLINE = re.compile(r"\s*(-{1,2}|=+)\s*$")           # under a line of text these would make a heading of it
_TICK = re.compile(r"\[[ xX]\] ")
_HEADING = re.compile(r"\s{0,3}(#\s+(?!\d)|#{2,6}\s+)\S")    # "# 4 Commando" is number 4
_QUOTE = re.compile(r"\s*>(?!\s*[\d=])")                  # "> 100 men" is more than
_ITEM = re.compile(r"(\s*)(?:([-*])(?!\s+=)|(\d{1,9})([.)]))(\s+)(\S.*)$")      # "+ 2 officers" is a sum, "* = wounded" a key
_FIGURE_NEXT = re.compile(r"\d+\s*[./)]")                # "1. 4. 44" is a date, not the first of a list
_TABLE_LINE = re.compile(r"\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$|\s*\|\s*:?-+:?\s*\|\s*$")
_CODE = re.compile(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)|https?://[^\s<>()\[\]\"\u201d]+")      # and web addresses, left as they are
_KEPT = re.compile("[\ue000-\uf8ff]")
ESCAPABLE = "*_#[]()~`>+-.!|"


def _words(text):
    """The text within a line, with what is not Markdown marked to be shown as typed."""
    kept = []                                            # code and web addresses: a letter no one types stands in for each meanwhile

    def keep(m):
        kept.append(m.group())
        return chr(0xE000 + len(kept) - 1)
    if _KEPT.search(text):
        return _safe(text)
    return _KEPT.sub(lambda m: kept[ord(m.group()) - 0xE000], _safe(_CODE.sub(keep, text)))


def _safe(t):
    def slash(m):                                        # C:\new\*.jpg has no escapes in it, but \* on its own is one
        i = m.start()
        before, after = t[i - 1:i], t[i + 1:i + 2]
        return "\\" if after and after in ESCAPABLE and not re.match(r"[\w:\\]", before) else "\\\\"
    t = re.sub(r"\\", slash, t)
    t = _emphasis(t)
    t = re.sub(r"(?<![~\\])~(?!~)", r"\\~", t)           # ~1944; only ~~ strikes out
    t = re.sub(r"&(?=#?\w+;)", r"\\&", t)
    t = re.sub(r"!(?=\[)", r"\\!", t)                    # no pictures: nothing is fetched because of what a note says
    # brackets are only for links: "[1]: WO 169" would be left out altogether, and "[sic](?)" would lose its question mark
    return re.sub(r"(?<!\\)\[(?![^\[\]]*\]\((mailto:|[\ue000-\uf8ff]))", r"\\[", t, flags=re.I)


def _emphasis(t):
    """Mark every * and _ that is not one of a pair round some words: "5*6", "Smith(*)", "*.*", "Jones*"."""
    marks, pairs, waiting = [m for m in _MARKS.finditer(t) if m[0][0] != "\\"], set(), []
    for m in marks:
        before, after = t[m.start() - 1:m.start()], t[m.end():m.end() + 1]
        if len(m[0]) > 3:
            continue
        ends = before and not before.isspace() and not re.match(r"\w", after)
        begin = next((k for k in range(len(waiting) - 1, -1, -1) if waiting[k][0] == m[0]), None) if ends else None
        if begin is not None and re.search(r"[^\W_]", t[waiting[begin].end():m.start()]):
            pairs |= {waiting[begin].start(), m.start()}
            del waiting[begin:]
        elif after and not after.isspace() and not re.match(r"\w", before) and re.match(r"[^\W_]|[\"'\u2018\u201c(\[\u00a3*_\\\ue000-\uf8ff]", after):
            waiting.append(m)
    out, at = [], 0
    for m in marks:
        out += [t[at:m.start()], m[0] if m.start() in pairs else "".join("\\" + c for c in m[0])]
        at = m.end()
    return "".join(out) + t[at:]


def _indent(line):
    """A line's leading spaces, kept (four of them would make it program code)."""
    text = line.lstrip()
    return GAP * len(line[:len(line) - len(text)].expandtabs(4)) + text


def prepare(text):
    """The text to give Qt, for a whole note or write-up."""
    lines, out = text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), []
    fence, in_list, runs = "", False, {}                 # runs: {indent of a numbered list: (the number that comes next, where its text starts)}
    i = 0

    def apart():
        if out and out[-1].strip():
            out.append("")
    while i < len(lines):
        line = lines[i].rstrip()
        i += 1
        after = lines[i] if i < len(lines) else ""
        if fence:
            out.append(line)
            if line.strip().startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
                out.append("")
            continue
        if not line:
            out.append("")
            continue
        m = _FENCE.match(line)
        if m and any(x.strip().startswith(m[1]) for x in lines[i:]):
            fence, in_list = m[1], False
            apart()
            out.append(line)
            continue
        if "|" in line and _TABLE_LINE.match(after):
            apart()
            out += [_words(line.strip()), after.strip()]
            i += 1
            while i < len(lines) and "|" in lines[i]:
                out.append(_words(lines[i].strip()))
                i += 1
            out.append("")
            in_list, runs = False, {}
            continue
        if _RULE.match(line):
            apart()
            out += ["***", ""]
            in_list, runs = False, {}
            continue
        if _HEADING.match(line):
            apart()
            out += [re.sub(r"(\s)(#+)$", r"\1\\\2", _words(line.strip())), ""]
            in_list, runs = False, {}
            continue
        if _QUOTE.match(line):
            if out and out[-1].strip() and not out[-1].startswith(">"):
                out.append("")
            quoted = line.lstrip()[1:].strip()
            out.append(f"> {inline(quoted)}  " if quoted else ">")
            in_list, runs = False, {}
            continue
        m = _ITEM.match(line)
        if m:
            depth, number = len(m[1].expandtabs(4)), int(m[3]) if m[3] else None
            depth = next((d for d, (_n, inner) in runs.items() if d <= depth < inner), depth)         # not far enough in to be a list within it
            if number is None or (number == runs.get(depth, (1,))[0] and not _FIGURE_NEXT.match(m[6])):
                if not in_list:
                    apart()
                runs = {d: n for d, n in runs.items() if d < depth}
                if number is not None:
                    runs[depth] = number + 1, depth + len(m[3]) + 2
                out.append(f"{' ' * depth if in_list else ''}{m[2] or m[3] + m[4]} {m[6][:4] + inline(m[6][4:]) if _TICK.match(m[6]) else inline(m[6])}")
                in_list = True
                continue
        # an ordinary line
        words = inline(line.strip())
        inside = line[0] in " \t"
        if in_list and inside and out[-1].strip():
            out[-1] += LINE + words
        elif in_list and inside:
            out.append(line[:len(line) - len(line.lstrip())].expandtabs(4) + words)
        else:
            if in_list or (out and out[-1].startswith(">")):
                apart()
            in_list, runs = False, {}
            out.append(_indent(line)[:len(line[:len(line) - len(line.lstrip())].expandtabs(4))] + words + ("  " if after.strip() else ""))
    return "\n".join(out)


def inline(text):
    """The same for a pin, or a cell of a table: bold, italics and links, but a line that starts with "3." or "-" is left alone."""
    out = []
    for line in text.replace("\r\n", "\n").split("\n"):
        t = _words(line.rstrip())
        lead = len(t) - len(t.lstrip())
        gap, t = GAP * len(t[:lead].expandtabs(4)), t[lead:]
        if _RULE.match(t) or _BLANK.match(t) or _UNDERLINE.match(t) or _TABLE_LINE.match(t):
            t = re.sub(r"([-_*=|])", r"\\\1", t.replace("\\", ""))
        elif re.match(r"([-+*]|#{1,6})(\s|$)|>|```|~~~", t):
            t = "\\" + t
        else:
            t = re.sub(r"^(\d+)([.)])(?=\s|$)", r"\1\\\2", t)
        out.append(gap + t)
    return "  \n".join(out)


# ---------------------------------------------------------------- the buttons above a box
_LEAD = re.compile(r"\s*(?:(?:[-*]|\d{1,9}[.)]|#{1,6}|>)\s+)?")
TABLE = "| Date | Event |\n|---|---|\n|  |  |"


def mark(text, a, b, what):
    """What a button does to the text with a:b selected: (text, a, b). what: "bold", "italic", "heading", "list", "numbers", "link" or
    "table". Pressed again, the first five take away what they put there."""
    if what in ("bold", "italic"):
        return _pair(text, a, b, "**" if what == "bold" else "*")
    if what == "link":
        words = text[a:b]
        if re.match(r"(https?://|mailto:)\S+$", words):
            return f"{text[:a]}[]({words}){text[b:]}", a + 1, a + 1
        return f"{text[:a]}[{words}](https://){text[b:]}", *((a + len(words) + 3, a + len(words) + 11) if words else (a + 1, a + 1))
    start, end = text.rfind("\n", 0, a) + 1, text.find("\n", max(a, b - 1) if b > a else b)
    end = len(text) if end < 0 else end
    if what == "table":
        put = ("\n" if text[start:end].strip() else "") + TABLE
        at = end if text[start:end].strip() else start
        a = at + put.index("Date")
        return text[:at] + put + text[end:], a, a + 4
    lines = text[start:end].split("\n")
    kinds = {"heading": r"#{1,6}\s+", "list": r"[-*]\s+", "numbers": r"\d{1,9}[.)]\s+"}
    full = [l for l in lines if l.strip()]
    off, out, k = bool(full) and all(re.match(r"\s*" + kinds[what], l) for l in full), [], 0
    for l in lines:
        if not l.strip() and len(lines) > 1:
            out.append(l)
            continue
        gap, k = l[:len(l) - len(l.lstrip())], k + 1
        words = re.sub(r"^(?:%s|%s|%s)" % tuple(kinds.values()), "", l.strip() + (" " if not l.strip() else ""))
        sign = "" if off else "- " if what == "list" else f"{k}. " if what == "numbers" else "## " if words[:1].isdigit() else "# "
        out.append((gap if what != "heading" else "") + sign + words.rstrip())
    new = "\n".join(out)
    if a == b:                                           # the cursor stays by the same letter
        a = b = start + max(0, len(new) - (end - a))
        return text[:start] + new + text[end:], a, b
    return text[:start] + new + text[end:], start, start + len(new)


def _pair(text, a, b, sign):
    if a == b:                                           # the word the cursor is in
        while a and re.match(r"\w", text[a - 1]):
            a -= 1
        while b < len(text) and re.match(r"\w", text[b]):
            b += 1
        if a == b:
            return text[:a] + sign * 2 + text[a:], a + len(sign), a + len(sign)
    n = len(sign)
    stars = lambda t: len(t) - len(t.lstrip("*"))
    has = (lambda k: k in (1, 3)) if n == 1 else (lambda k: k >= 2)
    before, after = stars(text[:a][::-1]), stars(text[b:])
    if has(before) and has(after):
        return text[:a - n] + text[a:b] + text[b + n:], a - n, b - n
    out, pieces = [], text[a:b].split("\n")
    lead = 0 if a and text[a - 1] != "\n" else None
    inner = [(l, len(l) - len(l.lstrip()) if k == 0 and lead == 0 else _LEAD.match(l).end()) for k, l in enumerate(pieces)]
    full = [l[i:].rstrip() for l, i in inner if l[i:].strip()]
    off = bool(full) and all(len(w) > 2 * n and has(stars(w)) and has(stars(w[::-1])) for w in full)
    for l, i in inner:
        w = l[i:].rstrip()
        out.append(l if not w else l[:i] + (w[n:-n] if off else sign + w + sign) + l[i + len(w):])
    new = "\n".join(out)
    return text[:a] + new + text[b:], a, a + len(new)


def next_item(before):
    """After Enter in a list: what the next line starts with, or "" to end the list (an item with nothing in it), or None if it is not a
    list. before: the text up to the cursor."""
    lines = before.split("\n")
    m = re.match(r"(\s*)(?:([-*])|(\d{1,9})([.)]))\s(.*)$", lines[-1])
    if not m:
        return None
    if m[3]:                                             # "12. Smith" is only an item if the list began at 1
        for k, l in zip(range(int(m[3]) - 1, 0, -1), reversed([""] * int(m[3]) + lines[:-1])):
            if not re.match(rf"\s*{k}[.)]\s", l):
                return None
        if int(m[3]) == 0 or int(m[3]) == 1 and _FIGURE_NEXT.match(m[5]):
            return None
    return "" if not m[5].strip() else m[1] + (f"{m[2]} " if m[2] else f"{int(m[3]) + 1}{m[4]} ")
