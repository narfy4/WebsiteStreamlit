# Astronomy Database — Streamlit

This is a Streamlit frontend for the astronomy portion of `narfy4/Website`.
It uses the existing PostgreSQL `astronomy_db` database through Psycopg2.
It does not create, migrate, or delete database tables.

## Preserved astronomy backend

The original `ml/` algorithms and development tools are preserved:

- `ml/detect_stars.py`: original background estimation, Gaussian matched-filter,
  local-peak detection, hot-pixel rejection, centroiding, and flux measurement.
- `ml/match_stars.py`: original geometric pair-matching plate solver, iterative
  refinement, selected-star anchor constraint, and confidence calculations.
  Only a PostgreSQL catalog-loading option was added; the matching algorithm
  itself is unchanged.
- `ml/fits_identification.py`: original FITS/WCS identification implementation.
- `ml/render_sky.py`: original synthetic sky-image and ground-truth generator,
  with an added PostgreSQL catalog-loading option.
- `ml/evaluate_detector.py` and `ml/evaluate_matcher.py`: original evaluation
  tools; the matcher evaluator also accepts the PostgreSQL catalog option.
- `ml/postgres_catalog.py`: database adapter for the original development tools.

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

1. Copy the reference and prior-upload image files from your original local Flask
   project so existing image records continue to resolve. From the
   `WebsiteStreamlit` folder in PowerShell:

   ```powershell
   Copy-Item ..\Website\datasets\star_images .\datasets\star_images -Recurse -Force
   New-Item -ItemType Directory -Force .\datasets\uploaded_star_images | Out-Null
   Copy-Item ..\Website\datasets\uploaded_star_images\* .\datasets\uploaded_star_images\ -Force
   ```

   Uploaded files remain local and are ignored by Git; do not commit private
   user uploads. The reference `star_images` directory can be committed if you
   want those assets included in the Streamlit repository.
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
The original SQLite catalog option remains available. A PostgreSQL catalog
adapter was also added for this repository, so the synthetic generator,
matcher CLI, and matcher evaluation can use the same existing database by
passing `--postgres`. For example:

```powershell
python ml/render_sky.py --count 20 --postgres
python ml/evaluate_detector.py datasets/synthetic
python ml/evaluate_matcher.py datasets/synthetic --postgres
python ml/match_stars.py path\to\image.jpg --center 83.8 -5.4 --fov 30 --postgres
```

The `--postgres` option reads the same connection variables from `.env` as
the Streamlit app. The detector evaluation operates on the generated synthetic
images and does not need a database connection.

The original Flask project is not modified by this package.
