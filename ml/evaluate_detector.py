"""
Score a star detector against the synthetic answer files from render_sky.py.

For every image it pairs each detection with the nearest true star (within
`--tolerance` pixels, one-to-one, brightest stars first) and reports:

  recall      share of the stars that SHOULD be found (signal-to-noise >= 5,
              and not blended into a brighter star) that were found
  precision   share of detections that are real stars (a detection of a
              fainter real star counts as correct, not as a mistake)
  hot-pixel   false detections sitting on a hot pixel
  position    average distance between detected and true center (px)

plus recall broken down by how visible the star is (SNR bins), which shows
exactly where a detector starts to struggle.

Usage (from the Website folder):
    python ml/evaluate_detector.py                       # datasets/synthetic
    python ml/evaluate_detector.py datasets/synthetic --overlays
    python ml/evaluate_detector.py --threshold 4         # try a setting

Overlays (--overlays) are saved to <dataset>/evaluation/:
    green circle = found   yellow circle = missed   red square = false detection
"""
import argparse
import csv
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from detect_stars import DEFAULTS, detect_stars, load_gray  # noqa: E402

MUST_FIND_SNR = 5.0
SNR_BINS = [(5, 10), (10, 20), (20, 50), (50, 200), (200, math.inf)]


def match(detections, truth_stars, tolerance):
    """One-to-one nearest matching. Returns list of (det_index, truth_index, distance)."""
    if not detections or not truth_stars:
        return []
    det = np.array([[d["x"], d["y"]] for d in detections])
    tru = np.array([[s["x"], s["y"]] for s in truth_stars])
    dist = np.hypot(det[:, None, 0] - tru[None, :, 0], det[:, None, 1] - tru[None, :, 1])
    pairs, used_d = [], set()
    # truth stars are already sorted brightest first
    for ti in range(len(truth_stars)):
        column = dist[:, ti].copy()
        if used_d:
            column[list(used_d)] = np.inf
        di = int(np.argmin(column))
        if column[di] <= tolerance:
            pairs.append((di, ti, float(column[di])))
            used_d.add(di)
    return pairs


def evaluate_image(png_path, truth, options, tolerance):
    image = load_gray(png_path)
    started = time.perf_counter()
    detections = detect_stars(image, **options)
    elapsed = time.perf_counter() - started

    # Match against every star drawn, including ones just outside the frame
    # whose light spills over the edge (detecting those is not a mistake).
    stars = truth["stars"]
    pairs = match(detections, stars, tolerance)
    matched_truth = {ti: (di, d) for di, ti, d in pairs}
    matched_det = {di for di, _, _ in pairs}

    # A star counts as "should be found" if it is bright enough AND not blended
    # into a brighter star (real double stars can be < 1 px apart, which no
    # detector can split). Blend distance: 2 blur-widths, at least 2.5 px.
    blend = max(2.5, 2 * truth.get("psf_sigma", 1.25))
    xy = np.array([[s["x"], s["y"]] for s in stars]) if stars else np.zeros((0, 2))
    must = []
    for i, s in enumerate(stars):
        if s["snr"] < MUST_FIND_SNR or not s["in_frame"]:
            continue
        brighter = xy[:i]  # stars are sorted brightest first
        if len(brighter) and np.min(np.hypot(*(brighter - xy[i]).T)) < blend:
            continue
        must.append(i)
    found = [i for i in must if i in matched_truth]
    false = [d for i, d in enumerate(detections) if i not in matched_det]
    hot = {tuple(p) for p in truth["hot_pixels"]}
    false_hot = sum(1 for d in false
                    if any(abs(d["x"] - hx) <= 2 and abs(d["y"] - hy) <= 2 for hx, hy in hot))

    bins = []
    for lo, hi in SNR_BINS:
        idx = [i for i in must if lo <= stars[i]["snr"] < hi]
        bins.append((len(idx), sum(1 for i in idx if i in matched_truth)))

    return {
        "detections": detections, "stars": stars, "must": must, "found": found,
        "matched_truth": matched_truth, "false": false, "false_hot": false_hot,
        "position_errors": [d for _, _, d in pairs], "bins": bins, "seconds": elapsed,
    }


