"""Builds the PDF bundle (cover summary + pages) for one piece without holding every page in memory."""
import shutil
from datetime import datetime
from pathlib import Path


def build_pdf(items, cover, out_dir, prefix, quality=85, max_side=2200, chunk=120, progress=None):
    """items = [(photo path, rotation[, adjust])], cover = PIL image. Pages are prepared one at a time on disk, so memory stays small
    however many pages there are. Uses img2pdf when installed (embeds the JPEGs untouched), otherwise Pillow in parts of
    `chunk` pages. progress(done, total) is called after each page. Returns the list of PDF files written."""
    import numpy as np
    from PIL import Image, ImageOps

    import adjust as adj
    tmp_dir = out_dir / "_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    temps = []
    try:
        cp = tmp_dir / "00000_cover.jpg"
        cover.convert("RGB").save(cp, quality=90)
        temps.append(cp)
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
            p = tmp_dir / f"{i:05d}.jpg"
            im.save(p, quality=quality)
            im.close()
            temps.append(p)
            if progress:
                progress(i, len(items))
        try:
            import img2pdf
            out = out_dir / f"{prefix}_bundle.pdf"
            with open(out, "wb") as f:                       # streamed straight to disk
                img2pdf.convert([str(t) for t in temps], layout_fun=img2pdf.get_fixed_dpi_layout_fun((200, 200)), outputstream=f)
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
        if pg and pg["match"]["status"] in ("HIT", "MAYBE"):
            found += 1
            m = pg["match"]
            lines.append(f"Page {p['n']} [{m['status']}]: {m['summary']}")
            for h in m["hits"]:
                lt = pg["ocr"]["lines"][h["line"]]["text"] if h["line"] < len(pg["ocr"]["lines"]) else ""
                lines.append(f"    - {h['term']} ({h['strength']}): \"{lt[:72]}\"")
    if not found:
        lines.append("  No HIT or MAYBE matches recorded.")
    return lines


def render_cover(lines, prefix):
    """An A4 page (200 dpi) with the summary text."""
    from PIL import Image, ImageDraw, ImageFont
    cover = Image.new("RGB", (1654, 2339), "white")
    dr = ImageDraw.Draw(cover)
    try:
        f_title, f_body = ImageFont.truetype("segoeui.ttf", 38), ImageFont.truetype("consola.ttf", 22)
    except Exception:
        f_title = f_body = ImageFont.load_default()
    dr.rectangle([0, 0, 1654, 130], fill="#17181b")
    dr.rectangle([0, 126, 1654, 132], fill="#E8B04A")
    dr.text((60, 42), f"PageTurner bundle: {prefix}", fill="white", font=f_title)
    y = 170
    for ln in lines[2:68]:
        dr.text((60, y), ln[:95], fill="#111111", font=f_body)
        y += 30
    return cover


def export_book(cfg, prefix, pages, ocr_pages, meta=None, progress=None):
    """Write <base>/<prefix>/_export/<prefix>_bundle.pdf and _summary.txt (and copy both to the backup folder).
    pages = [{"n", "path", "rotation", "level", "advice"}] in page order. Returns (pdf paths, summary path)."""
    out_dir = Path(cfg["base_dir"]) / prefix / "_export"
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = build_summary(prefix, pages, ocr_pages, meta)
    sum_path = out_dir / f"{prefix}_summary.txt"
    sum_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    pdfs = build_pdf([(p["path"], p.get("rotation", "none"), p.get("adjust")) for p in pages], render_cover(lines, prefix), out_dir, prefix,
                     progress=progress)
    if cfg.get("backup_dir"):
        b_dir = Path(cfg["backup_dir"]) / prefix / "_export"
        b_dir.mkdir(parents=True, exist_ok=True)
        for f in pdfs + [sum_path]:
            shutil.copy2(f, b_dir / f.name)
    return pdfs, sum_path
