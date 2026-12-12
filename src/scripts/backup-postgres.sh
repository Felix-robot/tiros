#!/usr/bin/env bash

set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "Usage: $0 /absolute/path/to/backup.dump" >&2
  exit 2
fi

output_path="$1"
if [[ "$output_path" != /* ]]; then
  echo "Backup path must be absolute" >&2
  exit 2
fi

mkdir -p "$(dirname "$output_path")"
database_name="${BACKUP_DATABASE:-app}"
docker compose exec -T db pg_dump \
  --username postgres \
  --dbname "$database_name" \
  --format custom \
  --no-owner \
  --no-acl >"$output_path"
test -s "$output_path"
echo "PostgreSQL backup written to $output_path"
