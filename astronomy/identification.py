"""Astronomical image identification for the Streamlit application.

FITS images use their embedded celestial WCS. Raster images are plate-solved
through Astrometry.net before source detection and catalog matching.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import numpy as np
import requests
import sep
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.wcs import WCS
from astropy.wcs.utils import proj_plane_pixel_scales
import astropy.units as u


ASTROMETRY_API = "https://nova.astrometry.net/api"
ASTROMETRY_BASE = "https://nova.astrometry.net"
MATCH_RADIUS_ARCSEC = 10.0


def _load_fits(path: Path):
    with fits.open(path, memmap=False) as hdul:
        hdu = next(
            (item for item in hdul
             if item.data is not None and getattr(item.data, "ndim", 0) == 2),
            None,
        )
        if hdu is None:
            raise ValueError("The FITS file does not contain a two-dimensional image.")
        data = np.asarray(hdu.data, dtype=np.float32)
        wcs = WCS(hdu.header).celestial
    if not wcs.has_celestial:
        raise ValueError("The FITS image does not contain celestial WCS coordinates.")
    if not np.isfinite(data).any():
        raise ValueError("The FITS image contains no finite pixel values.")
    data = np.ascontiguousarray(np.nan_to_num(data, copy=True), dtype=np.float32)
    return data, wcs


def _detect_sources(data, threshold=2.0):
    data = np.ascontiguousarray(data, dtype=np.float32)
    background = sep.Background(data)
    cleaned = np.ascontiguousarray(data - background.back(), dtype=np.float32)
    objects = sep.extract(cleaned, threshold, err=background.globalrms)
    return objects


def _match_catalog(conn, objects, wcs, max_separation=MATCH_RADIUS_ARCSEC):
    if len(objects) == 0:
        return []
    detected = SkyCoord.from_pixel(objects["x"], objects["y"], wcs, origin=0)
    with conn.cursor() as cur:
        cur.execute("""
            SELECT star_id, name, right_ascension, declination
            FROM star
            WHERE right_ascension IS NOT NULL AND declination IS NOT NULL
        """)
        rows = cur.fetchall()
    if not rows:
        return []
    catalog = SkyCoord(
        [row[2] for row in rows] * u.deg,
        [row[3] for row in rows] * u.deg,
    )
    indices, separations, _ = detected.match_to_catalog_sky(catalog)
    candidates = []
    for i, catalog_index in enumerate(indices):
        separation = float(separations[i].arcsec)
        if separation <= max_separation:
            candidates.append((separation, i, catalog_index))
    # Prefer the closest detection when multiple detections map to one catalog star.
    candidates.sort(key=lambda item: item[0])
    used_stars = set()
    matches = []
    for separation, detection_index, catalog_index in candidates:
        star_id, name, _, _ = rows[catalog_index]
        if star_id in used_stars:
            continue
        used_stars.add(star_id)
        sky = detected[detection_index]
        matches.append({
            "star_id": star_id,
            "name": name,
            "x_position": float(objects["x"][detection_index]),
            "y_position": float(objects["y"][detection_index]),
            "flux": float(objects["flux"][detection_index]),
            "separation": separation,
            "detected_ra": float(sky.ra.deg),
            "detected_dec": float(sky.dec.deg),
        })
    return matches


def _save_matches(conn, image_id, matches, model_version_id=1):
    if not matches:
        return 0
    with conn.cursor() as cur:
        for match in matches:
            confidence = max(0.0, 1.0 - match["separation"] / MATCH_RADIUS_ARCSEC)
            cur.execute("""
                INSERT INTO identificationresult
                    (image_id, model_version_id, star_id, x_position, y_position,
                     confidence_score, detected_right_ascension, detected_declination)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                image_id, model_version_id, match["star_id"],
                match["x_position"], match["y_position"], confidence,
                match["detected_ra"], match["detected_dec"],
            ))
    conn.commit()
    return len(matches)


def identify_fits_image(conn, file_path, image_id=None, model_version_id=1):
    data, wcs = _load_fits(Path(file_path))
    objects = _detect_sources(data)
    matches = _match_catalog(conn, objects, wcs)
    saved = _save_matches(conn, image_id, matches, model_version_id) if image_id is not None else 0
    return {
        "detected_sources": int(len(objects)),
        "matched_stars": len(matches),
        "saved_results": saved,
        "matches": matches,
    }


