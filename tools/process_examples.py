"""Run page detection + flattening on a folder of photos and write a contact sheet for checking by eye.

    python tools/process_examples.py [photo folder] [output folder] [--spread lr|tb]
"""
import argparse, sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from page_detect import advice, find_page, flatten, split_spread  # noqa: E402


def tile(img, h=360):
    s = h / img.shape[0]
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?", default=str(Path(__file__).resolve().parent.parent / ".examples"))
    ap.add_argument("out", nargs="?", default="examples_out")
    ap.add_argument("--spread", choices=["lr", "tb"])
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for f in sorted(Path(a.src).glob("*.jpg")):
        img = cv2.imread(str(f))
        if img is None:
            continue
        pf = find_page(img)
        flat, _ = flatten(img, pf)
        notes = []
        if not pf.found:
            notes.append("page not found")
        if pf.cut:
            notes.append(advice(pf.cut))
        if pf.covered:
            notes.append("covered")
        print(f"{f.name}: found={pf.found} conf={pf.confident} sol={pf.solidity:.3f} area={pf.area_frac:.2f} {'; '.join(notes)}")
        vis = img.copy()
        if pf.found:
            col = (0, 0, 255) if (pf.cut or pf.covered) else (0, 200, 0)
            cv2.polylines(vis, [pf.quad.astype(np.int32)], True, col, max(4, img.shape[0] // 200))
        parts = [tile(vis), tile(flat)]
        if a.spread:
            l, r, at = split_spread(flat, a.spread)
            parts += [tile(l), tile(r)]
            print(f"    gutter at {at:.2f}")
        row = np.hstack([np.pad(p, ((0, 0), (0, 8), (0, 0)), constant_values=40) for p in parts])
        cv2.putText(row, f"{f.name} {'; '.join(notes)}", (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
        rows.append(row)
        cv2.imwrite(str(out / f"flat_{f.name}"), flat, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if rows:
        W = max(r.shape[1] for r in rows)
        sheet = np.vstack([np.pad(r, ((0, 6), (0, W - r.shape[1]), (0, 0)), constant_values=20) for r in rows])
        cv2.imwrite(str(out / "contact_sheet.jpg"), sheet, [cv2.IMWRITE_JPEG_QUALITY, 80])
        print("wrote", out / "contact_sheet.jpg")


if __name__ == "__main__":
    main()
