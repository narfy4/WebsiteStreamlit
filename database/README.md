# Bundled PostgreSQL database

The complete custom-format PostgreSQL backup is stored at:

`database/astronomy_db.dump`

The backup contains the original astronomy database schema and records.

On Windows, run `py setup.py` once to create the Python environment, install
the required dependencies, install the separate native PostgreSQL service,
create the project's local `astronomy_db` database, and restore this backup.

After setup, run `py project.py` whenever you want to launch the Streamlit
application. The `project.py` launcher starts the existing project PostgreSQL
service and then starts Streamlit; it does not reinstall dependencies or
restore the database.

The PostgreSQL service and data directory are separate from any existing
PostgreSQL installation or database on the computer. Local generated
credentials are stored in the ignored `.local-postgres.json` file.

The backup does not contain image files stored outside PostgreSQL. The
repository's tracked reference images and any required uploaded-image fixtures
must also be present at their original relative paths.
