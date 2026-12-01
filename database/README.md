# Bundled PostgreSQL database

The complete custom-format PostgreSQL backup is stored at:

`database/astronomy_db.dump`

It was exported from the original astronomy database with `py project.py export`.
It contains the original schema and records.

On Windows, `py project.py run` installs a separate native PostgreSQL service
when needed, creates a separate local `astronomy_db` database, and restores
this backup on first startup. It does not connect to or modify an existing
PostgreSQL service or database on the computer.

The backup does not contain image files stored outside PostgreSQL. The
repository's tracked reference images and any required uploaded-image fixtures
must also be present at their original relative paths.

The installer generates a local database password and stores it in the ignored
`.local-postgres.json` file. Do not commit that file.
