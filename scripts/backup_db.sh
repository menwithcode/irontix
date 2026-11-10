#!/usr/bin/env bash
set -euo pipefail
: "${DATABASE_URL:?set DATABASE_URL}"
DIR="${BACKUP_DIR:-./backups}"
KEEP="${BACKUP_KEEP:-30}"
mkdir -p "$DIR"
FILE="$DIR/gym_app_$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
pg_dump "${DATABASE_URL/+psycopg/}" --no-owner --no-privileges | gzip > "$FILE"
gzip -t "$FILE"
ls -1t "$DIR"/gym_app_*.sql.gz | tail -n +"$((KEEP + 1))" | xargs -r rm --
echo "backup ok: $FILE"
