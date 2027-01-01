"""Builds the PDF bundle (cover summary + pages) for one piece without holding every page in memory."""
import shutil
import textwrap
from datetime import datetime
from pathlib import Path

from pageturner.results import all_hits, best_status, hit_line


def notes_page(n, note, tags, pins):
    """An A4 page (200 dpi) of the notes on page n. pins: [(x, y, text)], numbered in order."""
    from PIL import Image, ImageDraw
    sheet = Image.new("RGB", (1654, 2339), "white")
    dr = ImageDraw.Draw(sheet)
    title_font, body = _fonts()
    dr.text((60, 60), f"Notes on page {n}", fill="#111111", font=title_font)
    y = 140
    blocks = ([f"Tags: {', '.join(tags)}"] if tags else []) + (note.strip().splitlines() if note.strip() else [])
    blocks += [f"{k}. {text or '(no note)'}" for k, (_x, _y, text) in enumerate(pins, 1)]
    for block in blocks:
        for line in textwrap.wrap(block, 110) or [""]:
            if y > 2260:
                dr.text((60, y), "... (continued in notes.csv)", fill="#111111", font=body)
                return sheet
            dr.text((60, y), line, fill="#111111", font=body)
            y += 30
        y += 8
    return sheet


def _fonts():
    """(headings, text): the font of the app, which comes with it."""
    from PIL import ImageFont
    here = Path(__file__).resolve().parents[1] / "assets"
    try:
        return ImageFont.truetype(str(here / "SourceSans3-Semibold.ttf"), 42), ImageFont.truetype(str(here / "SourceSans3-Regular.ttf"), 27)
    except OSError:
        return ImageFont.load_default(38), ImageFont.load_default(22)


