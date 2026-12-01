"""
Baseline star detector (step 2 of the star-identification work). No ML yet:
this is the classical method the ML model will be compared against.

How it works:
  1. Estimate the sky background (including light-pollution gradients) from
     the median of 32x32 tiles, smoothly interpolated, and subtract it.
  2. Estimate the noise level from what is left (robust median absolute deviation).
  3. Blur slightly with a Gaussian ("matched filter") so faint stars stand
     out from pixel noise, and keep local peaks above `threshold` x noise.
  4. Reject hot pixels: a real star spreads light into its neighbors; a hot
     pixel is a single bright pixel.
  5. Measure each star's center (brightness-weighted centroid) and total
     brightness (flux), which the matcher will use to order stars.

Usage (from the Website folder):
    python ml/detect_stars.py datasets/synthetic/sky_00000.png
    python ml/detect_stars.py datasets/synthetic --out datasets/detections

From code (e.g. the upload route):
    from ml.detect_stars import detect_stars
    stars = detect_stars(numpy_grayscale_array)   # list of dicts, brightest first
"""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image

DEFAULTS = {
    "tile": 32,            # background tile size (px)
    "smooth_sigma": 1.2,   # matched-filter blur (px)
    "threshold": 5.0,      # detection threshold in units of the (smoothed) noise
    "min_separation": 4,   # two peaks closer than this (px) are one star
    "min_neighbors": 2,    # hot-pixel test: neighbors that must share the light
    "box": 3,              # centroid half-width (px) -> 7x7 box
}


# ----------------------------------------------------------------------------
# Helpers (numpy only, so nothing extra to install)
# ----------------------------------------------------------------------------

def load_gray(path):
    """Load any image as a float32 grayscale array."""
    return np.asarray(Image.open(path).convert("L"), dtype=np.float32)


def gaussian_blur(image, sigma):
    radius = max(1, int(math.ceil(3 * sigma)))
    k = np.exp(-np.arange(-radius, radius + 1) ** 2 / (2 * sigma * sigma))
    k /= k.sum()
    padded = np.pad(image, radius, mode="reflect")
    rows = np.apply_along_axis(lambda r: np.convolve(r, k, mode="valid"), 1, padded)
    return np.apply_along_axis(lambda c: np.convolve(c, k, mode="valid"), 0, rows)


def background_map(image, tile):
    """Estimate background using padded tiles and bilinear interpolation."""
    h, w = image.shape

    if h == 0 or w == 0:
        raise ValueError("Image cannot be empty.")

    # Calculate the number of tiles needed, including partial edge tiles.
    ny = max(1, math.ceil(h / tile))
    nx = max(1, math.ceil(w / tile))

    padded_h = ny * tile
    padded_w = nx * tile

    # Pad edge pixels so the image can be divided evenly.
    padded = np.pad(
        image,
        ((0, padded_h - h), (0, padded_w - w)),
        mode="edge"
    )

    # Divide the image into tiles.
    tiles = padded.reshape(ny, tile, nx, tile)

    # Calculate the median background level of each tile.
    medians = np.median(
        tiles.transpose(0, 2, 1, 3).reshape(ny, nx, -1),
        axis=2
    )

    # Calculate tile-center coordinates.
    yc = (np.arange(ny) + 0.5) * tile
    xc = (np.arange(nx) + 0.5) * tile

    # Interpolate horizontally.
    rows = np.array([
        np.interp(np.arange(w), xc, medians[i])
        for i in range(ny)
    ])

    # Interpolate vertically.
    background = np.array([
        np.interp(np.arange(h), yc, rows[:, j])
        for j in range(w)
    ]).T

    return background


def robust_sigma(values):
    med = np.median(values)
    return 1.4826 * np.median(np.abs(values - med))


