#!/usr/bin/env bash

set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
local_env="$repo_root/.env.local-demo"

if [[ ! -f "$local_env" ]]; then
  echo "Missing $local_env; copy .env.local-demo.example first" >&2
  exit 2
fi

set -a
source <(sed 's/\r$//' "$repo_root/.env")
source <(sed 's/\r$//' "$local_env")
set +a

: "${DEMO_DATA_ROOT:?Set DEMO_DATA_ROOT in .env.local-demo}"
: "${DEMO_DATA_FILESYSTEM_UUID:?Set DEMO_DATA_FILESYSTEM_UUID in .env.local-demo}"

compose_files=(
  -f "$repo_root/compose.yml"
  -f "$repo_root/compose.override.yml"
  -f "$repo_root/compose.local-demo.yml"
)
compose_env=(
  --env-file "$repo_root/.env"
  --env-file "$local_env"
)

demo_compose() {
  docker compose "${compose_env[@]}" "${compose_files[@]}" "$@"
}
