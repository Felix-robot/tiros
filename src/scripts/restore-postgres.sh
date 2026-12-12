#!/usr/bin/env bash

set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "Usage: RESTORE_DATABASE=app $0 /absolute/path/to/backup.dump --confirm=app" >&2
  exit 2
fi

backup_path="$1"
database_name="${RESTORE_DATABASE:-app}"
confirmation="$2"
if [[ "$backup_path" != /* || ! -s "$backup_path" ]]; then
  echo "Backup must be an existing, non-empty absolute path" >&2
  exit 2
fi
if [[ ! "$database_name" =~ ^[a-zA-Z][a-zA-Z0-9_]{0,62}$ ]]; then
  echo "Invalid RESTORE_DATABASE" >&2
  exit 2
fi
if [[ "$confirmation" != "--confirm=$database_name" ]]; then
  echo "Refusing destructive restore without --confirm=$database_name" >&2
  exit 2
fi

docker compose exec -T db dropdb \
  --username postgres \
  --if-exists \
  --force \
  "$database_name"
docker compose exec -T db createdb --username postgres "$database_name"
docker compose exec -T db pg_restore \
  --username postgres \
  --dbname "$database_name" \
  --no-owner \
  --no-acl <"$backup_path"
echo "PostgreSQL database $database_name restored from $backup_path"
