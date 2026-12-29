"""Reads the order-plan spreadsheet (.xlsx) so a piece reference can be picked from a list."""

def load_file_list(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return _read(wb)
    finally:
        wb.close()                       # or Excel cannot save the file while PageTurner is open


def _read(wb):
    ws = next((s for s in wb.worksheets if "order" in s.title.lower()), wb.worksheets[0])
    rows = ws.iter_rows(values_only=True)
    header = [str(h or "").strip().lower() for h in next(rows, ())]
    col = lambda *names: next((i for i, h in enumerate(header) if any(h.startswith(n) for n in names)), None)
    ci = {"rank": col("rank"), "ref": col("reference"), "title": col("title"), "dates": col("dates"), "day": col("day"), "importance": col("importance")}
    if ci["ref"] is None:
        raise ValueError("No 'Reference' column found in the first row of the sheet.")
    out = []
    for r in rows:
        ref = r[ci["ref"]] if ci["ref"] < len(r) else None
        if not ref:
            continue
        g = lambda k: ("" if ci[k] is None or ci[k] >= len(r) or r[ci[k]] is None else str(r[ci[k]]).strip())
        rank = r[ci["rank"]] if ci["rank"] is not None and ci["rank"] < len(r) else None
        out.append({"rank": rank if isinstance(rank, (int, float)) else 9999, "ref": str(ref).strip(), "title": g("title"),
                    "dates": g("dates"), "day": g("day"), "importance": g("importance")})
    return sorted(out, key=lambda x: x["rank"])
