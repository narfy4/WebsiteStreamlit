
import os
import json
import time
from pathlib import Path

import requests


ASTROMETRY_API_URL = "https://nova.astrometry.net/api"
ASTROMETRY_BASE_URL = "https://nova.astrometry.net"


def authenticate(client):
    """
    Authenticate with Astrometry.net.

    Returns:
        Session token for subsequent API requests.
    """

    api_key = os.getenv("ASTROMETRY_API_KEY")

    if not api_key:
        raise ValueError(
            "ASTROMETRY_API_KEY environment variable is not set."
        )

    response = client.post(
        f"{ASTROMETRY_API_URL}/login",
        data={
            "request-json": json.dumps({
                "apikey": api_key
            })
        },
        timeout=30
    )

    response.raise_for_status()

    result = response.json()

    if result.get("status") != "success":
        raise RuntimeError("Astrometry.net authentication failed.")

    return result["session"]


def upload_image(
    client,
    session_key,
    image_path,
    center_ra=None,
    center_dec=None,
    radius=5.0,
    field_of_view=None
):
    """
    Upload an image to Astrometry.net for plate-solving.

    Optional center coordinates and field of view help
    Astrometry.net narrow its search.

    Returns:
        Submission ID.
    """

    image_path = Path(image_path)

    if not image_path.is_file():
        raise FileNotFoundError(
            f"Image file not found: {image_path}"
        )

    request_options = {
        "session": session_key,
        "publicly_visible": "n",
        "allow_commercial_use": "d",
        "allow_modifications": "d"
    }

    # Include approximate sky coordinates when available.
    if center_ra is not None or center_dec is not None:

        if center_ra is None or center_dec is None:
            raise ValueError(
                "Both center RA and center Dec must be provided."
            )

        request_options.update({
            "center_ra": float(center_ra),
            "center_dec": float(center_dec),
            "radius": float(radius)
        })

    # Include an approximate image width when available.
    if field_of_view is not None:

        field_of_view = float(field_of_view)

        if field_of_view <= 0:
            raise ValueError("Field of view must be positive.")

        request_options.update({
            "scale_units": "degwidth",
            "scale_type": "ul",
            "scale_lower": field_of_view * 0.8,
            "scale_upper": field_of_view * 1.2
        })

    with image_path.open("rb") as image_file:

        response = client.post(
            f"{ASTROMETRY_API_URL}/upload",
            data={
                "request-json": json.dumps(request_options)
            },
            files={
                "file": (
                    image_path.name,
                    image_file,
                    "application/octet-stream"
                )
            },
            timeout=120
        )

    response.raise_for_status()

    result = response.json()

    if result.get("status") != "success":
        raise RuntimeError(
            "Astrometry.net rejected the image submission."
        )

    return result["subid"]


def get_submission(client, submission_id):
    """
    Retrieve the status of an image submission.
    """

    response = client.get(
        f"{ASTROMETRY_API_URL}/submissions/{submission_id}",
        timeout=30
    )

    response.raise_for_status()

    return response.json()


def get_job_status(client, job_id):
    """
    Retrieve the status of a plate-solving job.
    """

    response = client.get(
        f"{ASTROMETRY_API_URL}/jobs/{job_id}",
        timeout=30
    )

    response.raise_for_status()

    return response.json()

def wait_for_job(
    client,
    submission_id,
    timeout=300,
    poll_interval=5
):
    """
    Wait for Astrometry.net to create and complete a job.

    Returns:
        Job ID when plate-solving succeeds.
    """

    deadline = time.monotonic() + timeout
    job_id = None
    last_submission = None

    # Wait for the submission to produce a job.
    while time.monotonic() < deadline:

        submission = get_submission(
            client,
            submission_id
        )

        last_submission = submission
        jobs = submission.get("jobs") or []

        if jobs:
            job_id = jobs[0]
            break

        processing_finished = submission.get("processing_finished")

        if processing_finished not in (None, '', 'None', 'null'):
            raise RuntimeError(
                "Astrometry.net finished processing without creating "
                f"a job. Submission details: "
                f"jobs={submission.get('jobs')}, "
                f"images={submission.get('images')}, "
                f"user_images={submission.get('user_images')}, "
                f"processing_finished={submission.get('processing_finished')}"
            )

        time.sleep(poll_interval)

    if job_id is None:
        raise TimeoutError(
            "Timed out waiting for Astrometry.net to create a job."
        )

    # Wait for the plate-solving job to finish.
    while time.monotonic() < deadline:

        result = get_job_status(client, job_id)
        status = result.get("status")

        if status == "success":
            return job_id

        if status == "failure":
            raise RuntimeError(
                "Astrometry.net could not solve this image."
            )

        time.sleep(poll_interval)

    raise TimeoutError(
        "Timed out waiting for Astrometry.net to solve the image."
    )

def get_calibration(client, job_id):
    """
    Retrieve the solved image's celestial calibration.

    Returns:
        Dictionary containing RA, Dec, pixel scale,
        orientation, and parity.
    """

    response = client.get(
        f"{ASTROMETRY_API_URL}/jobs/{job_id}/calibration/",
        timeout=30
    )

    response.raise_for_status()

    return response.json()


def download_solved_fits(client, job_id, output_path):
    """
    Download the plate-solved FITS image.

    The downloaded FITS file contains the WCS information
    needed by the star identification pipeline.

    Returns:
        Path to the downloaded FITS file.
    """

    output_path = Path(output_path)

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    response = client.get(
        f"{ASTROMETRY_BASE_URL}/new_fits_file/{job_id}",
        timeout=120
    )

    response.raise_for_status()

    if not response.content:
        raise RuntimeError(
            "Astrometry.net returned an empty FITS file."
        )

    with output_path.open("wb") as output_file:
        output_file.write(response.content)

    return output_path


def solve_image(
    image_path,
    output_fits_path,
    center_ra=None,
    center_dec=None,
    radius=5.0,
    field_of_view=None,
    timeout=300,
    poll_interval=5
):
    """
    Complete Astrometry.net plate-solving workflow.

    1. Authenticate.
    2. Upload the image.
    3. Wait for a job.
    4. Wait for successful plate-solving.
    5. Retrieve calibration information.
    6. Download the solved FITS image.

    Returns:
        Dictionary containing submission ID, job ID,
        calibration information, and solved FITS path.
    """

    client = requests.Session()

    try:

        # Authenticate with the API.
        session_key = authenticate(client)

        # Submit the image.
        submission_id = upload_image(
            client,
            session_key,
            image_path,
            center_ra=center_ra,
            center_dec=center_dec,
            radius=radius,
            field_of_view=field_of_view
        )

        print(f"Astrometry submission ID: {submission_id}")
        print(f"Initial submission response: {get_submission(client, submission_id)}")

        # Wait for the plate-solving job to finish.
        job_id = wait_for_job(
            client,
            submission_id,
            timeout=timeout,
            poll_interval=poll_interval
        )

        # Retrieve the resulting celestial coordinates.
        calibration = get_calibration(
            client,
            job_id
        )

        # Download the FITS file containing the WCS.
        solved_path = download_solved_fits(
            client,
            job_id,
            output_fits_path
        )

        return {
            "submission_id": submission_id,
            "job_id": job_id,
            "calibration": calibration,
            "solved_fits_path": str(solved_path)
        }

    finally:
        client.close()