def draw_pins(im, pins):
    """Number the pins on a copy of a page picture. pins: [(x, y, text)] as fractions."""
    from PIL import ImageDraw
    dr = ImageDraw.Draw(im)
    r = max(10, max(im.size) // 90)
    font = _fonts()[1]
    for k, (x, y, _text) in enumerate(pins, 1):
        if 0 <= x <= 1 and 0 <= y <= 1:
            cx, cy = x * im.width, y * im.height
            dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#ffdd00", outline="#0b0c0c", width=3)
            dr.text((cx, cy), str(k), fill="#0b0c0c", font=font, anchor="mm")
    return im


def add_bookmarks(pdf, bookmarks):
    """bookmarks: [(title, zero-based PDF page)]. img2pdf cannot write them, so they are added afterwards."""
    import pikepdf
    with pikepdf.open(pdf, allow_overwriting_input=True) as doc:
        with doc.open_outline() as outline:
            outline.root.extend(pikepdf.OutlineItem(title, page) for title, page in bookmarks)
        doc.save(pdf)


def build_pdf(items, cover, out_dir, prefix, quality=85, max_side=2200, chunk=120, progress=None, extras=None,
              bookmarks=()):
    """items = [(photo path, rotation[, adjust])], cover = PIL image, or several. Pages are prepared one at a time on disk, so memory stays small
    however many pages there are. Uses img2pdf when installed (embeds the JPEGs untouched), otherwise Pillow in parts of
    `chunk` pages. progress(done, total) is called after each page. Returns the list of PDF files written."""
    import numpy as np
    from PIL import Image, ImageOps

    from pageturner import adjust as adj
    tmp_dir = out_dir / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    temps = []
    try:
        for k, sheet in enumerate(cover if isinstance(cover, (list, tuple)) else [cover]):
            cp = tmp_dir / f"00000_cover{k}.jpg"
            sheet.convert("RGB").save(cp, quality=90)
            temps.append(cp)
        extras, starts = extras or {}, {}
        for i, item in enumerate(items, 1):
            path, rot, adjust = (tuple(item) + (None,))[:3]
            with Image.open(path) as im0:
                im = ImageOps.exif_transpose(im0).convert("RGB")
            if adjust and not adj.is_default(adjust):
                im = Image.fromarray(adj.apply_rgb(np.asarray(im), adjust))
            if rot == "cw":
                im = im.transpose(Image.Transpose.ROTATE_270)
            elif rot == "ccw":
                im = im.transpose(Image.Transpose.ROTATE_90)
            elif rot == "180":
                im = im.transpose(Image.Transpose.ROTATE_180)
            if max(im.size) > max_side:
                im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
            x = extras.get(i)
            if x and x.get("pins"):
                draw_pins(im, x["pins"])
            p = tmp_dir / f"{i:05d}.jpg"
            im.save(p, quality=quality)
            im.close()
            starts[i] = len(temps)
            temps.append(p)
            if x:
                np_ = tmp_dir / f"{i:05d}_notes.jpg"
                notes_page(x["n"], x["note"], x["tags"], x["pins"]).save(np_, quality=quality)
                temps.append(np_)
            if progress:
                progress(i, len(items))
        try:
            import img2pdf
            out = out_dir / f"{prefix}_bundle.pdf"
            with open(out, "wb") as f:                       # streamed straight to disk
                img2pdf.convert([str(t) for t in temps], layout_fun=img2pdf.get_fixed_dpi_layout_fun((200, 200)), outputstream=f)
            marks = [(title, starts[i]) for title, i in bookmarks if i in starts]
            if marks:
                try:
                    add_bookmarks(out, marks)
                except ImportError:
                    pass
            return [out]
        except ImportError:
            outs = []
            for k in range(0, len(temps), chunk):
                ims = [Image.open(t) for t in temps[k:k + chunk]]
                out = out_dir / (f"{prefix}_bundle.pdf" if len(temps) <= chunk else f"{prefix}_bundle_part{k // chunk + 1:02d}.pdf")
                ims[0].save(out, "PDF", resolution=200.0, save_all=True, append_images=ims[1:], quality=quality)
                for im in ims:
                    im.close()
                outs.append(out)
            return outs
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def build_summary(prefix, pages, ocr_pages, meta=None):
    """Text lines for the cover and _summary.txt.
    pages = [{"n", "path", "level", "advice"}], ocr_pages = {n: Results page}, meta = file-list entry or None."""
    mtimes = [Path(p["path"]).stat().st_mtime for p in pages]
    lines = [f"PAGETURNER SUMMARY - {prefix}", f"Exported: {datetime.now():%Y-%m-%d %H:%M:%S}", "=" * 64]
    if meta:
        lines += [f"Reference:  {meta['ref']}", f"Title:      {meta['title']}", f"Dates:      {meta['dates'] or 'n/a'}",
                  f"Importance: {meta['importance'] or 'n/a'}", "-" * 64]
    lines += [f"Total pages:   {len(pages)}",
              f"First photo:   {datetime.fromtimestamp(min(mtimes)):%Y-%m-%d %H:%M:%S}",
              f"Last photo:    {datetime.fromtimestamp(max(mtimes)):%Y-%m-%d %H:%M:%S}"]
    warn = [p for p in pages if p.get("level") in ("problem", "check")]
    lines.append(f"Warnings:      {len(warn)}")
    for p in warn:
        lines.append(f"  ! Page {p['n']}: {p.get('advice') or 'flagged'}")
    lines += ["", "WORD-LIST MATCHES (HIT / MAYBE)", "-" * 64]
    found = 0
    for p in pages:
        pg = ocr_pages.get(p["n"])
        hits = all_hits(pg)
        if hits:
            found += 1
            terms = dict.fromkeys(h["term"] for h in sorted(hits, key=lambda h: h["strength"] != "HIT"))
            lines.append(f"Page {p['n']} [{best_status(pg)}]: {', '.join(terms)}")
            for h in hits:
                line = hit_line(pg, h)
                deep = ", deep read: check the photo" if h.get("deep") and not line.get("edited") else ""
                lines.append(f"    - {h['term']} ({h['strength']}{deep}): \"{line['text'][:72]}\"")
    if not found:
        lines.append("  No HIT or MAYBE matches recorded.")
    return lines


COVER_LINES, COVER_PAGES = 71, 4


def render_cover(lines, prefix):
    """A4 pages (200 dpi) with the summary text. If it is very long, the last one says how much more is in the summary file."""
    rows = [part for ln in lines[2:] for part in (textwrap.wrap(ln, 112, subsequent_indent="      ") or [""])]
    most = COVER_LINES * COVER_PAGES
    if len(rows) > most:
        rows = rows[:most - 2] + ["", f"... and {len(rows) - most + 2} more lines: the whole summary is in {prefix}_summary.txt"]
    sheets = [rows[k:k + COVER_LINES] for k in range(0, len(rows), COVER_LINES)] or [[]]
    return [_cover_sheet(part, prefix, f"  ({k} of {len(sheets)})" if len(sheets) > 1 else "") for k, part in enumerate(sheets, 1)]


def _cover_sheet(lines, prefix, count):
    from PIL import Image, ImageDraw
    cover = Image.new("RGB", (1654, 2339), "white")
    dr = ImageDraw.Draw(cover)
    f_title, f_body = _fonts()
    dr.rectangle([0, 0, 1654, 130], fill="#17181b")
    dr.rectangle([0, 126, 1654, 132], fill="#E8B04A")
    dr.text((60, 42), f"PageTurner bundle: {prefix}{count}", fill="white", font=f_title)
    y = 170
    for ln in lines:
        dr.text((60, y), ln, fill="#111111", font=f_body)
        y += 30
    return cover


def export_book(cfg, prefix, pages, ocr_pages, meta=None, progress=None, bookmarks=(), on_backup_failed=lambda why: None):
    """Write <base>/<prefix>/_export/<prefix>_bundle.pdf and _summary.txt (and copy both to the backup folder).
    pages = [{"n", "path", "rotation", "level", "advice"}] in page order, optionally with "note", "tags" and "pins".
    bookmarks = [(item title, page number)]. Returns (pdf paths, summary path). If they are made but cannot be copied to the backup folder,
    on_backup_failed(why) is called: the export has not failed."""
    out_dir = Path(cfg["base_dir"]) / prefix / "_export"
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = build_summary(prefix, pages, ocr_pages, meta)
    index = {p["n"]: i for i, p in enumerate(pages, 1)}
    if bookmarks:
        lines += ["", "ITEMS", "-" * 64] + [f"Page {n}: {title}" for title, n in bookmarks]
    extras = {i: {"n": p["n"], "note": p.get("note", ""), "tags": p.get("tags", []), "pins": p.get("pins", [])}
              for i, p in enumerate(pages, 1)
              if cfg.get("pdf_notes") and (p.get("note", "").strip() or p.get("pins"))}
    sum_path = out_dir / f"{prefix}_summary.txt"
    sum_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    pdfs = build_pdf([(p["path"], p.get("rotation", "none"), p.get("adjust")) for p in pages], render_cover(lines, prefix), out_dir, prefix,
                     progress=progress, extras=extras, bookmarks=[(t, index[n]) for t, n in bookmarks if n in index])
    if cfg.get("backup_dir"):
        b_dir = Path(cfg["backup_dir"]) / prefix / "_export"
        try:
            b_dir.mkdir(parents=True, exist_ok=True)
            for f in pdfs + [sum_path]:
                shutil.copy2(f, b_dir / f.name)
        except OSError as e:
            on_backup_failed(str(e))
    return pdfs, sum_path
