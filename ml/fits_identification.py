"""
FITS WCS identification with Flask-compatible primary behavior.

The primary path mirrors app/identification.py::_identify_fits from the
original Flask repository. If that detector finds no sources, the legacy
SEP-based FITS pipeline from app/star_identification.py is used as a
fallback so low-contrast reference FITS images such as Fomalhaut remain
identifiable.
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


def _match_sources(x, y, wcs, catalog, selected_star_id, tolerance_arcsec):
    """Convert detected pixels to sky coordinates and match the HYG catalog."""
    sky_positions = wcs.pixel_to_world(x, y)
    detected_ra = np.asarray(sky_positions.ra.deg, dtype=float)
    detected_dec = np.asarray(sky_positions.dec.deg, dtype=float)

    catalog_positions = SkyCoord(
        ra=np.asarray(catalog.ra, dtype=float) * u.deg,
        dec=np.asarray(catalog.dec, dtype=float) * u.deg,
        frame="icrs",
    )
    detection_positions = SkyCoord(
        ra=detected_ra * u.deg,
        dec=detected_dec * u.deg,
        frame="icrs",
    )
    nearest_indices, separations, _ = detection_positions.match_to_catalog_sky(
        catalog_positions
    )

    matches = []
    used_catalog_indices = set()
    # Flask's app/identification.py processes closest positional matches first.
    for detection_index in np.argsort(separations.arcsec):
        catalog_index = int(nearest_indices[detection_index])
        separation = float(separations[detection_index].arcsec)
        if separation > tolerance_arcsec or catalog_index in used_catalog_indices:
            continue
        used_catalog_indices.add(catalog_index)
        matches.append({
            "star_id": int(catalog.star_id[catalog_index]),
            "name": catalog.name[catalog_index],
            "magnitude": float(catalog.mag[catalog_index]),
            "confidence": max(0.0, 1.0 - separation / tolerance_arcsec),
            "x": float(x[detection_index]),
            "y": float(y[detection_index]),
            "ra": float(detected_ra[detection_index]),
            "dec": float(detected_dec[detection_index]),
        })

    if not any(int(match["star_id"]) == int(selected_star_id) for match in matches):
        return None

    return matches


def identify_fits(image_path, catalog, selected_star_id):
    """Identify FITS sources using the original Flask WCS matching workflow."""
    with fits.open(image_path, memmap=False) as hdul:
        image_hdu = next(
            (hdu for hdu in hdul if hdu.data is not None and hdu.data.ndim == 2),
            None,
        )
        if image_hdu is None:
            return {
                "solved": False,
                "reason": "No two-dimensional FITS image was found.",
                "detections": 0,
            }
        pixels = np.asarray(image_hdu.data, dtype=np.float32)
        header = image_hdu.header.copy()

    finite = np.isfinite(pixels)
    if not finite.any():
        return {
            "solved": False,
            "reason": "The FITS image contains no valid pixel data.",
            "detections": 0,
        }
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
        return {
            "solved": False,
            "reason": f"FITS WCS metadata is missing or invalid: {error}",
            "detections": 0,
        }

    # Exact primary detector used by the original Flask upload route.
    detections = detect_stars(pixels)
    detection_count = len(detections)
    matches = None
    used_sep_fallback = False

    if detections:
        x = np.asarray([item["x"] for item in detections], dtype=float)
        y = np.asarray([item["y"] for item in detections], dtype=float)
        pixel_scale_arcsec = float(np.max(pixel_scales) * 3600)
        tolerance_arcsec = min(30.0, max(5.0, pixel_scale_arcsec * 5.0))
        matches = _match_sources(
            x, y, wcs, catalog, selected_star_id, tolerance_arcsec
        )

    # Compatibility fallback: the original standalone Flask FITS tool used
    # SEP at 2 sigma and a 10-arcsecond catalog tolerance. It recovers faint
    # sources in FITS images where the upload detector returns zero detections.
    if not detections:
        try:
            import sep
            sep_pixels = np.ascontiguousarray(pixels, dtype=np.float32)
            background = sep.Background(sep_pixels)
            cleaned = sep_pixels - background.back()
            objects = sep.extract(cleaned, 2.0, err=background.globalrms)
            detection_count = len(objects)
            if detection_count:
                x = np.asarray(objects["x"], dtype=float)
                y = np.asarray(objects["y"], dtype=float)
                matches = _match_sources(
                    x, y, wcs, catalog, selected_star_id, 10.0
                )
                used_sep_fallback = True
        except Exception as error:
            return {
                "solved": False,
                "reason": f"Both FITS source detection methods failed: {error}",
                "detections": 0,
            }

    if not matches:
        reason = (
            "The selected star was not detected at its WCS-predicted position. "
            "Check the selected star and FITS WCS metadata."
            if detection_count
            else "No stars were detected in the FITS image."
        )
        return {"solved": False, "reason": reason, "detections": detection_count}

    center_world = wcs.pixel_to_world((width - 1) / 2, (height - 1) / 2)
    matrix = wcs.pixel_scale_matrix
    return {
        "solved": True,
        "detections": detection_count,
        "matches": matches,
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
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
        "detector": "SEP fallback" if used_sep_fallback else "Original Flask detector",
    }
}
