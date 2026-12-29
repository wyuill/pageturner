"""Run page detection + flattening on a folder of photos and write a contact sheet for checking by eye.

    python tools/process_examples.py [photo folder] [output folder] [--spread lr|tb]

If the photo folder has a corners.json (made with tools/mark_corners.py) it also prints a score: how well the
found page overlaps the marked one, and warnings raised wrongly or missed. To compare before and after a change:

    python tools/process_examples.py --save before.json        ... change the detector ...
    python tools/process_examples.py --compare before.json
"""
import argparse, json, sys, time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pageturner.image_checks import load_upright                             # noqa: E402
from pageturner.page_detect import advice, find_page, flatten, split_spread    # noqa: E402

GOOD = 0.8          # overlap counted as "the page was found properly"


def overlap(a, b):
    """Intersection over union of two convex quadrilaterals."""
    a, b = (cv2.convexHull(np.float32(q)) for q in (a, b))
    inter, _ = cv2.intersectConvexConvex(a, b)
    union = cv2.contourArea(a) + cv2.contourArea(b) - inter
    return float(inter / union) if union > 0 else 0.0


def score(results, labels):
    """results: {name: {"quad": [[fx, fy]] or None, "warnings": [...], "seconds"}}; labels: corners.json "pages"."""
    rows = {}
    for name, lab in labels.items():
        r = results.get(name)
        if r is None:
            continue
        said, truth = set(r["warnings"]), set(lab.get("warnings", []))
        rows[name] = {"overlap": overlap(r["quad"], lab["corners"]) if r["quad"] else 0.0,
                      "false": sorted(said - truth), "missed": sorted(truth - said), "seconds": r.get("seconds", 0.0)}
    ious = [r["overlap"] for r in rows.values()]
    return {"photos": len(rows), "mean_overlap": float(np.mean(ious)) if ious else 0.0,
            "median_overlap": float(np.median(ious)) if ious else 0.0, "good": sum(v > GOOD for v in ious),
            "false_warnings": sum(len(r["false"]) for r in rows.values()),
            "missed_warnings": sum(len(r["missed"]) for r in rows.values()),
            "seconds": float(np.median([r["seconds"] for r in rows.values()])) if rows else 0.0, "pages": rows}


def summary(s):
    return (f"{s['photos']} marked photos: overlap mean {s['mean_overlap']:.3f}, median {s['median_overlap']:.3f}, "
            f"{s['good']} above {GOOD}; false warnings {s['false_warnings']}, missed {s['missed_warnings']}; "
            f"median {s['seconds'] * 1000:.0f} ms per photo")


def tile(img, h=360):
    s = h / img.shape[0]
    return cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", nargs="?", default=str(Path(__file__).resolve().parent.parent / ".examples"))
    ap.add_argument("out", nargs="?", default="examples_out")
    ap.add_argument("--spread", choices=["lr", "tb"])
    ap.add_argument("--method", default="segment", choices=["segment", "classic"])
    ap.add_argument("--max-side", type=int, default=1000, help="400 scores the faster live-view detection")
    ap.add_argument("--save", help="write the score to this file")
    ap.add_argument("--compare", help="show the change since a score written with --save")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    rows, results = [], {}
    for f in sorted(Path(a.src).glob("*.jpg")):
        img = load_upright(f)
        if img is None:
            continue
        started = time.perf_counter()
        pf = find_page(img, max_side=a.max_side, method=a.method)
        seconds = time.perf_counter() - started
        H, W_ = img.shape[:2]
        results[f.name] = {"quad": [[float(x / W_), float(y / H)] for x, y in pf.quad] if pf.found else None,
                           "warnings": (["cut"] if pf.cut else []) + (["covered"] if pf.covered else []),
                           "seconds": seconds}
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
    labels = Path(a.src) / "corners.json"
    if not labels.exists():
        return
    s = score(results, json.loads(labels.read_text(encoding="utf-8"))["pages"])
    print("\nSCORE", summary(s))
    for name, r in s["pages"].items():
        if r["overlap"] <= GOOD or r["false"] or r["missed"]:
            print(f"  {name}: overlap {r['overlap']:.2f}"
                  + (f", wrongly warned {r['false']}" if r["false"] else "")
                  + (f", missed {r['missed']}" if r["missed"] else ""))
    if a.compare:
        before = json.loads(Path(a.compare).read_text(encoding="utf-8"))
        print("BEFORE", summary(before))
        for name, r in s["pages"].items():
            old = before["pages"].get(name)
            if old and (abs(r["overlap"] - old["overlap"]) > 0.05 or r["missed"] != old["missed"] or r["false"] != old["false"]):
                print(f"  {name}: overlap {old['overlap']:.2f} -> {r['overlap']:.2f}, missed {old['missed']} -> {r['missed']}, "
                      f"false {old['false']} -> {r['false']}")
    if a.save:
        Path(a.save).write_text(json.dumps(s, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
