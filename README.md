# Astronomy Database — Streamlit

This is a Streamlit recreation of the astronomy portion of `narfy4/Website`.
It connects directly to the existing PostgreSQL `astronomy_db` database through
Psycopg2. It does not create, migrate, or delete database tables.

## Features

- Dashboard with live counts for all 14 astronomy tables.
- Browse, search, sort, and paginate database records.
- iM: NurD toggle to expose every field in the selected table.
- Open record details and navigate through outgoing and incoming foreign-key relationships.
- Star details with physical properties, celestial coordinates, catalog designations,
  planets, and associated image gallery.
- Image detail pages with previews and saved identification results.
- Upload PNG, JPG, JPEG, GIF, WEBP, and FITS images (10 MB maximum).
- FITS WCS extraction, SEP source detection, HYG catalog matching, and result storage.
- Astrometry.net plate-solving for raster images, followed by the same identification pipeline.

Streamlit uses a different rendering and interaction model from Flask, so exact
pixel-for-pixel reproduction of the original site is not possible with native
Streamlit widgets. The original CSS assets are reused where possible.

## Setup (Windows PowerShell)

1. Keep the project's `datasets` directory inside this project folder. It should
   contain `datasets/star_images/` and `datasets/uploaded_star_images/`.
2. Create and activate a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. Install dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```

4. Copy `.env.example` to `.env` and enter your PostgreSQL password.
   For JPG/PNG/GIF/WEBP plate-solving, also enter your Astrometry.net API key
   as `ASTROMETRY_API_KEY`. FITS files with valid celestial WCS do not need
   the Astrometry.net key.
5. Run the application:

   ```powershell
   python -m streamlit run project.py
   ```

## Database

Defaults to localhost:5432, database `astronomy_db`, user `postgres`.
Override these values in `.env`. Database writes are limited to new image
metadata and image-identification results; the application does not alter the
database schema or existing catalog records.

## Image identification

- FITS: reads celestial WCS from the FITS header, detects sources with SEP,
  converts detections to sky coordinates, and matches them against catalog stars
  within 10 arcseconds.
- Raster: submits the image privately to Astrometry.net, downloads the solved
  FITS image, and runs the same source-detection and matching process.
- Matches are stored in the existing `identificationresult` table using
  `model_version_id=1`. The displayed confidence score is a positional heuristic
  (`1 - separation / 10 arcseconds`), not a calibrated probability.

The original Flask project is not modified by this package.
