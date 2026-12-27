"""What you have found out, about a person, a place, a period or anything else (a subject): a write-up, and a table of findings, each with
its date and its source. A source is a page here, or anything you type (a book, a file elsewhere).

One file per subject, _findings/<id>.json, kept safe as your notes are (own_files.py). Beside it is a copy to read without PageTurner,
<name>.md. Pages are remembered by their permanent id (see notes.py), so a source still finds its page if the page's number changes."""
import csv
import re
import time
from datetime import date
from pathlib import Path

import dates
from own_files import OwnFiles, new_id
from pages import replace_file
from settings import safe_prefix

KINDS = {"person": "Person", "place": "Place", "org": "Organisation", "period": "Period", "tag": "Tag", "other": "Something else"}
CSV_COLS = ["subject", "date", "finding", "source", "piece", "page", "tags"]
_RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.I)        # names Windows does not allow for a file
_OLD = re.compile(r"(?:(\d{1,2})(?:st|nd|rd|th)?\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(1[5-7]\d\d)(?!\d)", re.I)      # before 1800
_YEAR = re.compile(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)")
COPY_NOTE = "*PageTurner made this copy and replaces it whenever something changes. Make changes in PageTurner, not here.*"


def _blank():
    return {"version": 1, "name": "", "kind": "other", "link": None, "text": "", "findings": [], "left_out": [], "copy": "", "old_copies": [], "created": ""}


def one_line(text):
    return " ".join(str(text).split())


def sort_key(text):
    """What a finding's date is put in order by, or None if no date can be made out in it. A month or a year goes before the days in it."""
    text = one_line(text)
    when = dates.parse(text)
    if when:
        return when[0], -when[1]
    found = dates.find_dates(text)
    if found:
        first, last = dates.span(found[0][0])
        return first, -last
    old, year = _OLD.search(text), _YEAR.search(text)
    try:
        if old:
            key = int(old[3]), "janfebmaraprmayjunjulaugsepoctnovdec".index(old[2].lower()) // 3 + 1, int(old[1] or 0)
            first, last = dates.span(key)
            return first, -last
    except ValueError:                                       # 31 February
        pass
    return (date(int(year[1]), 1, 1).toordinal(), -date(int(year[1]), 12, 31).toordinal()) if year else None


def matches(d, words):
    """Whether all the words are somewhere in a subject: its name, write-up, findings, sources or tags."""
    text = "\n".join([d["name"], d["text"], *(" ".join((r["date"], r["text"], r["source"].get("cite", ""), *r["tags"])) for r in d["findings"])]).casefold()
    return all(w in text for w in words.casefold().split())


def in_order(rows):
    """Findings by date; those without one PageTurner knows come last, as they were added."""
    keys = [sort_key(r["date"]) for r in rows]
    return [r for _k, _i, r in sorted(((k is None, *(k or (0, 0))), i, r) for i, (k, r) in enumerate(zip(keys, rows)))]


