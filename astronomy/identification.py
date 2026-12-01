"""Streamlit adapter for the original astronomy identification backend.

The detector, geometric matcher, FITS WCS matcher, confidence calculations,
selected-star validation, and reference-image comparison are ported from the
original Flask project's app/identification.py and ml/ package. PostgreSQL
access uses the existing psycopg2 connection; the database schema is unchanged.
"""
from __future__ import annotations

from pathlib import Path
import logging

import numpy as np
from PIL import Image, ImageOps

from ml.detect_stars import detect_stars
from ml.match_stars import MODEL_NAME, MODEL_VERSION, SETTINGS, Catalog, identify
from ml.fits_identification import identify_fits
from ml.sep_fits_fallback import identify_fits_with_sep

MAX_WORKING_WIDTH = 1600
_catalog: Catalog | None = None


def get_catalog(conn) -> Catalog:
    """Load the same magnitude-limited HYG catalog used by the Flask backend."""
    global _catalog
    if _catalog is None:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT star_id, name, right_ascension, declination,
                       apparent_magnitude
                FROM star
                WHERE apparent_magnitude IS NOT NULL
                  AND apparent_magnitude <= %s
                  AND right_ascension IS NOT NULL
                  AND declination IS NOT NULL
                """,
                (SETTINGS["catalog_mag_limit"],),
            )
            _catalog = Catalog(cur.fetchall())
    return _catalog


def _star_radial_profile(pixels, x, y, radius=12, bins=16):
    """Original normalized radial brightness profile used for reference checks."""
    if pixels is None or pixels.ndim != 2:
        return None
    height, width = pixels.shape
    center_x, center_y = int(round(float(x))), int(round(float(y)))
    if not (0 <= center_x < width and 0 <= center_y < height):
        return None
    padded = np.pad(pixels, ((radius, radius), (radius, radius)), mode="edge")
    px, py = center_x + radius, center_y + radius
    patch = padded[py-radius:py+radius+1, px-radius:px+radius+1]
    yy, xx = np.indices(patch.shape)
    distances = np.sqrt((xx-radius)**2 + (yy-radius)**2)
    outer = patch[distances >= radius * 0.75]
    if outer.size == 0:
        return None
    signal = np.clip(patch - float(np.median(outer)), 0.0, None)
    edges = np.linspace(0.0, radius + 1e-6, bins + 1)
    profile = np.zeros(bins, dtype=np.float32)
    for i in range(bins):
        annulus = (distances >= edges[i]) & (distances < edges[i+1])
        values = signal[annulus]
        if values.size:
            profile[i] = float(np.mean(values))
    total = float(profile.sum())
    if not np.isfinite(total) or total <= 0:
        return None
    return profile / total


def _load_comparison_pixels(image_path):
    image_path = Path(image_path)
    if image_path.suffix.lower() in {".fits", ".fit", ".fts"}:
        from astropy.io import fits
        with fits.open(image_path, memmap=False) as hdul:
            hdu = next((h for h in hdul if h.data is not None and h.data.ndim == 2), None)
            if hdu is None:
                return None
            pixels = np.asarray(hdu.data, dtype=np.float32)
    else:
        with Image.open(image_path) as source:
            pixels = np.asarray(ImageOps.exif_transpose(source).convert("L"), dtype=np.float32)
    if pixels.ndim != 2:
        return None
    finite = np.isfinite(pixels)
    if not finite.any():
        return None
    pixels[~finite] = float(np.median(pixels[finite]))
    return pixels


def _compare_with_prior_uploads(conn, image_id, selected_star_id, image_path,
                                selected_x, selected_y, limit=25):
    """Compare the selected star against prior successful uploads of that star."""
    result = {
        "status": "no_reference_images",
        "method": "normalized_radial_brightness_profile",
        "compared_images": 0,
        "best_similarity_percent": None,
        "references": [],
    }
    try:
        current_profile = _star_radial_profile(
            _load_comparison_pixels(image_path), selected_x, selected_y
        )
        if current_profile is None:
            result.update(status="unavailable", message="Could not extract a usable brightness profile from the uploaded image.")
            return result

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT i.image_id, i.file_path, ir.x_position, ir.y_position
                FROM image i
                JOIN identificationresult ir ON ir.image_id = i.image_id
                WHERE i.star_id = %s
                  AND ir.star_id = %s
                  AND i.file_path LIKE 'uploaded_star_images/%%'
                  AND i.image_id <> %s
                ORDER BY i.image_id DESC
                LIMIT %s
                """,
                (selected_star_id, selected_star_id, image_id, limit),
            )
            prior_uploads = cur.fetchall()

        dataset_root = Path(image_path).parent.parent.resolve()
        comparisons = []
        for prior_id, file_path, x, y in prior_uploads:
            if not file_path:
                continue
            reference_path = (dataset_root / file_path).resolve()
            if not reference_path.is_relative_to(dataset_root) or not reference_path.is_file():
                continue
            profile = _star_radial_profile(_load_comparison_pixels(reference_path), x, y)
            if profile is None:
                continue
            denominator = float(np.linalg.norm(current_profile) * np.linalg.norm(profile))
            if denominator <= 0:
                continue
            similarity = float(np.clip(np.dot(current_profile, profile) / denominator, 0.0, 1.0))
            comparisons.append({"image_id": int(prior_id), "similarity_percent": round(similarity * 100.0, 1)})
        comparisons.sort(key=lambda item: item["similarity_percent"], reverse=True)
        if comparisons:
            result.update(
                status="compared",
                compared_images=len(comparisons),
                best_similarity_percent=comparisons[0]["similarity_percent"],
                references=comparisons[:5],
            )
        return result
    except Exception:
        logging.getLogger(__name__).exception("Reference-image comparison failed.")
        result.update(status="unavailable", message="The image was identified, but reference comparison could not be completed.")
        return result


