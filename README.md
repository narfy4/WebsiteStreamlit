# Astronomy Database — Streamlit

This is a self-contained Streamlit version of the astronomy portion of `narfy4/Website`.
It runs a project-local PostgreSQL 18 container restored from the bundled database
backup. It does not connect to or modify the developer's separate local database.

## Preserved astronomy backend

The original astronomy backend is retained alongside the Streamlit adapter:

- `astronomy/astrometry.py`: original Astrometry.net API authentication,
  upload, plate-solving, calibration, and solved-FITS download workflow.
- `astronomy/legacy_star_identification.py`: the separate legacy SEP pipeline,
  including FITS source extraction, catalog matching, optional result persistence,
  and Astrometry.net plate-solving for raster images.
- `scripts/populate_astronomy.py`: original dry-run/apply database metadata
  population utility for constellations, spectral classes, catalogs, and NASA
  planet records. It is not run automatically.
- `astronomy/identification.py`: Streamlit/PostgreSQL adapter for the active
  Flask upload route. It uses the original FITS detector first and the legacy
  SEP detector only as a fallback when the original detector finds no sources.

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

## Assignment query interactions

The **Database Queries** navigation page provides ten separate user-triggered
PostgreSQL interactions. Every interaction executes a query containing a SQL
`JOIN`, `LEFT JOIN`, or `GROUP BY`:

1. Stars by constellation — joins `star` and `constellation`, with an optional
   constellation filter.
2. Stars in star systems — joins `starsystem` and `star`, with an optional
   star-system filter.
3. Planets and host stars — joins `planet` and `star`, with an optional
   host-star filter.
4. Observations, telescopes, and observatories — joins all three tables, with
   an optional observatory filter.
5. Catalog coverage — left-joins `catalog` and `starcatalog`, then groups
   results to count entries and distinct stars per catalog.
6. Stars by spectral class — left-joins `spectralclass` and `star`, then
   groups stars by classification.
7. Most observed stars — joins `observationstar` and `star`, then groups and
   ranks stars by observation count.
8. Telescope activity — joins `telescope` and `observatory`, left-joins
   `observation`, and groups by telescope.
9. Planets by star system — left-joins `starsystem`, `star`, and `planet`,
   then groups planet and host-star counts by system.
10. Stars by catalog — joins `catalog`, `starcatalog`, and `star`, with an
    optional catalog filter.

Query results are displayed in selectable tables. Highlighted record names
navigate to the corresponding database detail page. These queries are
read-only and do not modify database records.

Each interaction includes a user-selectable filter where applicable and displays
the returned records in a results table. These are read-only queries; they do
not modify the database.

## User accounts

The Streamlit frontend includes account registration, sign-in, and sign-out
using the existing PostgreSQL `"Users"` table from the Flask application.
New passwords are hashed with bcrypt, which is compatible with the original
Flask-Bcrypt password hashes. Existing usernames, email addresses, and
password hashes are reused; registration does not recreate or reset accounts.
Browsing the astronomy database remains public, while uploading images requires
a signed-in account, matching the original Flask upload-route access rule.
Signed-in users can sign out from the Login page. No user-table schema changes
or migrations are performed.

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

## Included image assets

All 102 reference FITS/PNG image files from the original Flask repository are
already included under `datasets/star_images/`. The two original tracked
Sirius upload fixtures are also retained. New user uploads are stored under
`datasets/uploaded_star_images/` and remain local/ignored by Git unless
intentionally added. Existing database image records resolve by their original
relative `file_path` values when the corresponding local files are present.

## One-command setup and launch

This repository includes the Streamlit application, its astronomy algorithms,
the tracked reference FITS/PNG datasets, and a Docker-based PostgreSQL runtime.
A separate PostgreSQL installation and a manually configured database are not
required. **Docker Desktop** and Python 3.10+ must be installed.

The repository must include the complete database backup at
`database/astronomy_db.dump`. This is the original PostgreSQL custom-format
backup produced by `py project.py export`; it contains the schema and records.
The backup is generated from the original database, not recreated from sample data.
The current repository setup is ready to restore it, but the binary backup still
has to be copied into that path and committed.

Once that backup has been added to the repository, a classmate can run:

```powershell
py project.py run
```

The command prepares the Python virtual environment and dependencies if needed,
starts PostgreSQL 18 in Docker, restores the included backup on the first run,
and launches Streamlit. Docker stores the database in a named volume so later
runs do not restore over changes made during use. The app connects to the local
container on port 55432; it does not connect to or modify an existing local
PostgreSQL instance on port 5432.

To stop the app, press `Ctrl+C`. The database container remains available for
the next run. To stop the container without deleting its data:

```powershell
docker compose stop
```

To completely reset the bundled project database and restore the repository
backup from scratch (this deletes changes made inside the project container):

```powershell
docker compose down -v
py project.py run
```

The original local `astronomy_db` database is never used or modified by this
Docker workflow. The container uses fixed, local-only school-project
credentials; the database port is bound to localhost.

### Creating or updating the bundled backup

On the computer that has the original PostgreSQL database:

```powershell
py project.py export
Copy-Item .\\exports\\astronomy_db_YYYYMMDD_HHMMSS.dump .\\database\\astronomy_db.dump
git add database/astronomy_db.dump
git commit -m "Include complete astronomy database backup"
git push
```

Replace the timestamped filename with the actual backup filename. The dump
contains the existing account table and password hashes, so include it only
when the course repository is intended for the class and its access is
appropriate. The tracked reference images are already included. User-uploaded
images are files outside PostgreSQL and must be copied into their matching
repository paths if those image records need to display.

The separate `exports/schema.sql` and `exports/insertion.sql` are useful
submission artifacts, but the one-command runtime restores the custom-format
`.dump` file because it preserves PostgreSQL data types, constraints, indexes,
sequences, and records together.

## Synthetic database population

The script `scripts/populate_synthetic.py` tops up the 14 astronomy tables
to at least 100 rows each. It inserts only missing rows, preserves all existing
records, and creates related foreign-key records in dependency order. Synthetic
records are clearly labeled where the schema supports labels. It does not add
fake accounts to the separate `"Users"` authentication table.

Run a dry run first:

```powershell
python scripts/populate_synthetic.py
```

If the proposed counts look correct, commit the inserts:

```powershell
python scripts/populate_synthetic.py --apply
```

The script uses the PostgreSQL settings in `.env`. It does not drop tables,
truncate records, or change the schema.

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

The optional Astrometry.net workflow requires `ASTROMETRY_API_KEY` in
`.env`. It is separate from the active geometric raster upload workflow.
The database population utility is dry-run by default; pass `--apply` only
when you explicitly intend to write its metadata updates.

The original Flask project is not modified by this package.