class FindingsStore(OwnFiles):
    def folder(self):
        return Path(self.cfg["base_dir"]) / "_findings"

    def path(self, sid):
        return self.folder() / f"{sid}.json"

    def ids(self):
        root = self.folder()
        return sorted(f.stem for f in root.glob("*.json")) if root.exists() else []

    def get(self, sid):
        """A subject. Treat it as read-only: change it through edit()."""
        return self.load(self.path(sid), _blank(), "your findings")

    def readable(self, sid):
        self.get(sid)
        return self.known(self.path(sid))

    def edit(self, sid):
        """with store.edit(id) as doc: ... An OSError if there is no such subject (another save folder was chosen, say): one that is gone
        must not come back with only what was typed last."""
        if not self.path(sid).exists():
            raise OSError("it is no longer in the save folder")
        return self.change(self.path(sid), _blank(), "your findings")

    def find(self, name, but=None):
        """The id of the subject with this name (capitals do not matter), or None."""
        name = one_line(name).casefold()
        return next((s for s in self.ids() if s != but and one_line(self.get(s)["name"]).casefold() == name), None)

    def create(self, name, kind="other", link=None):
        """Returns the new subject's id."""
        sid = new_id()
        with self.change(self.path(sid), _blank(), "your findings") as d:
            d.update(name=one_line(name), kind=kind if kind in KINDS else "other", link=link, created=time.strftime("%Y-%m-%d"))
        return sid

    def update(self, sid, **fields):
        """Change these fields only. Returns whether it was saved."""
        with self.edit(sid) as d:
            d.update(fields)
        now = self.get(sid)
        return all(now[k] == v for k, v in fields.items())

    # ------------------------------------------------------------ findings
    def save_row(self, sid, row):
        """Add a finding, or change the one with the same id. Returns whether it was saved."""
        row = {"date": "", "text": "", "tags": [], "source": {"cite": ""}, **row}
        with self.edit(sid) as d:
            at = next((i for i, r in enumerate(d["findings"]) if r["id"] == row["id"]), None)
            if at is None:
                d["findings"].append(row)
            else:
                d["findings"][at] = row
        return row in self.get(sid)["findings"]

    def remove_row(self, sid, rid):
        with self.edit(sid) as d:
            d["findings"] = [r for r in d["findings"] if r["id"] != rid]
        return all(r["id"] != rid for r in self.get(sid)["findings"])

    def tags(self):
        return [t for s in self.ids() for r in self.get(s)["findings"] for t in r.get("tags", [])]

    # ------------------------------------------------------------ taking a subject away
    def delete(self, sid):
        """Set a subject aside, in _deleted. restore() brings it back."""
        p, d = self.path(sid), self.get(sid)
        (self.folder() / "_deleted").mkdir(exist_ok=True)
        replace_file(p, self.folder() / "_deleted" / p.name)
        for name in [d["copy"], *d["old_copies"]]:           # it is deleted now, even if a copy is open in another program
            self._remove_copy(name)

    def _remove_copy(self, name):
        """Delete a copy PageTurner made. Returns whether it is gone. A file of yours by the same name is left alone."""
        f = self.folder() / (name or "-")
        try:
            if f.is_file() and f.read_text(encoding="utf-8").startswith(COPY_NOTE):
                f.unlink()
            return True
        except (OSError, ValueError):
            return False

    def latest(self):
        """The id of the subject changed last, or None."""
        return max(self.ids(), key=lambda s: self.path(s).stat().st_mtime, default=None)

    def restore(self, sid):
        replace_file(self.folder() / "_deleted" / f"{sid}.json", self.path(sid))

    # ------------------------------------------------------------ the copy to read, and Excel
    def _copy_name(self, sid, d):
        """A file name for a subject's copy that no other subject has, and no file of yours."""
        name = safe_prefix(d["name"]).replace("_", " ") or "Findings"
        if _RESERVED.match(name):
            name += " (findings)"
        others = {self.get(s)["copy"].casefold() for s in self.ids() if s != sid}
        if f"{name}.md".casefold() in others or (d["copy"].casefold() != f"{name}.md".casefold() and (self.folder() / f"{name}.md").exists()):
            name += f" {sid[:4]}"
        return f"{name}.md"

    def write_copy(self, sid, page_of=lambda source: None):
        """Write <name>.md. page_of(source): the present number of its page, or None. OSError if it cannot be written."""
        d = self.get(sid)
        name = self._copy_name(sid, d)
        if name != d["copy"]:
            if not self.update(sid, copy=name, old_copies=[c for c in [*d["old_copies"], d["copy"]] if c and c.casefold() != name.casefold()]):
                raise OSError("the file is in use")
        path = self.folder() / name
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(as_markdown(self.get(sid), page_of), encoding="utf-8")
        replace_file(tmp, path, 2)
        old = self.get(sid)["old_copies"]                    # under the names it had before
        left = [c for c in old if not self._remove_copy(c)]
        if left != old:
            self.update(sid, old_copies=left)
        return path


def _where(source, page_of):
    """(piece, page) as text, for a source that is a page here."""
    n = page_of(source) if source.get("prefix") else None
    return source.get("prefix", ""), "" if n is None else str(n)


def as_markdown(d, page_of=lambda source: None):
    def cell(text):
        return "<br>".join(str(text).replace("|", "\\|").splitlines())
    out = [COPY_NOTE, "", f"# {d['name']}", "", KINDS.get(d["kind"], "") + (f", linked to {d['link']['label']}" if d["link"] else ""), ""]
    if d["text"].strip():
        out += [d["text"].strip(), ""]
    if d["findings"]:
        out += ["## Findings", "", "| Date | Finding | Source | Piece and page | Tags |", "|---|---|---|---|---|"]
        for r in in_order(d["findings"]):
            piece, page = _where(r["source"], page_of)
            out.append("| " + " | ".join(cell(x) for x in (r["date"], r["text"], r["source"].get("cite", ""),
                                                            f"{piece} page {page}" if page else piece, ", ".join(r["tags"]))) + " |")
    return "\n".join(out) + "\n"


def write_csv(path, d, page_of=lambda source: None):
    """A subject's findings in date order, for Excel."""
    def safe(text):                                       # Excel would take "- ill" or "=..." for a sum, and show an error
        return f" {text}" if text[:1] in ("=", "+", "-", "@") else text
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLS)
        for r in in_order(d["findings"]):
            w.writerow([safe(x) for x in (d["name"], r["date"], r["text"], r["source"].get("cite", ""), *_where(r["source"], page_of), "; ".join(r["tags"]))])
