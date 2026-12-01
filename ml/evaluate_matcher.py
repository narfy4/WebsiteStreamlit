"""
Score the full pipeline (detect_stars + match_stars) on synthetic images.

To mimic a real user, the matcher is NOT given the true answer: the center
it receives is pushed a random distance (up to --center-error degrees) in a
random direction, the field of view is off by up to --fov-error (fraction),
and rotation is never given.

Reports:
  solved            share of images the matcher found a solution for
  correct solves    solutions whose center is within 0.1 deg of the truth
  ID accuracy       share of named detections that got the RIGHT star
  coverage          share of detections that got a name at all
  center / rotation / field-of-view errors of the solution

Usage (from the Website folder):
    python ml/evaluate_matcher.py
    python ml/evaluate_matcher.py datasets/synthetic --center-error 5 --fov-error 0.25
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from detect_stars import detect_stars, load_gray  # noqa: E402
from match_stars import DEFAULT_DB, Catalog, identify  # noqa: E402


def angular_distance(ra1, dec1, ra2, dec2):
    r1, d1, r2, d2 = map(math.radians, (ra1, dec1, ra2, dec2))
    c = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(r1 - r2)
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def offset_position(ra, dec, distance_deg, bearing_rad):
    """Move (ra, dec) by distance_deg along a bearing (great circle)."""
    r, d, a = math.radians(ra), math.radians(dec), math.radians(distance_deg)
    d2 = math.asin(math.sin(d) * math.cos(a) + math.cos(d) * math.sin(a) * math.cos(bearing_rad))
    r2 = r + math.atan2(math.sin(bearing_rad) * math.sin(a) * math.cos(d),
                        math.cos(a) - math.sin(d) * math.sin(d2))
    return math.degrees(r2) % 360, math.degrees(d2)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dataset", type=Path, nargs="?", default=Path("datasets/synthetic"))
    parser.add_argument("--center-error", type=float, default=3.0, help="max center error (deg)")
    parser.add_argument("--fov-error", type=float, default=0.15, help="max field-of-view error (fraction)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--postgres", action="store_true", help="load the catalog from PostgreSQL using .env")
    args = parser.parse_args()

    rng = np.random.default_rng(args.seed)
    catalog = Catalog.from_postgres() if args.postgres else Catalog.from_sqlite(args.db)
    pngs = sorted(args.dataset.glob("sky_*.png"))[: args.limit]
    if not pngs:
        raise SystemExit(f"No sky_*.png images in {args.dataset}. Run ml/render_sky.py first.")

    rows = []
    totals = {"named": 0, "correct": 0, "detections": 0}
    center_err, rot_err, fov_err, times = [], [], [], []
    for png in pngs:
        truth = json.loads(png.with_suffix(".json").read_text(encoding="utf-8"))
        given_ra, given_dec = offset_position(truth["center_ra"], truth["center_dec"],
                                              rng.uniform(0, args.center_error),
                                              rng.uniform(0, 2 * math.pi))
        given_fov = truth["fov_deg"] * (1 + rng.uniform(-args.fov_error, args.fov_error))

        image = load_gray(png)
        started = time.perf_counter()
        detections = detect_stars(image)
        result = identify(detections, truth["width"], truth["height"],
                          given_ra, given_dec, given_fov, catalog)
        times.append(time.perf_counter() - started)

        row = {"file": png.name, "solved": result["solved"], "correct_solve": False,
               "detections": len(detections), "named": 0, "correct": 0}
        if result["solved"]:
            sol = result["solution"]
            ce = angular_distance(sol["center_ra"], sol["center_dec"], truth["center_ra"], truth["center_dec"])
            re_ = abs((sol["rotation_deg"] - truth["rotation_deg"] + 180) % 360 - 180)
            fe = abs(sol["fov_deg"] - truth["fov_deg"]) / truth["fov_deg"]
            row["correct_solve"] = ce < 0.1
            if row["correct_solve"]:
                center_err.append(ce)
                rot_err.append(re_)
                fov_err.append(fe)

            # Which true stars could each detection be? (any star within the blend radius)
            blend = max(2.5, 2 * truth["psf_sigma"])
            txy = np.array([[s["x"], s["y"]] for s in truth["stars"]])
            tid = np.array([s["star_id"] for s in truth["stars"]])
            for m in result["matches"]:
                if m["star_id"] is None:
                    continue
                row["named"] += 1
                near = np.hypot(txy[:, 0] - m["x"], txy[:, 1] - m["y"]) < blend
                if m["star_id"] in set(tid[near].tolist()):
                    row["correct"] += 1
        totals["named"] += row["named"]
        totals["correct"] += row["correct"]
        totals["detections"] += row["detections"]
        rows.append(row)
        status = ("ok" if row["correct_solve"] else "WRONG") if row["solved"] else "not solved"
        print(f"{png.name}: {status:<10} named {row['named']:>4} of {row['detections']:>4}, "
              f"{row['correct']} correct")

    n = len(rows)
    solved = sum(r["solved"] for r in rows)
    correct_solves = sum(r["correct_solve"] for r in rows)
    print()
    print(f"Images:              {n}  (center off by up to {args.center_error} deg, "
          f"field of view off by up to {args.fov_error:.0%}, rotation unknown)")
    print(f"Solved:              {solved / n:.1%}  ({solved}/{n})")
    print(f"Correct solves:      {correct_solves / n:.1%}  ({correct_solves}/{n})")
    if totals["named"]:
        print(f"ID accuracy:         {totals['correct'] / totals['named']:.2%}  "
              f"({totals['correct']}/{totals['named']} named stars correct)")
        print(f"Coverage:            {totals['named'] / max(totals['detections'], 1):.1%} of detections named")
    if center_err:
        print(f"Center error:        median {np.median(center_err) * 3600:.1f} arcsec")
        print(f"Rotation error:      median {np.median(rot_err):.3f} deg")
        print(f"Field-of-view error: median {np.median(fov_err):.3%}")
    print(f"Time per image:      {np.mean(times):.2f} s (detect + match)")

    out = args.dataset / "evaluation"
    out.mkdir(exist_ok=True)
    (out / "matcher_results.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
