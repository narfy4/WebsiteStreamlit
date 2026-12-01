
"""
FITS WCS star identification.

Uses the celestial coordinates stored in a FITS WCS header
to match detected image stars against the astronomy catalog.
"""

import numpy as np

from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales
from astropy.coordinates import SkyCoord
import astropy.units as u

from ml.detect_stars import detect_stars


MODEL_NAME = "FITS WCS Star Matcher"
MODEL_VERSION = "1.0"


def identify_fits(image_path, catalog, selected_star_id):
    """Identify stars using FITS WCS metadata."""

    with fits.open(image_path, memmap=False) as hdul:
        image_hdu = next(
            (
                hdu for hdu in hdul
                if hdu.data is not None and hdu.data.ndim == 2
            ),
            None
        )

        if image_hdu is None:
            return {
                "solved": False,
                "reason": "No two-dimensional FITS image was found.",
                "detections": 0
            }

        pixels = np.asarray(image_hdu.data, dtype=np.float32)
        header = image_hdu.header.copy()

    finite = np.isfinite(pixels)

    if not finite.any():
        return {
            "solved": False,
            "reason": "FITS image contains no valid pixel data.",
            "detections": 0
        }

    pixels[~finite] = float(np.median(pixels[finite]))

    height, width = pixels.shape

    try:
        wcs = WCS(header).celestial

        if not wcs.has_celestial or wcs.pixel_n_dim != 2:
            raise ValueError("No two-dimensional celestial WCS.")

        scales = np.asarray(
            proj_plane_pixel_scales(wcs),
            dtype=float
        )

        if len(scales) != 2 or not np.all(np.isfinite(scales)):
            raise ValueError("Invalid WCS pixel scale.")

        if np.any(scales <= 0):
            raise ValueError("Invalid WCS pixel scale.")

    except Exception as error:
        return {
            "solved": False,
            "reason": f"Invalid or missing FITS WCS metadata: {error}",
            "detections": 0
        }

    # Detect stars in the original FITS pixel data.
    detections = detect_stars(pixels)

    if not detections:
        return {
            "solved": False,
            "reason": "No stars detected in the FITS image.",
            "detections": 0
        }

    x = np.asarray([star["x"] for star in detections], dtype=float)
    y = np.asarray([star["y"] for star in detections], dtype=float)

    # Convert image pixel coordinates to celestial coordinates.
    detected_sky = wcs.pixel_to_world(x, y)

    detected_positions = SkyCoord(
        ra=detected_sky.ra,
        dec=detected_sky.dec,
        frame="icrs"
    )

    catalog_positions = SkyCoord(
        ra=catalog.ra * u.deg,
        dec=catalog.dec * u.deg,
        frame="icrs"
    )

    nearest_indices, separations, _ = (
        detected_positions.match_to_catalog_sky(catalog_positions)
    )

    # Match tolerance is based on image resolution.
    pixel_scale_arcsec = float(np.max(scales) * 3600)

    tolerance_arcsec = min(
        30.0,
        max(5.0, pixel_scale_arcsec * 5.0)
    )

    matches = []
    used_catalog_indices = set()

    # Assign the closest detections first.
    for detection_index in np.argsort(separations.arcsec):
        catalog_index = int(nearest_indices[detection_index])
        separation = float(separations[detection_index].arcsec)

        if separation > tolerance_arcsec:
            continue

        if catalog_index in used_catalog_indices:
            continue

        used_catalog_indices.add(catalog_index)

        confidence = max(
            0.0,
            1.0 - separation / tolerance_arcsec
        )

        matches.append({
            "star_id": int(catalog.star_id[catalog_index]),
            "name": catalog.name[catalog_index],
            "magnitude": float(catalog.mag[catalog_index]),
            "confidence": confidence,
            "x": float(x[detection_index]),
            "y": float(y[detection_index]),
            "ra": float(detected_sky.ra.deg[detection_index]),
            "dec": float(detected_sky.dec.deg[detection_index]),
        })

    # Never accept an image if its selected star is absent.
    if not any(
        match["star_id"] == selected_star_id
        for match in matches
    ):
        return {
            "solved": False,
            "reason": (
                "Selected star was not detected at its WCS-predicted "
                "position. Check the selected star and FITS metadata."
            ),
            "detections": len(detections)
        }

    # Calculate the image center from the WCS.
    center_world = wcs.pixel_to_world(
        (width - 1) / 2,
        (height - 1) / 2
    )

    center_ra = float(center_world.ra.deg)
    center_dec = float(center_world.dec.deg)

    # Calculate horizontal and vertical field of view.
    fov_x = float(scales[0] * width)
    fov_y = float(scales[1] * height)

    matrix = wcs.pixel_scale_matrix

    rotation = float(
        np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0]))
    )

    return {
        "solved": True,
        "detections": len(detections),
        "matches": matches,
        "solution": {
            "center_ra": center_ra,
            "center_dec": center_dec,
            "fov_deg": fov_x,
            "fov_y_deg": fov_y,
            "rotation_deg": rotation
        },
        "stats": {
            "image_confidence": float(np.mean([
                match["confidence"] for match in matches
            ])),
            "rms_px": 0.0
        }
    }
