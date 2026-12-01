"""Legacy SEP/Astrometry.net identification workflow from the Flask project.

This is deliberately kept separate from the primary upload pipeline in
astronomy.identification. It preserves the original standalone workflow:
SEP source extraction, WCS catalog matching, optional result persistence,
and Astrometry.net plate-solving for raster images.
"""
from pathlib import Path

import numpy as np
import sep
import astropy.units as u
from astropy.io import fits
from astropy.wcs import WCS
from astropy.coordinates import SkyCoord

from astronomy.astrometry import solve_image


def load_fits_image(file_path):
    """Load the primary FITS image plane and its celestial WCS."""
    with fits.open(file_path, memmap=False) as hdul:
        image_data = hdul[0].data
        if image_data is None:
            raise ValueError("The FITS file does not contain image data.")
        image_data = np.asarray(image_data, dtype=np.float32)
        wcs = WCS(hdul[0].header)

    if image_data.ndim != 2:
        raise ValueError("The FITS image must contain a two-dimensional image.")
    if not wcs.has_celestial:
        raise ValueError("The FITS image does not contain celestial WCS coordinates.")
    if not np.isfinite(image_data).all():
        raise ValueError("The FITS image contains invalid pixel values.")
    return image_data, wcs


def detect_stars(image_data, threshold=2.0):
    """Detect candidate sources using SEP background estimation."""
    background = sep.Background(image_data)
    cleaned_image = image_data - background.back()
    objects = sep.extract(cleaned_image, threshold, err=background.globalrms)
    return objects, background


def convert_to_sky_coordinates(objects, wcs):
    """Convert detected pixel positions into celestial coordinates."""
    if len(objects) == 0:
        return SkyCoord([], [], unit="deg")
    return SkyCoord.from_pixel(objects["x"], objects["y"], wcs, origin=0)


def match_stars_to_catalog(conn, objects, coordinates, max_separation=10):
    """Match SEP detections to the PostgreSQL star catalog."""
    with conn.cursor() as cur:
        cur.execute("""
            SELECT star_id,name,right_ascension,declination
            FROM star
            WHERE right_ascension IS NOT NULL
              AND declination IS NOT NULL
        """)
        catalog_stars = cur.fetchall()

    if not catalog_stars or len(coordinates) == 0:
        return []

    catalog_coordinates = SkyCoord(
        ra=np.asarray([row[2] for row in catalog_stars], dtype=float) * u.deg,
        dec=np.asarray([row[3] for row in catalog_stars], dtype=float) * u.deg,
        frame="icrs",
    )
    nearest_indices, separations, _ = coordinates.match_to_catalog_sky(catalog_coordinates)

    matches = []
    matched_star_ids = set()
    for index, catalog_index in enumerate(nearest_indices):
        star_id, name, _, _ = catalog_stars[int(catalog_index)]
        separation = float(separations[index].arcsec)
        if separation > max_separation or star_id in matched_star_ids:
            continue
        matched_star_ids.add(star_id)
        matches.append({
            "star_id": star_id,
            "name": name,
            "x_position": float(objects["x"][index]),
            "y_position": float(objects["y"][index]),
            "flux": float(objects["flux"][index]),
            "separation": separation,
            "detected_ra": float(coordinates[index].ra.deg),
            "detected_dec": float(coordinates[index].dec.deg),
        })
    return matches


def save_identification_results(conn, image_id, matches, model_version_id=1):
    """Persist legacy SEP matches using the existing database schema."""
    rows = [
        (
            image_id,
            model_version_id,
            match["star_id"],
            match["x_position"],
            match["y_position"],
            max(0.0, 1.0 - match["separation"] / 10.0),
            match["detected_ra"],
            match["detected_dec"],
        )
        for match in matches
    ]
    if rows:
        with conn.cursor() as cur:
            cur.executemany("""
                INSERT INTO identificationresult
                    (image_id,model_version_id,star_id,x_position,y_position,
                     confidence_score,detected_right_ascension,detected_declination)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            """, rows)
    return len(rows)


def identify_fits_image(conn, file_path, image_id=None, model_version_id=1):
    """Run SEP detection and catalog matching on a WCS FITS image."""
    image_data, wcs = load_fits_image(file_path)
    objects, background = detect_stars(image_data)
    coordinates = convert_to_sky_coordinates(objects, wcs)
    matches = match_stars_to_catalog(conn, objects, coordinates)

    saved_results = 0
    if image_id is not None:
        saved_results = save_identification_results(
            conn, image_id, matches, model_version_id
        )
    return {
        "detected_sources": len(objects),
        "matched_stars": len(matches),
        "saved_results": saved_results,
        "matches": matches,
    }


def identify_raster_image(conn, file_path, solved_fits_path, image_id=None,
                           center_ra=None, center_dec=None, field_of_view=None,
                           model_version_id=1, timeout=300):
    """Plate-solve a raster image with Astrometry.net, then run SEP matching."""
    plate_solution = solve_image(
        image_path=file_path,
        output_fits_path=solved_fits_path,
        center_ra=center_ra,
        center_dec=center_dec,
        field_of_view=field_of_view,
        timeout=timeout,
    )
    identification = identify_fits_image(
        conn, plate_solution["solved_fits_path"], image_id, model_version_id
    )
    identification["plate_solution"] = {
        "submission_id": plate_solution["submission_id"],
        "job_id": plate_solution["job_id"],
        "calibration": plate_solution["calibration"],
        "solved_fits_path": plate_solution["solved_fits_path"],
    }
    return identification


def identify_image(conn, file_path, image_id=None, solved_fits_path=None,
                   center_ra=None, center_dec=None, field_of_view=None,
                   model_version_id=1, timeout=300):
    """Dispatch FITS directly or raster through Astrometry.net then FITS."""
    file_path = Path(file_path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Image file not found: {file_path}")
    if file_path.suffix.lower() in {".fits", ".fit", ".fts"}:
        return identify_fits_image(conn, file_path, image_id, model_version_id)
    if solved_fits_path is None:
        raise ValueError("A destination path for the solved FITS image is required.")
    return identify_raster_image(
        conn, file_path, solved_fits_path, image_id,
        center_ra, center_dec, field_of_view, model_version_id, timeout,
    )
