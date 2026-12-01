"""SEP fallback for FITS images the original detector cannot resolve.

This preserves the original standalone Flask FITS tool's SEP-based
source extraction as an additional recovery path; the original
ml.fits_identification implementation remains unchanged.
"""
import numpy as np
import sep
import astropy.units as u
from astropy.io import fits
from astropy.wcs import WCS
from astropy.coordinates import SkyCoord


def identify_fits_with_sep(image_path, catalog, selected_star_id):
    with fits.open(image_path, memmap=False) as hdul:
        hdu = next((item for item in hdul if item.data is not None and item.data.ndim == 2), None)
        if hdu is None:
            return {"solved": False, "reason": "No two-dimensional FITS image was found.", "detections": 0}
        pixels = np.asarray(hdu.data, dtype=np.float32)
        header = hdu.header.copy()

    finite = np.isfinite(pixels)
    if not finite.any():
        return {"solved": False, "reason": "FITS image contains no valid pixel data.", "detections": 0}
    if not finite.all():
        pixels = pixels.copy()
        pixels[~finite] = float(np.median(pixels[finite]))

    try:
        wcs = WCS(header).celestial
        if not wcs.has_celestial or wcs.pixel_n_dim != 2:
            raise ValueError("No two-dimensional celestial WCS.")
        sep_pixels = np.ascontiguousarray(pixels, dtype=np.float32)
        background = sep.Background(sep_pixels)
        objects = sep.extract(sep_pixels - background.back(), 2.0, err=background.globalrms)
    except Exception as error:
        return {"solved": False, "reason": f"SEP FITS detection failed: {error}", "detections": 0}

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
    nearest, separations, _ = detected_sky.match_to_catalog_sky(catalog_positions)

    matches = []
    used = set()
    for detection_index in np.argsort(separations.arcsec):
        catalog_index = int(nearest[detection_index])
        separation = float(separations[detection_index].arcsec)
        if separation > 10.0 or catalog_index in used:
            continue
        used.add(catalog_index)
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

    height, width = pixels.shape
    center = wcs.pixel_to_world((width - 1) / 2, (height - 1) / 2)
    from astropy.wcs.utils import proj_plane_pixel_scales
    scales = np.asarray(proj_plane_pixel_scales(wcs), dtype=float)
    matrix = wcs.pixel_scale_matrix
    return {
        "solved": True,
        "detections": len(objects),
        "matches": matches,
        "solution": {
            "center_ra": float(center.ra.deg),
            "center_dec": float(center.dec.deg),
            "fov_deg": float(scales[0] * width),
            "fov_y_deg": float(scales[1] * height),
            "rotation_deg": float(np.degrees(np.arctan2(matrix[1, 0], matrix[0, 0]))),
        },
        "stats": {
            "image_confidence": float(np.mean([m["confidence"] for m in matches])),
            "rms_px": 0.0,
        },
    }
