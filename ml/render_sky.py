"""
Synthetic night-sky image generator (step 1 of the star-identification ML work).

Renders realistic wide-field sky photos from the star database and writes the
exact answer for every image, so the detector and matcher can be trained and
scored automatically.

For each image it picks a random sky position, field of view, rotation, focus
blur, sky brightness, light-pollution gradient and noise level, then projects
every catalog star in view onto the image with a gnomonic (tangent-plane)
projection -- the same projection an ordinary camera lens produces.

Output (default: datasets/synthetic/):
    sky_00000.png        the image (8-bit grayscale)
    sky_00000.json       ground truth: image metadata + every star drawn
                         (star_id, hyg_id, name, magnitude, x, y, ra, dec, snr)
    manifest.csv         one row per image
    previews/            (with --preview) copies with the answers circled

Usage (from the Website folder):
    python ml/render_sky.py --count 200
    python ml/render_sky.py --count 5 --preview --seed 1
    python ml/render_sky.py --center 83.8 -5.4 --fov 30 --preview   # Orion

Coordinates follow the site's star table: RA and Dec in degrees.
Images are oriented like a photo of the sky: north up, east to the LEFT,
then rotated by `rotation_deg` (counter-clockwise).
"""
import argparse
import csv
import json
import math
import sqlite3
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DEFAULT_DB = ROOT / "demo_data" / "astronomy_hyg.db"
DEFAULT_OUT = ROOT / "datasets" / "synthetic"


# ----------------------------------------------------------------------------
# Catalog
# ----------------------------------------------------------------------------

def load_catalog(db_path, mag_limit):
    """Load every star brighter than mag_limit as numpy arrays."""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT star_id, hyg_id, name, right_ascension, declination, apparent_magnitude "
        "FROM star WHERE apparent_magnitude IS NOT NULL AND apparent_magnitude <= ?",
        (mag_limit,),
    ).fetchall()
    con.close()
    if not rows:
        raise SystemExit(f"No stars found in {db_path}")
    star_id, hyg_id, name, ra, dec, mag = zip(*rows)
    ra_rad = np.radians(np.array(ra, dtype=float))
    dec_rad = np.radians(np.array(dec, dtype=float))
    return {
        "star_id": np.array(star_id),
        "hyg_id": np.array(hyg_id),
        "name": list(name),
        "ra": np.array(ra, dtype=float),
        "dec": np.array(dec, dtype=float),
        "mag": np.array(mag, dtype=float),
        # unit vectors, for fast "which stars are in view" tests
        "xyz": np.stack([np.cos(dec_rad) * np.cos(ra_rad),
                         np.cos(dec_rad) * np.sin(ra_rad),
                         np.sin(dec_rad)], axis=1),
    }

def load_catalog_postgres(mag_limit):
    """Load the same HYG catalog from the existing PostgreSQL database."""
    from ml.postgres_catalog import fetch_render_catalog_rows
    rows = fetch_render_catalog_rows(mag_limit)
    if not rows:
        raise SystemExit("No stars found in the configured PostgreSQL database.")
    star_id, hyg_id, name, ra, dec, mag = zip(*rows)
    ra_rad = np.radians(np.array(ra, dtype=float))
    dec_rad = np.radians(np.array(dec, dtype=float))
    return {
        "star_id": np.array(star_id),
        "hyg_id": np.array(hyg_id),
        "name": list(name),
        "ra": np.array(ra, dtype=float),
        "dec": np.array(dec, dtype=float),
        "mag": np.array(mag, dtype=float),
        "xyz": np.stack([np.cos(dec_rad) * np.cos(ra_rad),
                         np.cos(dec_rad) * np.sin(ra_rad),
                         np.sin(dec_rad)], axis=1),
    }


# ----------------------------------------------------------------------------
# Geometry
# ----------------------------------------------------------------------------

def project(catalog, ra0, dec0, rotation_deg, fov_deg, width, height):
    """Gnomonic projection of the catalog onto the image plane.

    Returns (indices, x, y) for stars in front of the camera and inside the
    image (with a small margin so partly visible stars still get drawn).
    """
    ra0r, dec0r = math.radians(ra0), math.radians(dec0)
    center = np.array([math.cos(dec0r) * math.cos(ra0r),
                       math.cos(dec0r) * math.sin(ra0r),
                       math.sin(dec0r)])
    # Only stars within the image's half-diagonal angle (+ margin) can be in view.
    focal = (width / 2) / math.tan(math.radians(fov_deg) / 2)  # pixels
    half_diag = math.atan(math.hypot(width, height) / 2 / focal)
    cos_c = catalog["xyz"] @ center
    candidates = np.nonzero(cos_c > math.cos(half_diag + math.radians(1)))[0]

    ra = np.radians(catalog["ra"][candidates])
    dec = np.radians(catalog["dec"][candidates])
    cc = cos_c[candidates]
    # standard coordinates (tangent plane), xi toward east, eta toward north
    xi = np.cos(dec) * np.sin(ra - ra0r) / cc
    eta = (math.cos(dec0r) * np.sin(dec)
           - math.sin(dec0r) * np.cos(dec) * np.cos(ra - ra0r)) / cc

    # Photo orientation: east is LEFT, north is UP, then rotate the camera.
    u, v = -xi, eta
    theta = math.radians(rotation_deg)
    ur = u * math.cos(theta) - v * math.sin(theta)
    vr = u * math.sin(theta) + v * math.cos(theta)
    x = width / 2 + focal * ur
    y = height / 2 - focal * vr

    margin = 10
    inside = (x > -margin) & (x < width + margin) & (y > -margin) & (y < height + margin)
    return candidates[inside], x[inside], y[inside]


