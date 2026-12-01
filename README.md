# Astronomy Database

A Streamlit application for exploring astronomical data, browsing relational database records, and identifying stars in uploaded astronomical images. The application uses PostgreSQL for data storage and supports user accounts, database queries, and image identification.

## Features

- Browse astronomy database tables with search, sorting, and pagination.
- View detailed records and navigate between related records through foreign keys.
- Explore stars, constellations, star systems, planets, catalogs, telescopes, and observatories.
- View astronomical images and saved image-identification results.
- Register an account, sign in, and sign out.
- Upload PNG, JPG, JPEG, GIF, WEBP, and FITS images (maximum 10 MB).
- Identify stars in FITS images using embedded celestial coordinates (WCS).
- Identify stars in raster images using image coordinates, approximate center right ascension and declination, and horizontal field of view.
- Save successful image-identification results to PostgreSQL.
- Run ten interactive database queries using joins and grouping.

## Technology

- Python
- Streamlit
- PostgreSQL
- Psycopg2
- Pandas
- Astropy
- SEP
- NumPy
- SciPy
- Astrometry.net integration (optional)

## Requirements

For the automated setup process:

- Windows 10 or Windows 11
- Python 3.10 or newer
- Windows Package Manager (`winget`)
- Internet access during initial setup

The setup script installs the Python dependencies and a separate native PostgreSQL 18 Windows service for this application. It creates a dedicated database and restores the database backup included in this repository. It does not use Docker.

## Installation

Clone or download this repository and open PowerShell in the project directory.

Run the setup script once:

```powershell
py setup.py
```

The setup script:

1. Creates the project's Python virtual environment.
2. Installs the required Python packages.
3. Creates a `.env` file from `.env.example`, if one does not already exist.
4. Downloads and installs PostgreSQL 18 as a separate Windows service.
5. Creates the `astronomy_db` database.
6. Restores the bundled database backup from `database/astronomy_db.dump`.

Windows may display a User Account Control prompt during PostgreSQL installation. The local PostgreSQL configuration and generated credentials are stored in `.local-postgres.json`, which is excluded from Git.

## Run the application

After setup has completed, start the application with:

```powershell
py project.py
```

The launcher starts the application's PostgreSQL service, waits for the database to become ready, and starts Streamlit. Press `Ctrl+C` in the terminal to stop the application.

Run `py setup.py` only for the initial installation or to repair an incomplete setup. You do not need to reinstall the dependencies or restore the database every time you launch the application.

## Database

The PostgreSQL database is named `astronomy_db`. The setup script installs a dedicated PostgreSQL service and selects an available local port starting at `55432`. The connection settings are supplied to the application by the launcher.

The complete database backup is included at:

```
database/astronomy_db.dump
```

To export a database configured in the project's `.env` file, run:

```powershell
py setup.py --export
```

The export creates a full PostgreSQL backup, `schema.sql`, and `insertion.sql` in the `exports/` directory.

## Image files

Reference astronomical images are stored in `datasets/star_images/`. Uploaded images are stored separately in `datasets/uploaded_star_images/` and are not stored inside PostgreSQL. Keep any uploaded image files that you want to retain when moving or copying the project.

## Optional Astrometry.net configuration

The optional Astrometry.net integration requires an API key. Add it to the project's `.env` file:

```env
ASTROMETRY_API_KEY=your_api_key
```

The main application can perform its image-identification workflow without this optional API integration.

## Project structure

```
.
├── astronomy/             # Database access, authentication, views, and identification
├── database/              # PostgreSQL backup and database documentation
├── datasets/              # Astronomical reference and uploaded images
├── ml/                    # Star detection, matching, and evaluation tools
├── scripts/               # Database utilities
├── setup.py               # Initial installation and database setup
├── project.py             # Application launcher
├── streamlit_app.py       # Streamlit application
├── requirements.txt       # Python dependencies
└── .env.example           # Environment configuration template
```

## Additional database utility

The optional synthetic-data utility can preview proposed database additions:

```powershell
py scripts/populate_synthetic.py
```

To apply the proposed additions:

```powershell
py scripts/populate_synthetic.py --apply
```

Review the dry-run output before using `--apply`.