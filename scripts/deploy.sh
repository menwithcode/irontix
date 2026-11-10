#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/gymapp}"
ENV_FILE="${ENV_FILE:-/etc/gymapp.env}"
SHA="${1:-}"

cd "$APP_DIR"
set -a
. "$ENV_FILE"
set +a

PREVIOUS="$(git rev-parse HEAD)"

BACKUP_DIR="${BACKUP_DIR:-/var/backups/gymapp}" bash scripts/backup_db.sh

git fetch --quiet origin main
if [ -n "$SHA" ]; then
  git checkout --quiet "$SHA"
else
  git checkout --quiet main
  git pull --quiet --ff-only origin main
fi

.venv/bin/pip install --quiet -r requirements.txt

if ! .venv/bin/python -m alembic upgrade head || ! .venv/bin/python -m app.gym.loader; then
  echo "update failed, going back to $PREVIOUS"
  git checkout --quiet "$PREVIOUS"
  .venv/bin/pip install --quiet -r requirements.txt
  exit 1
fi

sudo systemctl restart gymapp

for i in 1 2 3 4 5 6 7 8 9 10; do
  if curl -fsS http://127.0.0.1:8000/healthz >/dev/null; then
    echo "deployed $(git rev-parse --short HEAD)"
    exit 0
  fi
  sleep 3
done

echo "the app did not become healthy, going back to $PREVIOUS"
git checkout --quiet "$PREVIOUS"
.venv/bin/pip install --quiet -r requirements.txt
sudo systemctl restart gymapp
exit 1
