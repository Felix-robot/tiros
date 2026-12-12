#!/usr/bin/env bash

set -euo pipefail

if [[ $# -ne 1 || "$1" != /* || ! -s "$1" ]]; then
  echo "Usage: $0 /absolute/path/to/backup.dump" >&2
  exit 2
fi

backup_path="$1"
database_name="app_restore_smoke_$(date -u +%Y%m%d%H%M%S)_$$"
cleanup() {
  docker compose exec -T db dropdb \
    --username postgres \
    --if-exists \
    --force \
    "$database_name" >/dev/null
}
trap cleanup EXIT

docker compose exec -T db createdb --username postgres "$database_name"
docker compose exec -T db pg_restore \
  --username postgres \
  --dbname "$database_name" \
  --no-owner \
  --no-acl <"$backup_path"
restored_revision="$(docker compose exec -T db psql \
  --username postgres \
  --dbname "$database_name" \
  --tuples-only \
  --no-align \
  --command 'SELECT version_num FROM alembic_version')"
if [[ -z "$restored_revision" ]]; then
  echo "Restored database has no Alembic revision" >&2
  exit 1
fi
echo "Backup restore verified at Alembic revision $restored_revision"
