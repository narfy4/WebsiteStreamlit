"""
FITS WCS star identification.

Streamlit adapter for the original Flask FITS pipeline in
app/star_identification.py: SEP background estimation/source extraction,
WCS pixel-to-sky conversion, and nearest-neighbor HYG catalog matching.
"""
import numpy as np
import sep

from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales
from astropy.coordinates import SkyCoord
import astropy.units as u


MODEL_NAME = "FITS WCS Star Matcher"
MODEL_VERSION = "1.0"


def identify_fits(image_path, catalog, selected_star_id):
    """Identify stars using the original Flask SEP + celestial WCS method."""
    with fits.open(image_path, memmap=False) as hdul:
        image_hdu = next(
            (hdu for hdu in hdul if hdu.data is not None and hdu.data.ndim == 2),
            None,
        )
        if image_hdu is None:
            return {"solved": False, "reason": "No two-dimensional FITS image was found.", "detections": 0}
        pixels = np.asarray(image_hdu.data, dtype=np.float32)
        header = image_hdu.header.copy()

    finite = np.isfinite(pixels)
    if not finite.any():
        return {"solved": False, "reason": "FITS image contains no valid pixel data.", "detections": 0}
    if not finite.all():
        pixels = pixels.copy()
        pixels[~finite] = float(np.median(pixels[finite]))

    height, width = pixels.shape
    try:
        wcs = WCS(header).celestial
        if not wcs.has_celestial or wcs.pixel_n_dim != 2:
            raise ValueError("No two-dimensional celestial WCS was found.")
        pixel_scales = np.asarray(proj_plane_pixel_scales(wcs), dtype=float)
        if len(pixel_scales) != 2 or not np.all(np.isfinite(pixel_scales)) or np.any(pixel_scales <= 0):
            raise ValueError("Invalid WCS pixel scale.")
    except Exception as error:
        return {"solved": False, "reason": f"Invalid or missing FITS WCS metadata: {error}", "detections": 0}

    # Match the original Flask app/star_identification.py detector exactly:
    # SEP background estimation and source extraction at 2 sigma.
    try:
        sep_pixels = np.ascontiguousarray(pixels, dtype=np.float32)
        background = sep.Background(sep_pixels)
        cleaned = sep_pixels - background.back()
        objects = sep.extract(cleaned, 2.0, err=background.globalrms)
    except Exception as error:
        return {"solved": False, "reason": f"SEP source detection failed: {error}", "detections": 0}

    if len(objects) == 0:
        return {"solved": False, "reason": "No stars detected in the FITS image.", "detections": 0}

    x = np.asarray(objects["x"], dtype=float)
    y = np.asarray(objects["y"], dtype=float)
    detected_sky = SkyCoord.from_pixel(x, y, wcs, origin=0)
    catalog_positions = SkyCoord(
        ra=np.asarray(catalog.ra, dtype=float) * u.deg,
        dec=np.asarray(catalog.dec, dtype=float) * u.deg,
        frame="icrs",
    )
    nearest_indices, separations, _ = detected_sky.match_to_catalog_sky(catalog_positions)

    # Original Flask FITS matcher: 10-arcsecond tolerance, each catalog
    # star assigned to at most one detection.
    matches = []
    used_catalog_indices = set()
    for detection_index, catalog_index in enumerate(nearest_indices):
        catalog_index = int(catalog_index)
        separation = float(separations[detection_index].arcsecond)
        if separation > 10.0 or catalog_index in used_catalog_indices:
            continue
        used_catalog_indices.add(catalog_index)
        matches.append({
            "star_id": int(catalog.star_id[catalog_index]),
            "name": catalog.name[catalog_index],
            "magnitude": float(catalog.mag[catalog_index]),
            "confidence": max(0.0, 1.0 - separation / 10.0),
            "x": float(x[detection_index]),
            "y": float(y[detection_index]),
            "ra": float(detected_sky.ra.deg[detection_index]),
            "dec": float(detected_sky.dec.deg[detection_index]),
        })

    if not any(int(match["star_id"]) == int(selected_star_id) for match in matches):
        return {
            "solved": False,
            "reason": "The selected star was not detected at its WCS-predicted position. Check the selected star and FITS WCS metadata.",
            "detections": len(objects),
        }

    center_world = wcs.pixel_to_world((width - 1) / 2, (height - 1) / 2)
    matrix = wcs.pixel_scale_matrix
    return {
        "solved": True,
        "detections": len(objects),
        "matches": matches,
        "solution": {
            "center_ra": float(center_world.ra.deg),
            "center_dec": float(center_world.dec.deg),
            "fov_deg": float(pixel_scales[0] * width),
            "fov_y_deg": float(pixel_scales[1] * height),
            "rotation_deg": float(np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0]))),
        },
        "stats": {
            "image_confidence": float(np.mean([match["confidence"] for match in matches])),
            "rms_px": 0.0,
        },
    }
