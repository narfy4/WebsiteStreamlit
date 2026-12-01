"""
Star matcher / plate solver (step 3 of the star-identification work).

Given the stars found by detect_stars.py and a rough idea of where the photo
points (center RA/Dec and field of view, as asked on the upload form), it
works out exactly how the image sits on the sky and names every star.

How it works:
  1. Project catalog stars around the given center onto a flat "ideal" image
     (gnomonic projection, rotation 0, scale from the field of view).
  2. Guess the transform: pick a pair of bright detected stars and a pair of
     bright catalog stars and compute the rotation + scale + shift that maps
     one pair onto the other. Try every combination of the brightest few and
     keep the guess that lines up the most stars (a RANSAC-style search).
     Rotation is unknown; scale may be off by up to ~30%; the center may be
     off by several degrees.
  3. Refine: pair each detection with its nearest predicted catalog star,
     least-squares fit the transform, re-center the projection on the true
     image center, and repeat until it settles.
  4. Report each detection's catalog star, its sky position (RA/Dec) and a
     confidence score from 0 to 1.

Usage (from the Website folder):
    python ml/match_stars.py datasets/synthetic/sky_00000.png --center 323 33.5 --fov 43
    python ml/match_stars.py my_photo.jpg --center 83.8 -5.4 --fov 40

From code:
    from ml.match_stars import Catalog, identify
    result = identify(detections, width, height, center_ra, center_dec, fov_deg, catalog)
"""
import argparse
import itertools
import json
import math
import sqlite3
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from detect_stars import detect_stars, load_gray  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "demo_data" / "astronomy_hyg.db"

MODEL_NAME = "Classical detector + pair matcher"
MODEL_VERSION = "1.0"

SETTINGS = {
    "catalog_mag_limit": 7.5,   # faintest catalog stars considered
    "center_margin_deg": 6.0,   # how far off the given center may be (widest ring)
    "scale_tolerance": 1.35,    # field of view may be off by this factor
    "hyp_detections": 10,       # brightest detections used for guesses
    "hyp_catalog": 16,          # brightest catalog stars used for guesses
    "score_points": 60,         # stars used to score each guess
    "score_radius_px": 5.0,     # "lines up" distance when scoring guesses
    "match_radius_px": 3.0,     # final matching distance
    "min_matches": 6,           # fewer than this = no solution
    "guesses_to_try": 6,        # best guesses refined per search ring
    "search_margins_deg": (0.0, 2.5, 6.0),  # widening rings around the expected frame
    "min_bright_named": 0.5,    # share of the 30 brightest detections that must be named
}


# ----------------------------------------------------------------------------
# Catalog
# ----------------------------------------------------------------------------

class Catalog:
    """Star positions as arrays. Build from any rows of
    (star_id, name, ra_deg, dec_deg, magnitude)."""

    def __init__(self, rows):
        rows = [r for r in rows if r[2] is not None and r[3] is not None and r[4] is not None]
        if not rows:
            raise ValueError("Catalog is empty")
        star_id, name, ra, dec, mag = zip(*rows)
        self.star_id = np.array(star_id)
        self.name = list(name)
        self.ra = np.array(ra, dtype=float)
        self.dec = np.array(dec, dtype=float)
        self.mag = np.array(mag, dtype=float)
        r, d = np.radians(self.ra), np.radians(self.dec)
        self.xyz = np.stack([np.cos(d) * np.cos(r), np.cos(d) * np.sin(r), np.sin(d)], axis=1)

    @classmethod
    def from_sqlite(cls, path=DEFAULT_DB, mag_limit=SETTINGS["catalog_mag_limit"]):
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        rows = con.execute(
            "SELECT star_id, name, right_ascension, declination, apparent_magnitude FROM star "
            "WHERE apparent_magnitude IS NOT NULL AND apparent_magnitude <= ?", (mag_limit,)
        ).fetchall()
        con.close()
        return cls(rows)

    @classmethod
    def from_postgres(cls, mag_limit=SETTINGS["catalog_mag_limit"]):
        """Load the same catalog directly from the Streamlit PostgreSQL database."""
        from ml.postgres_catalog import fetch_match_catalog_rows
        return cls(fetch_match_catalog_rows(mag_limit))


