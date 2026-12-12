#!/usr/bin/env bash

set -euo pipefail
source "$(dirname "$0")/local-demo-common.sh"
"$repo_root/scripts/preflight-local-demo.sh"

timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup="$DEMO_DATA_ROOT/backups/before-external-migration-$timestamp.dump"
project_name="$(demo_compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')"

if docker compose -f "$repo_root/compose.yml" -f "$repo_root/compose.override.yml" ps --status running db | grep -q db; then
  "$repo_root/scripts/backup-postgres.sh" "$backup"
fi

docker compose -f "$repo_root/compose.yml" -f "$repo_root/compose.override.yml" down

if docker volume inspect "${project_name}_app-redis-data" >/dev/null 2>&1; then
  docker run --rm \
    -v "${project_name}_app-redis-data:/source:ro" \
    -v "$DEMO_DATA_ROOT/redis:/target" \
    alpine sh -c 'cp -a /source/. /target/'
fi
if docker volume inspect "${project_name}_app-ranking-data" >/dev/null 2>&1; then
  docker run --rm \
    -v "${project_name}_app-ranking-data:/source:ro" \
    -v "$DEMO_DATA_ROOT/ranking:/target" \
    alpine sh -c 'cp -a /source/. /target/'
fi

docker run --rm -v "$DEMO_DATA_ROOT/postgres:/data" pgvector/pgvector:pg18-trixie \
  sh -c 'chown -R postgres:postgres /data'
docker run --rm -v "$DEMO_DATA_ROOT/redis:/data" redis:7.4-alpine \
  sh -c 'chown -R redis:redis /data'
demo_compose up -d db redis

for _ in $(seq 1 60); do
  status="$(demo_compose ps --format json db | sed -n 's/.*"Health":"\([^"]*\)".*/\1/p')"
  [[ "$status" == "healthy" ]] && break
  sleep 1
done
if [[ "${status:-}" != "healthy" ]]; then
  demo_compose logs db >&2
  exit 1
fi

if [[ -s "$backup" ]]; then
  demo_compose exec -T db pg_restore \
    --username postgres \
    --dbname app \
    --clean \
    --if-exists \
    --no-owner \
    --no-acl <"$backup"
fi

demo_compose up -d backend worker mailpit
echo "Demo data now uses $DEMO_DATA_ROOT"
echo "Rollback source volumes were preserved by Docker"
