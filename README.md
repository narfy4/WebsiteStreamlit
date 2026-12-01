# Astronomy Database — Streamlit

This is a Streamlit recreation of the astronomy portion of `narfy4/Website`.
It uses Psycopg2 directly and connects to the existing `astronomy_db` PostgreSQL
database. It does not create, migrate, or delete database tables.

## Important parity note

The original application is a Flask website with custom HTML/CSS/JavaScript.
Streamlit has a different rendering and interaction model, so exact pixel-for-pixel
appearance is not technically achievable while using native Streamlit widgets.
This project carries over the purple/lavender visual language, table browsing,
search, sorting, pagination, record details, star detail information, image
gallery, and upload workflow. Some original browser-specific behavior must be
reimplemented with Streamlit components.

The current upload workflow validates and stores images. It does **not** claim
that plate-solving / automated identification is complete. The original
Astrometry.net and identification pipeline has not yet been ported to Psycopg2.

## Setup (Windows PowerShell)

1. Place this folder alongside your existing `datasets` folder, or copy the
   `datasets` folder into this project. The application expects:
   - `datasets/star_images/`
   - `datasets/uploaded_star_images/`
2. Create a virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
3. Install dependencies:

   ```powershell
   python -m pip install -r requirements.txt
   ```
4. Copy `.env.example` to `.env` and enter your PostgreSQL password.
5. Start the app:

   ```powershell
   streamlit run project.py
   ```

## Database

Defaults to localhost:5432, database `astronomy_db`, user `postgres`.
Override these with `.env`. All SQL values are parameterized; table and column
identifiers are validated against the known astronomy schema and quoted safely.

## Current pages

- Dashboard with live record counts
- Browse all 14 astronomy tables
- Search by field, sort, page, and open record details
- Star details with physical properties, coordinates, catalog designations,
  planets, and associated image gallery
- Image upload with file validation and FITS WCS metadata extraction

The original Flask project is not modified by this package.