def _astrometry_solve(image_path, output_path, center_ra=None, center_dec=None,
                      field_of_view=None, timeout=300, poll_interval=5):
    api_key = os.getenv("ASTROMETRY_API_KEY")
    if not api_key:
        raise RuntimeError(
            "Raster-image identification requires ASTROMETRY_API_KEY in your .env file. "
            "FITS images with WCS do not require this key."
        )
    client = requests.Session()
    deadline = time.monotonic() + timeout
    try:
        response = client.post(
            f"{ASTROMETRY_API}/login",
            data={"request-json": json.dumps({"apikey": api_key})},
            timeout=30,
        )
        response.raise_for_status()
        login = response.json()
        if login.get("status") != "success":
            raise RuntimeError("Astrometry.net authentication failed.")

        options = {
            "session": login["session"],
            "publicly_visible": "n",
            "allow_commercial_use": "d",
            "allow_modifications": "d",
        }
        if center_ra is not None or center_dec is not None:
            if center_ra is None or center_dec is None:
                raise ValueError("Provide both center RA and center Dec, or neither.")
            options.update({
                "center_ra": float(center_ra),
                "center_dec": float(center_dec),
                "radius": 5.0,
            })
        if field_of_view is not None:
            fov = float(field_of_view)
            if fov <= 0:
                raise ValueError("Field of view must be greater than zero.")
            options.update({
                "scale_units": "degwidth",
                "scale_type": "ul",
                "scale_lower": fov * 0.8,
                "scale_upper": fov * 1.2,
            })

        with Path(image_path).open("rb") as image_file:
            response = client.post(
                f"{ASTROMETRY_API}/upload",
                data={"request-json": json.dumps(options)},
                files={"file": (Path(image_path).name, image_file, "application/octet-stream")},
                timeout=120,
            )
        response.raise_for_status()
        upload = response.json()
        if upload.get("status") != "success":
            raise RuntimeError("Astrometry.net rejected the image.")
        submission_id = upload["subid"]

        job_id = None
        while time.monotonic() < deadline:
            response = client.get(f"{ASTROMETRY_API}/submissions/{submission_id}", timeout=30)
            response.raise_for_status()
            submission = response.json()
            jobs = submission.get("jobs") or []
            if jobs:
                job_id = jobs[0]
                break
            if submission.get("processing_finished") not in (None, "", "None", "null"):
                raise RuntimeError("Astrometry.net finished without producing a plate-solving job.")
            time.sleep(poll_interval)
        if job_id is None:
            raise TimeoutError("Timed out waiting for Astrometry.net to create a job.")

        while time.monotonic() < deadline:
            response = client.get(f"{ASTROMETRY_API}/jobs/{job_id}", timeout=30)
            response.raise_for_status()
            status = response.json().get("status")
            if status == "success":
                break
            if status == "failure":
                raise RuntimeError("Astrometry.net could not solve this image.")
            time.sleep(poll_interval)
        else:
            raise TimeoutError("Timed out waiting for Astrometry.net to solve the image.")

        response = client.get(f"{ASTROMETRY_BASE}/new_fits_file/{job_id}", timeout=120)
        response.raise_for_status()
        if not response.content:
            raise RuntimeError("Astrometry.net returned an empty FITS file.")
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(response.content)
        return {"submission_id": submission_id, "job_id": job_id, "solved_fits_path": str(output_path)}
    finally:
        client.close()


def identify_image(conn, file_path, image_id=None, center_ra=None, center_dec=None,
                   field_of_view=None, model_version_id=1, timeout=300):
    path = Path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"Image file not found: {path}")
    if path.suffix.lower() in {".fits", ".fit", ".fts"}:
        return identify_fits_image(conn, path, image_id, model_version_id)

    solved_path = path.with_name(f"{path.stem}_solved.fits")
    plate = _astrometry_solve(
        path, solved_path, center_ra, center_dec, field_of_view, timeout=timeout
    )
    result = identify_fits_image(conn, solved_path, image_id, model_version_id)
    result["plate_solution"] = plate
    return result


def fits_center_and_fov(file_path):
    """Return (RA degrees, Dec degrees, approximate width degrees) from FITS WCS."""
    data, wcs = _load_fits(Path(file_path))
    height, width = data.shape
    center = wcs.pixel_to_world((width - 1) / 2, (height - 1) / 2)
    scales = np.asarray(proj_plane_pixel_scales(wcs)) * np.array([width, height])
    return float(center.ra.deg), float(center.dec.deg), float(np.max(scales))
