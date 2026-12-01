# Astronomy Database — Streamlit

This is a Streamlit frontend for the astronomy portion of `narfy4/Website`.
It uses the existing PostgreSQL `astronomy_db` database through Psycopg2.
It does not create, migrate, or delete database tables.

## Preserved astronomy backend

The original `ml/` package is copied byte-for-byte from the Flask repository:

- `ml/detect_stars.py`: original background estimation, Gaussian matched-filter,
  local-peak detection, hot-pixel rejection, centroiding, and flux measurement.
- `ml/match_stars.py`: original geometric pair-matching plate solver, iterative
  refinement, selected-star anchor constraint, and confidence calculations.
- `ml/fits_identification.py`: original FITS/WCS identification implementation.
- `ml/render_sky.py`: synthetic sky-image and ground-truth generator.
- `ml/evaluate_detector.py` and `ml/evaluate_matcher.py`: original evaluation tools.

`astronomy/identification.py` is the Streamlit/PostgreSQL adapter for the original
Flask `app/identification.py` workflow. It retains the original image-size limit,
magnitude-limited catalog, raster detector and pair matcher, FITS WCS matching,
selected-star verification, model-version records, per-star confidence values,
image solution metadata, and prior-upload radial-profile comparisons. Only the
database access and UI integration have been adapted to Psycopg2 and Streamlit.

## Features

- Browse all 14 astronomy tables with search, sort, pagination, and the iM: NurD
  all-fields toggle.
- Record details with outgoing and incoming foreign-key navigation.
- Star details with physical properties, coordinates, catalog designations,
  planets, and associated image gallery.
- Image detail pages with previews and saved identification results.
- Upload PNG, JPG, JPEG, GIF, WEBP, and FITS images (10 MB maximum).
- FITS files are identified from their embedded celestial WCS.
- Raster images use the original geometric matcher and require approximate
  center RA, center Dec, and horizontal field of view.
- The selected catalog star is used as an anchor. As in the original Flask
  workflow, an upload is retained only if identification succeeds and the
  selected star is found.
- Successful results are stored in the existing `image`,
  `identificationresult`, and `mlmodelversion` tables.

Streamlit has a different rendering and interaction model from Flask, so exact
pixel-for-pixel reproduction is not possible with native Streamlit widgets.
Original CSS assets are reused where possible.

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

4. Copy `.env.example` to `.env` and enter your PostgreSQL connection values.
5. Run the application:

   ```powershell
   python -m streamlit run project.py
   ```

## Database

Defaults to localhost:5432, database `astronomy_db`, user `postgres`.
Override these values in `.env`. The application does not alter the database
schema or existing catalog records.

## ML development tools

The original detector and matcher evaluation scripts are retained in `ml/`.
They were originally written to use the project's SQLite demo catalog
(`demo_data/astronomy_hyg.db`). The web application's identification adapter
instead loads the magnitude-limited catalog from the existing PostgreSQL
database. The synthetic generator and evaluation scripts are preserved as
original source; their command-line catalog setup still needs a PostgreSQL
adapter before they can be run directly from this Streamlit repository.

The original Flask project is not modified by this package.