def local_maxima(image):
    """True where a pixel is >= all 8 neighbors."""
    p = np.pad(image, 1, mode="constant", constant_values=-np.inf)
    h, w = image.shape
    is_max = np.ones_like(image, dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                is_max &= image >= p[1 + dy: 1 + dy + h, 1 + dx: 1 + dx + w]
    return is_max


# ----------------------------------------------------------------------------
# Detector
# ----------------------------------------------------------------------------

def detect_stars(image, **options):
    """Find stars in a 2-D grayscale array.

    Returns a list of {x, y, flux, peak, snr, saturated}, brightest first.
    x/y are sub-pixel positions (0,0 = center of the top-left pixel).
    """
    opt = {**DEFAULTS, **options}
    image = np.asarray(image, dtype=np.float32)
    if image.ndim == 3:
        image = image.mean(axis=2)
    h, w = image.shape
    saturation = float(image.max())

    residual = image - background_map(image, opt["tile"])
    noise = max(robust_sigma(residual), 1e-3)
    smooth = gaussian_blur(residual, opt["smooth_sigma"])
    smooth_noise = max(robust_sigma(smooth), 1e-3)

    candidates = np.argwhere(local_maxima(smooth) & (smooth > opt["threshold"] * smooth_noise))
    # brightest first, then drop weaker peaks too close to a kept one
    order = np.argsort(-smooth[candidates[:, 0], candidates[:, 1]])
    candidates = candidates[order]

    kept = []
    taken = np.zeros((h, w), dtype=bool)
    b = opt["box"]
    for y, x in candidates:
        if taken[y, x]:
            continue
        # hot-pixel test on the unsmoothed image
        y0, y1, x0, x1 = max(y - 1, 0), min(y + 2, h), max(x - 1, 0), min(x + 2, w)
        patch = residual[y0:y1, x0:x1]
        peak = residual[y, x]
        neighbors = int(np.sum(patch > max(0.2 * peak, 2 * noise))) - 1
        if neighbors < opt["min_neighbors"]:
            continue

        # centroid + flux in a (2b+1)^2 box
        y0, y1, x0, x1 = max(y - b, 0), min(y + b + 1, h), max(x - b, 0), min(x + b + 1, w)
        box = np.clip(residual[y0:y1, x0:x1], 0, None)
        total = float(box.sum())
        if total <= 0:
            continue
        gy, gx = np.mgrid[y0:y1, x0:x1]
        cx = float((box * gx).sum() / total)
        cy = float((box * gy).sum() / total)
        saturated = bool(image[y, x] >= saturation - 0.5 and saturation >= 250)

        # suppress nearby peaks (saturated stars are wide, so suppress more)
        r = opt["min_separation"] * (2 if saturated else 1)
        taken[max(y - r, 0): y + r + 1, max(x - r, 0): x + r + 1] = True

        kept.append({
            "x": round(cx, 2),
            "y": round(cy, 2),
            "flux": round(total, 1),
            "peak": round(float(peak), 1),
            "snr": round(float(smooth[y, x] / smooth_noise), 1),
            "saturated": saturated,
        })

    kept.sort(key=lambda s: -s["flux"])
    return kept


# ----------------------------------------------------------------------------
# Command line
# ----------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("input", type=Path, help="an image, or a folder of sky_*.png images")
    parser.add_argument("--out", type=Path, default=Path("datasets/detections"),
                        help="folder for <image>.json detection files")
    parser.add_argument("--threshold", type=float, default=DEFAULTS["threshold"])
    args = parser.parse_args()

    paths = sorted(args.input.glob("sky_*.png")) if args.input.is_dir() else [args.input]
    args.out.mkdir(parents=True, exist_ok=True)
    for path in paths:
        stars = detect_stars(load_gray(path), threshold=args.threshold)
        (args.out / f"{path.stem}.json").write_text(
            json.dumps({"file": path.name, "detections": stars}, indent=1), encoding="utf-8")
        print(f"{path.name}: {len(stars)} stars")


if __name__ == "__main__":
    main()
