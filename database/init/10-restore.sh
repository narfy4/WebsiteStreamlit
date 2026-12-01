#!/bin/bash
set -Eeuo pipefail

BACKUP_FILE="/backups/astronomy_db.dump"

if [[ ! -s "$BACKUP_FILE" ]]; then
    echo "ERROR: $BACKUP_FILE is missing or empty."
    echo "Place the exported PostgreSQL custom-format backup at database/astronomy_db.dump."
    exit 1
fi

echo "Restoring the bundled astronomy database..."
pg_restore \
    --no-owner \
    --no-privileges \
    --exit-on-error \
    --dbname="$POSTGRES_DB" \
    --username="$POSTGRES_USER" \
    "$BACKUP_FILE"

echo "Astronomy database restore completed."