def _get_model_version(conn, model_name, model_version):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT model_version_id FROM mlmodelversion WHERE model_name=%s AND version=%s",
            (model_name, model_version),
        )
        row = cur.fetchone()
        if row:
            return row[0]
        cur.execute(
            "INSERT INTO mlmodelversion (model_name, version) VALUES (%s, %s) RETURNING model_version_id",
            (model_name, model_version),
        )
        return cur.fetchone()[0]


def identify_upload(conn, image_id, selected_star_id, image_path,
                    center_ra=None, center_dec=None, field_of_view=None):
    """Run the original upload-identification workflow using the Streamlit DB connection.

    The caller owns the transaction: it must commit only when status == 'solved',
    and roll back/delete the uploaded file otherwise.
    """
    image_path = Path(image_path)
    is_fits = image_path.suffix.lower() in {".fits", ".fit", ".fts"}
    catalog = get_catalog(conn)

    if is_fits:
        result = identify_fits(image_path, catalog, selected_star_id)
        # Preserve the original Flask FITS detector as the primary path.
        # If it finds zero sources, try the legacy SEP FITS implementation
        # retained from app/star_identification.py.
        if not result.get("solved") and result.get("detections", 0) == 0:
            fallback = identify_fits_with_sep(image_path, catalog, selected_star_id)
            if fallback.get("solved"):
                result = fallback
        model_name = "FITS WCS Star Matcher"
        model_version = "1.0"
        scale = 1.0
    else:
        if center_ra is None or center_dec is None or field_of_view is None:
            return {
                "status": "skipped",
                "message": "Enter the center RA/Dec and field of view to identify this image.",
            }
        with Image.open(image_path) as source:
            image = ImageOps.exif_transpose(source).convert("L")
        full_width, full_height = image.size
        scale = 1.0
        if full_width > MAX_WORKING_WIDTH:
            scale = MAX_WORKING_WIDTH / full_width
            image = image.resize(
                (MAX_WORKING_WIDTH, round(full_height * scale)),
                Image.Resampling.LANCZOS,
            )
        pixels = np.asarray(image, dtype=np.float32)
        height, width = pixels.shape
        detections = detect_stars(pixels)
        result = identify(
            detections, width, height, center_ra, center_dec,
            field_of_view, catalog, anchor_star_id=selected_star_id,
        )
        model_name, model_version = MODEL_NAME, MODEL_VERSION

    detections_count = result.get("detections", result.get("stats", {}).get("detections", 0))
    if not result.get("solved"):
        return {
            "status": "not_solved",
            "detections": detections_count,
            "message": (
                f"Found {detections_count} stars but could not identify the image: "
                f"{result.get('reason', 'identification failed')}"
            ),
        }

    named = [m for m in result["matches"] if m.get("star_id") is not None]
    if not any(int(m["star_id"]) == int(selected_star_id) for m in named):
        return {
            "status": "not_solved",
            "detections": detections_count,
            "identified": len(named),
            "message": "The selected star was not found. The identification was rejected.",
        }

    model_version_id = _get_model_version(conn, model_name, model_version)
    rows = [
        (
            image_id, model_version_id, m["star_id"],
            round(m["x"] / scale, 2), round(m["y"] / scale, 2),
            m["confidence"], m["ra"], m["dec"],
        )
        for m in named
    ]
    with conn.cursor() as cur:
        if rows:
            cur.executemany(
                """
                INSERT INTO identificationresult
                    (image_id, model_version_id, star_id, x_position, y_position,
                     confidence_score, detected_right_ascension, detected_declination)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                """,
                rows,
            )
        solution = result["solution"]
        cur.execute(
            """
            UPDATE image
            SET center_right_ascension=%s, center_declination=%s, field_of_view=%s
            WHERE image_id=%s
            """,
            (solution["center_ra"], solution["center_dec"], solution["fov_deg"], image_id),
        )

    top = sorted(named, key=lambda m: m["magnitude"])[:20]
    hyg = {}
    if top:
        ids = [m["star_id"] for m in top]
        with conn.cursor() as cur:
            cur.execute("SELECT star_id, hyg_id FROM star WHERE star_id = ANY(%s)", (ids,))
            hyg = dict(cur.fetchall())

    selected_match = next(m for m in named if int(m["star_id"]) == int(selected_star_id))
    reference_comparison = _compare_with_prior_uploads(
        conn, image_id, selected_star_id, image_path,
        selected_match["x"] / scale, selected_match["y"] / scale,
    )
    response = {
        "status": "solved",
        "model": f"{model_name} v{model_version}",
        "detections": detections_count,
        "identified": len(named),
        "image_confidence": result["stats"]["image_confidence"],
        "fit_error_px": round(result["stats"]["rms_px"] / scale, 2),
        "solution": solution,
        "reference_comparison": reference_comparison,
        "stars": [
            {
                "star_id": m["star_id"],
                "hyg_id": hyg.get(m["star_id"]),
                "name": m["name"],
                "magnitude": m["magnitude"],
                "confidence": m["confidence"],
                "x": round(m["x"] / scale, 1),
                "y": round(m["y"] / scale, 1),
            }
            for m in top
        ],
        "matches": named,
    }
    return response