def draw_overlay(png_path, result, out_path):
    img = Image.open(png_path).convert("RGB")
    draw = ImageDraw.Draw(img)
    found = set(result["found"])
    for i in result["must"]:
        s = result["stars"][i]
        color = (0, 220, 120) if i in found else (255, 220, 0)
        r = 7 if i in found else 9
        draw.ellipse([s["x"] - r, s["y"] - r, s["x"] + r, s["y"] + r], outline=color, width=2 if i not in found else 1)
    for d in result["false"]:
        draw.rectangle([d["x"] - 5, d["y"] - 5, d["x"] + 5, d["y"] + 5], outline=(255, 60, 60))
    img.save(out_path)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dataset", type=Path, nargs="?", default=Path("datasets/synthetic"))
    parser.add_argument("--tolerance", type=float, default=3.0, help="max match distance (px)")
    parser.add_argument("--threshold", type=float, default=DEFAULTS["threshold"])
    parser.add_argument("--min-neighbors", type=int, default=DEFAULTS["min_neighbors"])
    parser.add_argument("--limit", type=int, help="only score the first N images")
    parser.add_argument("--overlays", action="store_true")
    args = parser.parse_args()

    options = {"threshold": args.threshold, "min_neighbors": args.min_neighbors}
    pngs = sorted(args.dataset.glob("sky_*.png"))[: args.limit]
    if not pngs:
        raise SystemExit(f"No sky_*.png images in {args.dataset}. Run ml/render_sky.py first.")
    out_dir = args.dataset / "evaluation"
    out_dir.mkdir(exist_ok=True)

    totals = {"must": 0, "found": 0, "detections": 0, "false": 0, "false_hot": 0,
              "hot_pixels": 0, "seconds": 0.0}
    all_errors = []
    bin_totals = [[0, 0] for _ in SNR_BINS]
    rows = []
    for png in pngs:
        truth = json.loads(png.with_suffix(".json").read_text(encoding="utf-8"))
        r = evaluate_image(png, truth, options, args.tolerance)
        totals["must"] += len(r["must"])
        totals["found"] += len(r["found"])
        totals["detections"] += len(r["detections"])
        totals["false"] += len(r["false"])
        totals["false_hot"] += r["false_hot"]
        totals["hot_pixels"] += len(truth["hot_pixels"])
        totals["seconds"] += r["seconds"]
        all_errors += r["position_errors"]
        for k, (n, f) in enumerate(r["bins"]):
            bin_totals[k][0] += n
            bin_totals[k][1] += f
        rows.append({
            "file": png.name,
            "should_find": len(r["must"]),
            "found": len(r["found"]),
            "recall": round(len(r["found"]) / len(r["must"]), 3) if r["must"] else "",
            "detections": len(r["detections"]),
            "false_detections": len(r["false"]),
            "false_on_hot_pixels": r["false_hot"],
            "precision": round(1 - len(r["false"]) / len(r["detections"]), 3) if r["detections"] else "",
            "mean_position_error_px": round(float(np.mean(r["position_errors"])), 3) if r["position_errors"] else "",
        })
        if args.overlays:
            draw_overlay(png, r, out_dir / png.name)

    with open(out_dir / "results.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    recall = totals["found"] / max(totals["must"], 1)
    precision = 1 - totals["false"] / max(totals["detections"], 1)
    f1 = 2 * precision * recall / max(precision + recall, 1e-9)
    summary = {
        "images": len(pngs),
        "settings": {**options, "tolerance_px": args.tolerance},
        "stars_to_find": totals["must"],
        "found": totals["found"],
        "recall": round(recall, 4),
        "detections": totals["detections"],
        "false_detections": totals["false"],
        "precision": round(precision, 4),
        "f1": round(f1, 4),
        "hot_pixels_in_images": totals["hot_pixels"],
        "false_detections_on_hot_pixels": totals["false_hot"],
        "mean_position_error_px": round(float(np.mean(all_errors)), 3) if all_errors else None,
        "seconds_per_image": round(totals["seconds"] / len(pngs), 3),
        "recall_by_snr": {
            (f"{lo}-{hi}" if hi != math.inf else f"{lo}+"): (round(f / n, 4) if n else None)
            for (lo, hi), (n, f) in zip(SNR_BINS, bin_totals)
        },
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")

    print(f"Images scored:            {summary['images']}")
    print(f"Recall (SNR >= {MUST_FIND_SNR:g}):       {recall:.1%}  ({totals['found']}/{totals['must']})")
    print(f"Precision:                {precision:.1%}  ({totals['false']} false of {totals['detections']})")
    print(f"F1 score:                 {f1:.3f}")
    print(f"Hot pixels detected:      {totals['false_hot']} of {totals['hot_pixels']}")
    print(f"Mean position error:      {summary['mean_position_error_px']} px")
    print(f"Time per image:           {summary['seconds_per_image']} s")
    print("Recall by signal-to-noise:")
    for label, value in summary["recall_by_snr"].items():
        print(f"  SNR {label:>8}: {'-' if value is None else f'{value:.1%}'}")
    print(f"\nPer-image results: {out_dir / 'results.csv'}")


if __name__ == "__main__":
    main()
