#!/usr/bin/env bash

set -euo pipefail
source "$(dirname "$0")/local-demo-common.sh"

probe_path="$DEMO_DATA_ROOT"
while [[ ! -e "$probe_path" && "$probe_path" != "/" ]]; do
  probe_path="$(dirname "$probe_path")"
done
mount_target="$(findmnt -no TARGET --target "$probe_path" 2>/dev/null || true)"
actual_uuid="$(findmnt -no UUID --target "$probe_path" 2>/dev/null || true)"
if [[ -z "$mount_target" || "$actual_uuid" != "$DEMO_DATA_FILESYSTEM_UUID" ]]; then
  echo "External demo disk is not mounted at $DEMO_DATA_ROOT" >&2
  echo "Expected filesystem UUID: $DEMO_DATA_FILESYSTEM_UUID" >&2
  echo "Actual filesystem UUID: ${actual_uuid:-none}" >&2
  exit 1
fi

available_kib="$(df --output=avail "$mount_target" | tail -1 | tr -d ' ')"
minimum_kib=$((50 * 1024 * 1024))
if (( available_kib < minimum_kib )); then
  echo "External demo disk needs at least 50 GiB free" >&2
  exit 1
fi

mkdir -p \
  "$DEMO_DATA_ROOT/backups" \
  "$DEMO_DATA_ROOT/logs" \
  "$DEMO_DATA_ROOT/models" \
  "$DEMO_DATA_ROOT/media" \
  "$DEMO_DATA_ROOT/postgres" \
  "$DEMO_DATA_ROOT/ranking" \
  "$DEMO_DATA_ROOT/redis" \
  "$DEMO_DATA_ROOT/runtime" \
  "$DEMO_DATA_ROOT/uv-cache"

touch "$DEMO_DATA_ROOT/.write-test"
unlink "$DEMO_DATA_ROOT/.write-test"

if ! command -v nvidia-smi >/dev/null 2>&1; then
  echo "nvidia-smi is required for the full local demo" >&2
  exit 1
fi
if ! nvidia-smi --query-gpu=name --format=csv,noheader | grep -q .; then
  echo "NVIDIA GPU is unavailable" >&2
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Docker daemon is unavailable" >&2
  exit 1
fi

echo "Local demo preflight passed"
echo "Data root: $DEMO_DATA_ROOT"
echo "Free space: $((available_kib / 1024 / 1024)) GiB"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