def pixel_to_sky(x, y, ra0, dec0, rotation_deg, fov_deg, width, height):
    """Inverse of project(): image pixel -> (RA, Dec) in degrees.

    The matcher will need this to report detected_right_ascension/declination.
    """
    focal = (width / 2) / math.tan(math.radians(fov_deg) / 2)
    ur = (x - width / 2) / focal
    vr = (height / 2 - y) / focal
    theta = math.radians(rotation_deg)
    u = ur * math.cos(theta) + vr * math.sin(theta)
    v = -ur * math.sin(theta) + vr * math.cos(theta)
    xi, eta = -u, v
    ra0r, dec0r = math.radians(ra0), math.radians(dec0)
    rho = math.hypot(xi, eta)
    c = math.atan(rho)
    if rho == 0:
        return ra0, dec0
    dec = math.asin(math.cos(c) * math.sin(dec0r) + eta * math.sin(c) * math.cos(dec0r) / rho)
    ra = ra0r + math.atan2(xi * math.sin(c),
                           rho * math.cos(dec0r) * math.cos(c) - eta * math.sin(dec0r) * math.sin(c))
    return math.degrees(ra) % 360, math.degrees(dec)


# ----------------------------------------------------------------------------
# Rendering
# ----------------------------------------------------------------------------

def render(width, height, xs, ys, mags, params, rng):
    """Draw the stars as Gaussian blobs on a noisy, light-polluted sky.

    Returns (8-bit image array, per-star peak signal-to-noise ratio).
    """
    sigma = params["psf_sigma"]
    noise = params["noise_sigma"]
    sky = np.full((height, width), params["sky_level"], dtype=np.float32)

    # light-pollution gradient (brighter toward one edge, like a city glow)
    gy, gx = np.mgrid[0:height, 0:width].astype(np.float32)
    angle = params["gradient_angle"]
    ramp = (gx * math.cos(angle) + gy * math.sin(angle))
    ramp = (ramp - ramp.min()) / max(float(np.ptp(ramp)), 1.0)
    sky += params["gradient_strength"] * ramp ** 2

    # Peak brightness: a star at the detection limit peaks at snr_limit * noise.
    peaks = params["snr_limit"] * noise * 10 ** (-0.4 * (mags - params["mag_limit"]))

    stars = np.zeros_like(sky)
    for x, y, peak in zip(xs, ys, peaks):
        # bright stars get wider wings (scattering in real optics)
        s = sigma * (1 + 0.12 * max(0.0, math.log10(peak / (params["snr_limit"] * noise))))
        r = int(math.ceil(4 * s))
        x0, x1 = max(int(x) - r, 0), min(int(x) + r + 1, width)
        y0, y1 = max(int(y) - r, 0), min(int(y) + r + 1, height)
        if x0 >= x1 or y0 >= y1:
            continue
        py, px = np.mgrid[y0:y1, x0:x1]
        stars[y0:y1, x0:x1] += peak * np.exp(-((px - x) ** 2 + (py - y) ** 2) / (2 * s * s))

    image = sky + stars + rng.normal(0, noise, sky.shape).astype(np.float32)

    # hot pixels: bright single pixels that are NOT stars (detector distractors)
    hot = []
    for _ in range(params["hot_pixels"]):
        hx, hy = int(rng.integers(0, width)), int(rng.integers(0, height))
        image[hy, hx] += rng.uniform(60, 200)
        hot.append([hx, hy])

    image = np.clip(image, 0, 255).astype(np.uint8)  # bright stars saturate, as in real photos
    snr = peaks / noise
    return image, snr, hot


def random_params(rng, args):
    fov = args.fov if args.fov else float(rng.uniform(*args.fov_range))
    if args.center:
        ra0, dec0 = args.center
    else:
        # uniform over the whole sphere
        ra0 = float(rng.uniform(0, 360))
        dec0 = math.degrees(math.asin(rng.uniform(-1, 1)))
    return {
        "center_ra": ra0,
        "center_dec": dec0,
        "fov_deg": fov,
        "rotation_deg": float(rng.uniform(0, 360)) if args.rotation is None else args.rotation,
        "psf_sigma": float(rng.uniform(0.8, 2.2)),          # focus / seeing blur (px)
        "sky_level": float(rng.uniform(5, 45)),             # background brightness
        "gradient_strength": float(rng.uniform(0, 40)),     # light pollution
        "gradient_angle": float(rng.uniform(0, 2 * math.pi)),
        "noise_sigma": float(rng.uniform(2, 7)),
        "mag_limit": float(rng.uniform(args.mag_limit - 1.5, args.mag_limit)),  # exposure depth
        "snr_limit": 3.0,
        "hot_pixels": int(rng.integers(0, args.max_hot_pixels + 1)),
    }