# ----------------------------------------------------------------------------
# Projection helpers. "Plane" coordinates: pixels from the image center,
# x to the right, y UP (so rotations are ordinary counter-clockwise ones).
# ----------------------------------------------------------------------------

def _standard_coords(catalog, idx, ra0, dec0):
    """Tangent-plane coordinates (xi east, eta north) about (ra0, dec0)."""
    ra0r, dec0r = math.radians(ra0), math.radians(dec0)
    ra, dec = np.radians(catalog.ra[idx]), np.radians(catalog.dec[idx])
    cos_c = (math.sin(dec0r) * np.sin(dec)
             + math.cos(dec0r) * np.cos(dec) * np.cos(ra - ra0r))
    xi = np.cos(dec) * np.sin(ra - ra0r) / cos_c
    eta = (math.cos(dec0r) * np.sin(dec) - math.sin(dec0r) * np.cos(dec) * np.cos(ra - ra0r)) / cos_c
    return xi, eta


def _stars_near(catalog, ra0, dec0, radius_deg):
    ra0r, dec0r = math.radians(ra0), math.radians(dec0)
    center = np.array([math.cos(dec0r) * math.cos(ra0r), math.cos(dec0r) * math.sin(ra0r), math.sin(dec0r)])
    return np.nonzero(catalog.xyz @ center > math.cos(math.radians(radius_deg)))[0]


def _tangent_to_sky(xi, eta, ra0, dec0):
    ra0r, dec0r = math.radians(ra0), math.radians(dec0)
    rho = math.hypot(xi, eta)
    if rho == 0:
        return ra0 % 360, dec0
    c = math.atan(rho)
    dec = math.asin(math.cos(c) * math.sin(dec0r) + eta * math.sin(c) * math.cos(dec0r) / rho)
    ra = ra0r + math.atan2(xi * math.sin(c),
                           rho * math.cos(dec0r) * math.cos(c) - eta * math.sin(dec0r) * math.sin(c))
    return math.degrees(ra) % 360, math.degrees(dec)


class Solution:
    """How the image sits on the sky: center, rotation (deg, CCW) and
    focal length (px). Same conventions as render_sky.py (north up, east left
    at rotation 0)."""

    def __init__(self, ra0, dec0, rotation_deg, focal_px, width, height):
        self.ra0, self.dec0 = ra0 % 360, dec0
        self.rotation_deg = rotation_deg % 360
        self.focal = focal_px
        self.width, self.height = width, height

    @property
    def fov_deg(self):
        return math.degrees(2 * math.atan(self.width / 2 / self.focal))

    def sky_to_pixel(self, catalog, idx):
        xi, eta = _standard_coords(catalog, idx, self.ra0, self.dec0)
        t = math.radians(self.rotation_deg)
        u, v = -xi, eta
        px = self.focal * (u * math.cos(t) - v * math.sin(t))
        py = self.focal * (u * math.sin(t) + v * math.cos(t))
        return self.width / 2 + px, self.height / 2 - py

    def pixel_to_sky(self, x, y):
        px, py = (x - self.width / 2) / self.focal, (self.height / 2 - y) / self.focal
        t = math.radians(self.rotation_deg)
        u = px * math.cos(t) + py * math.sin(t)
        v = -px * math.sin(t) + py * math.cos(t)
        return _tangent_to_sky(-u, v, self.ra0, self.dec0)


# ----------------------------------------------------------------------------
# Fitting
# ----------------------------------------------------------------------------

