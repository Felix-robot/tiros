#!/usr/bin/env bash
set -euo pipefail

backup_dir=${1:?Usage: scheduled-backup-postgres.sh ABSOLUTE_DIRECTORY}
if [[ "$backup_dir" != /* ]]; then
  echo "Backup directory must be absolute" >&2
  exit 2
fi
project_dir="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p -- "$backup_dir"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
partial="$backup_dir/app-$stamp.dump.partial"
final="$backup_dir/app-$stamp.dump"
trap 'rm -f -- "$partial"' EXIT
cd "$project_dir"
bash scripts/backup-postgres.sh "$partial"
bash scripts/verify-postgres-backup.sh "$partial"
mv -- "$partial" "$final"
trap - EXIT
echo "Verified backup: $final"