def draw_preview(image, truth, path):
    """Circle every star that should be detectable (snr >= 5), label named ones."""
    preview = Image.fromarray(image).convert("RGB")
    draw = ImageDraw.Draw(preview)
    for star in truth["stars"]:
        if star["snr"] < 5 or not star["in_frame"]:
            continue
        x, y = star["x"], star["y"]
        r = 6 + min(10, star["snr"] ** 0.3)
        draw.ellipse([x - r, y - r, x + r, y + r], outline=(0, 220, 120))
        if star["name"]:
            draw.text((x + r + 2, y - 6), star["name"], fill=(255, 210, 80))
    for hx, hy in truth["hot_pixels"]:
        draw.rectangle([hx - 4, hy - 4, hx + 4, hy + 4], outline=(255, 60, 60))
    preview.save(path)


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=int, default=20, help="number of images")
    parser.add_argument("--size", type=int, nargs=2, default=[1024, 768], metavar=("W", "H"))
    parser.add_argument("--fov", type=float, help="fixed horizontal field of view (deg)")
    parser.add_argument("--fov-range", type=float, nargs=2, default=[15, 60], metavar=("MIN", "MAX"))
    parser.add_argument("--center", type=float, nargs=2, metavar=("RA", "DEC"),
                        help="fixed center in degrees (default: random)")
    parser.add_argument("--rotation", type=float, help="fixed rotation in degrees (default: random)")
    parser.add_argument("--mag-limit", type=float, default=7.0,
                        help="faintest magnitude an image can reach (default 7.0)")
    parser.add_argument("--max-hot-pixels", type=int, default=25)
    parser.add_argument("--seed", type=int, default=0, help="random seed (same seed = same images)")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--postgres", action="store_true", help="load the catalog from PostgreSQL using .env")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--preview", action="store_true", help="also save annotated previews")
    args = parser.parse_args()

    width, height = args.size
    rng = np.random.default_rng(args.seed)
    catalog = load_catalog_postgres(args.mag_limit) if args.postgres else load_catalog(args.db, args.mag_limit)
    args.out.mkdir(parents=True, exist_ok=True)
    if args.preview:
        (args.out / "previews").mkdir(exist_ok=True)

    manifest_rows = []
    for i in range(args.count):
        params = random_params(rng, args)
        idx, xs, ys = project(catalog, params["center_ra"], params["center_dec"],
                              params["rotation_deg"], params["fov_deg"], width, height)
        visible = catalog["mag"][idx] <= params["mag_limit"]
        idx, xs, ys = idx[visible], xs[visible], ys[visible]
        image, snr, hot = render(width, height, xs, ys, catalog["mag"][idx], params, rng)

        stars = []
        for j, star_index in enumerate(idx):
            x, y = float(xs[j]), float(ys[j])
            stars.append({
                "star_id": int(catalog["star_id"][star_index]),
                "hyg_id": int(catalog["hyg_id"][star_index]),
                "name": catalog["name"][star_index],
                "magnitude": float(catalog["mag"][star_index]),
                "ra": float(catalog["ra"][star_index]),
                "dec": float(catalog["dec"][star_index]),
                "x": round(x, 2),
                "y": round(y, 2),
                "in_frame": 0 <= x < width and 0 <= y < height,
                "snr": round(float(snr[j]), 1),
            })
        stars.sort(key=lambda s: s["magnitude"])

        stem = f"sky_{i:05d}"
        truth = {"file": f"{stem}.png", "width": width, "height": height, **params,
                 "hot_pixels": hot, "stars": stars}
        Image.fromarray(image).save(args.out / f"{stem}.png")
        (args.out / f"{stem}.json").write_text(json.dumps(truth, indent=1, ensure_ascii=False),
                                               encoding="utf-8")
        if args.preview:
            draw_preview(image, truth, args.out / "previews" / f"{stem}.png")

        detectable = sum(1 for s in stars if s["in_frame"] and s["snr"] >= 5)
        manifest_rows.append({
            "file": truth["file"], "center_ra": round(params["center_ra"], 4),
            "center_dec": round(params["center_dec"], 4), "fov_deg": round(params["fov_deg"], 2),
            "rotation_deg": round(params["rotation_deg"], 2), "stars_drawn": len(stars),
            "stars_detectable": detectable, "hot_pixels": len(hot),
        })
        print(f"{stem}: center ({params['center_ra']:.1f}, {params['center_dec']:.1f}), "
              f"fov {params['fov_deg']:.0f} deg, {detectable} detectable stars")

    with open(args.out / "manifest.csv", "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(manifest_rows[0]))
        writer.writeheader()
        writer.writerows(manifest_rows)
    print(f"\nWrote {args.count} images to {args.out}")


if __name__ == "__main__":
    main()