def _fit_similarity(src, dst):
    """Least-squares scale/rotation/shift mapping src -> dst (both Nx2)."""
    ms, md = src.mean(axis=0), dst.mean(axis=0)
    a, b = src - ms, dst - md
    denom = (a ** 2).sum()
    if denom == 0:
        return None
    p = (a[:, 0] * b[:, 0] + a[:, 1] * b[:, 1]).sum() / denom   # s*cos
    q = (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum() / denom   # s*sin
    t = md - np.array([p * ms[0] - q * ms[1], q * ms[0] + p * ms[1]])
    return p, q, t


def _apply(p, q, t, pts):
    return np.stack([p * pts[:, 0] - q * pts[:, 1] + t[0], q * pts[:, 0] + p * pts[:, 1] + t[1]], axis=1)


def _nearest_pairs(pred, det, radius):
    """Match detections to predictions using one-to-one nearest neighbors."""

    if len(pred) == 0 or len(det) == 0:
        return []

    distances = np.hypot(
        det[:, None, 0] - pred[None, :, 0],
        det[:, None, 1] - pred[None, :, 1]
    )

    pairs = []
    used_catalog = set()

    # Process detections with the closest available match first.
    detection_order = np.argsort(distances.min(axis=1))

    for detection_index in detection_order:
        catalog_order = np.argsort(distances[detection_index])

        for catalog_index in catalog_order:

            distance = distances[detection_index, catalog_index]

            if distance > radius:
                break

            if catalog_index in used_catalog:
                continue

            pairs.append((
                int(detection_index),
                int(catalog_index),
                float(distance)
            ))

            used_catalog.add(catalog_index)
            break

    return pairs


def _search(det_plane, cat_plane, cat_order, s, anchor_index=None):
    """RANSAC-style search over pairs of bright stars.
    Returns the best few guesses as (p, q, t, score), best first."""
    cat_order = list(cat_order)
    nc = min(s["hyp_catalog"], len(cat_order))

    # Always include the selected star in the candidate pairs.
    if anchor_index is not None and anchor_index not in cat_order[:nc]:
        cat_order = cat_order[:max(0, nc - 1)] + [anchor_index] + cat_order[max(0, nc - 1):]

    nc = min(s["hyp_catalog"], len(cat_order))
    D = det_plane[:min(s["hyp_detections"], len(det_plane))]
    nd = len(D)
    C = cat_plane[cat_order[:nc]]
    score_det = det_plane[: s["score_points"]]
    score_cat = cat_plane[cat_order[: s["score_points"] * 2]]

    # all ordered detection pairs and unordered catalog pairs
    dp = [(i, j) for i, j in itertools.permutations(range(nd), 2)
          if np.hypot(*(D[j] - D[i])) > 25]
    cp = [(k, l) for k, l in itertools.combinations(range(nc), 2)]
    if not dp or not cp:
        return []
    dp, cp = np.array(dp), np.array(cp)
    dv = D[dp[:, 1]] - D[dp[:, 0]]
    cv = C[cp[:, 1]] - C[cp[:, 0]]
    d_len, c_len = np.hypot(dv[:, 0], dv[:, 1]), np.hypot(cv[:, 0], cv[:, 1])
    d_ang, c_ang = np.arctan2(dv[:, 1], dv[:, 0]), np.arctan2(cv[:, 1], cv[:, 0])

    # every (detection pair, catalog pair) combination with a plausible scale
    ratio = d_len[:, None] / np.maximum(c_len[None, :], 1e-9)
    ok_d, ok_c = np.nonzero((ratio > 1 / s["scale_tolerance"]) & (ratio < s["scale_tolerance"]))
    if len(ok_d) == 0:
        return []
    scale = ratio[ok_d, ok_c]
    angle = d_ang[ok_d] - c_ang[ok_c]
    p, q = scale * np.cos(angle), scale * np.sin(angle)
    c0 = C[cp[ok_c, 0]]
    d0 = D[dp[ok_d, 0]]
    tx = d0[:, 0] - (p * c0[:, 0] - q * c0[:, 1])
    ty = d0[:, 1] - (q * c0[:, 0] + p * c0[:, 1])

    r2 = s["score_radius_px"] ** 2
    all_hits = np.empty(len(p), dtype=np.int32)
    for start in range(0, len(p), 2000):
        sl = slice(start, start + 2000)
        px = p[sl, None] * score_cat[None, :, 0] - q[sl, None] * score_cat[None, :, 1] + tx[sl, None]
        py = q[sl, None] * score_cat[None, :, 0] + p[sl, None] * score_cat[None, :, 1] + ty[sl, None]
        dx = px[:, :, None] - score_det[None, None, :, 0]
        dy = py[:, :, None] - score_det[None, None, :, 1]
        all_hits[sl] = ((dx * dx + dy * dy) < r2).any(axis=1).sum(axis=1)  # detections explained

    # Reject transformations that do not place the selected star
    # close to an actual detected star.
    if anchor_index is not None:
        anchor = cat_plane[anchor_index]
        anchor_x = p * anchor[0] - q * anchor[1] + tx
        anchor_y = q * anchor[0] + p * anchor[1] + ty

        anchor_distances = np.hypot(
            det_plane[None, :, 0] - anchor_x[:, None],
            det_plane[None, :, 1] - anchor_y[:, None]
        )

        anchor_tolerance = max(s["score_radius_px"], 6.0)
        all_hits[anchor_distances.min(axis=1) > anchor_tolerance] = 0

    # keep the best few guesses that are genuinely different from each other
    guesses = []

    for i in np.argsort(-all_hits):
        if len(guesses) >= s["guesses_to_try"] or all_hits[i] < s["min_matches"]:
            break
        angle_i = math.atan2(q[i], p[i])
        if any(abs((angle_i - math.atan2(g[1], g[0]) + math.pi) % (2 * math.pi) - math.pi) < 0.05
               and math.hypot(tx[i] - g[2][0], ty[i] - g[2][1]) < 30 for g in guesses):
            continue
        guesses.append((p[i], q[i], np.array([tx[i], ty[i]]), int(all_hits[i])))
    return guesses


def identify(detections, width, height, center_ra, center_dec, fov_deg,
             catalog, settings=None, anchor_star_id=None):
    """Solve the image and name its stars.

    detections: list of dicts with x, y, flux (from detect_stars), any order.
    Returns a dict: solved, solution (center/rotation/fov), matches (one per
    detection: star_id or None, name, x, y, ra, dec, confidence), stats.
    """
    s = {**SETTINGS, **(settings or {})}
    dets = sorted(detections, key=lambda d: -d.get("flux", 0))
    if len(dets) < s["min_matches"]:
        return {"solved": False, "reason": f"only {len(dets)} stars detected", "matches": []}
    det_xy = np.array([[d["x"], d["y"]] for d in dets], dtype=float)
    det_plane = np.stack([det_xy[:, 0] - width / 2, height / 2 - det_xy[:, 1]], axis=1)

    focal0 = (width / 2) / math.tan(math.radians(fov_deg) / 2)
    half_diag = math.degrees(math.atan(math.hypot(width, height) / 2 / (focal0 / s["scale_tolerance"])))

    # --- 1+2: rough guess around the given center -------------------------
    idx = _stars_near(catalog, center_ra, center_dec, half_diag + s["center_margin_deg"])

    anchor_local_idx = None
    if anchor_star_id is not None:
        anchor_matches = np.flatnonzero(catalog.star_id == anchor_star_id)

        if len(anchor_matches) == 0:
            return {"solved": False, "reason": "selected star is missing from the catalog", "matches": []}

        anchor_catalog_idx = int(anchor_matches[0])

        # Include the selected star even if the rough center excluded it.
        if anchor_catalog_idx not in idx:
            idx = np.append(idx, anchor_catalog_idx)

        anchor_local_idx = int(np.flatnonzero(idx == anchor_catalog_idx)[0])

    if len(idx) < s["min_matches"]:
        return {"solved": False, "reason": "too few catalog stars near that position", "matches": []}

    xi, eta = _standard_coords(catalog, idx, center_ra, center_dec)
    cat_plane = np.stack([-xi * focal0, eta * focal0], axis=1)
    # Guesses are built from the brightest catalog stars that could be in the
    # picture. Bright stars just OUTSIDE the frame would crowd that list, so
    # search in widening rings: first the expected frame only (enough when
    # the given center is close), then wider margins for a rougher center.
    def candidate_order(margin_deg):
        extra = focal0 * math.tan(math.radians(margin_deg))
        half_w = (width / 2) * s["scale_tolerance"] + extra
        half_h = (height / 2) * s["scale_tolerance"] + extra
        inside = np.nonzero((np.abs(cat_plane[:, 0]) < half_w) & (np.abs(cat_plane[:, 1]) < half_h))[0]

        if anchor_local_idx is not None:
            inside = np.unique(np.append(inside, anchor_local_idx))

        return inside[np.argsort(catalog.mag[idx][inside])]

    # Turn a guess into a sky solution: true center, rotation, focal length.
    # The guess maps plane coordinates about (ra0, dec0) to the image. Find the
    # sky positions of the image center and of a point straight above it, then
    # measure rotation and scale around the NEW center. (Re-using the old
    # rotation would be wrong: "north" points in a different direction at the
    # new center, by several degrees near the celestial poles.)
    def to_solution(p, q, t, ra0, dec0, focal_ref):
        def image_point_to_sky(px, py):
            scale2 = p * p + q * q
            bx = (p * (px - t[0]) + q * (py - t[1])) / scale2   # undo rotation+scale+shift
            by = (-q * (px - t[0]) + p * (py - t[1])) / scale2
            return _tangent_to_sky(-bx / focal_ref, by / focal_ref, ra0, dec0)
        step = height / 4
        ra_c, dec_c = image_point_to_sky(0.0, 0.0)
        ra_up, dec_up = image_point_to_sky(0.0, step)
        tmp = Catalog([(0, None, ra_up, dec_up, 0.0)])
        xi, eta = _standard_coords(tmp, np.array([0]), ra_c, dec_c)
        u, v = -float(xi[0]), float(eta[0])
        rotation = 90.0 - math.degrees(math.atan2(v, u))
        focal = step / math.hypot(u, v)
        return Solution(ra_c, dec_c, rotation, focal, width, height)

    def field_radius(sol):
        return math.degrees(math.atan(math.hypot(width, height) / 2 / sol.focal)) + 1

    def refine(p, q, t):
        """--- 3: re-center, re-match, least squares; start wide, then tighten."""
        sol = to_solution(p, q, t, center_ra, center_dec, focal0)
        for radius in (25, 18, 12, 8, 6, 4.5, s["match_radius_px"], s["match_radius_px"]):
            idx = _stars_near(catalog, sol.ra0, sol.dec0, field_radius(sol))
            xi, eta = _standard_coords(catalog, idx, sol.ra0, sol.dec0)
            base = np.stack([-xi * sol.focal, eta * sol.focal], axis=1)  # rotation 0 about the new center
            rot = math.radians(sol.rotation_deg)
            pred = _apply(math.cos(rot), math.sin(rot), np.zeros(2), base)
            if radius > 6:
                # Wide search: pair only bright detections with bright catalog
                # stars, or faint catalog stars cause wrong pairings.
                n_det = min(80, len(det_plane))
                in_view = np.nonzero((np.abs(pred[:, 0]) < width / 2 + 20) & (np.abs(pred[:, 1]) < height / 2 + 20))[0]
                bright = in_view[np.argsort(catalog.mag[idx][in_view])][: int(n_det * 1.5)]
                sub = _nearest_pairs(pred[bright], det_plane[:n_det], radius)
                pairs = [(d, int(bright[c]), r) for d, c, r in sub]
            else:
                pairs = _nearest_pairs(pred, det_plane, radius)
            if len(pairs) < s["min_matches"]:
                return None
            # ignore pairs that are far worse than typical (likely wrong pairings)
            dist = np.array([r for _, _, r in pairs])
            keep = [pr for pr, r in zip(pairs, dist) if r <= max(3 * np.median(dist), 1.5)]
            if len(keep) < s["min_matches"]:
                keep = pairs
            fit = _fit_similarity(base[[c for _, c, _ in keep]], det_plane[[d for d, _, _ in keep]])
            if fit is None:
                return None
            sol = to_solution(*fit, sol.ra0, sol.dec0, sol.focal)
        # final pairing with the refined solution
        idx = _stars_near(catalog, sol.ra0, sol.dec0, field_radius(sol))
        px, py = sol.sky_to_pixel(catalog, idx)
        pred_plane = np.stack([px - width / 2, height / 2 - py], axis=1)
        pairs = _nearest_pairs(pred_plane, det_plane, s["match_radius_px"])
        return sol, idx, pairs

    # Sanity check: a true solution names nearly all of the brightest stars.
    n_bright = min(30, len(dets))
    best, any_guess = None, False
    for margin in s["search_margins_deg"]:
        guesses = _search(
            det_plane,
            cat_plane,
            candidate_order(margin),
            s,
            anchor_index=anchor_local_idx
        )
        any_guess = any_guess or bool(guesses)
        for p, q, t, _ in guesses:
            refined = refine(p, q, t)
            if refined is None:
                continue
            sol, sol_idx, pairs = refined
            bright_named = sum(1 for d, _, _ in pairs if d < n_bright) / n_bright
            if best is None or len(pairs) > len(best[2]):
                best = (sol, sol_idx, pairs, bright_named)
            if bright_named >= 0.8:
                break  # clearly right; no need to try more guesses
        if best is not None and best[3] >= 0.8:
            break
    if best is None:
        reason = "solution did not hold up on refinement" if any_guess else "no consistent star pattern found"
        return {"solved": False, "reason": reason, "matches": []}
    sol, idx, pairs, bright_named = best
    if bright_named < s["min_bright_named"] or len(pairs) < s["min_matches"]:
        return {"solved": False, "matches": [],
                "reason": f"best match only explains {bright_named:.0%} of the brightest stars"}
    residuals = np.array([r for _, _, r in pairs])
    rms = float(np.sqrt(np.mean(residuals ** 2)))

    # --- 4: confidence -------------------------------------------------------
    # Whole-image confidence: more agreeing stars = less likely to be chance.
    n = len(pairs)
    solve_conf = (1 - math.exp(-(n - s["min_matches"] + 1) / 4)) * min(1.0, bright_named / 0.8)
    sigma = max(rms, 0.4)
    by_det = {d: (int(idx[c]), r) for d, c, r in pairs}
    matches = []
    for di, d in enumerate(dets):
        ra, dec = sol.pixel_to_sky(d["x"], d["y"])
        entry = {"x": d["x"], "y": d["y"], "ra": round(ra, 6), "dec": round(dec, 6),
                 "star_id": None, "name": None, "magnitude": None, "residual_px": None,
                 "confidence": 0.0}
        if di in by_det:
            ci, r = by_det[di]
            entry.update({
                "star_id": int(catalog.star_id[ci]),
                "name": catalog.name[ci],
                "magnitude": float(catalog.mag[ci]),
                "residual_px": round(r, 3),
                "confidence": round(solve_conf * math.exp(-0.5 * (r / (2 * sigma)) ** 2), 4),
            })
        matches.append(entry)

    return {
        "solved": True,
        "solution": {"center_ra": round(sol.ra0, 5), "center_dec": round(sol.dec0, 5),
                     "rotation_deg": round(sol.rotation_deg, 3), "fov_deg": round(sol.fov_deg, 4)},
        "stats": {"detections": len(dets), "identified": n, "rms_px": round(rms, 3),
                  "brightest_named": round(bright_named, 3),
                  "image_confidence": round(solve_conf, 4)},
        "matches": matches,
    }


def identify_image(path, center_ra, center_dec, fov_deg, catalog):
    image = load_gray(path)
    detections = detect_stars(image)
    height, width = image.shape
    return identify(detections, width, height, center_ra, center_dec, fov_deg, catalog)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("image", type=Path)
    parser.add_argument("--center", type=float, nargs=2, required=True, metavar=("RA", "DEC"),
                        help="rough image center in degrees")
    parser.add_argument("--fov", type=float, required=True, help="rough horizontal field of view (deg)")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--postgres", action="store_true", help="load the catalog from PostgreSQL using .env")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args()

    catalog = Catalog.from_postgres() if args.postgres else Catalog.from_sqlite(args.db)
    result = identify_image(args.image, args.center[0], args.center[1], args.fov, catalog)
    if args.json:
        print(json.dumps(result, indent=1, ensure_ascii=False))
        return
    if not result["solved"]:
        print(f"Not solved: {result['reason']}")
        return
    sol, st = result["solution"], result["stats"]
    print(f"Solved: center RA {sol['center_ra']:.3f}, Dec {sol['center_dec']:.3f}, "
          f"rotation {sol['rotation_deg']:.1f} deg, field of view {sol['fov_deg']:.2f} deg")
    print(f"Identified {st['identified']} of {st['detections']} detected stars "
          f"(fit error {st['rms_px']} px, confidence {st['image_confidence']:.2f})")
    named = [m for m in result["matches"] if m["name"]]
    for m in named[:15]:
        print(f"  {m['name']:<20} mag {m['magnitude']:5.2f}  at ({m['x']:.0f}, {m['y']:.0f})  "
              f"confidence {m['confidence']:.2f}")


if __name__ == "__main__":
    main()
