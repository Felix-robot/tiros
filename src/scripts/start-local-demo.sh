#!/usr/bin/env bash

set -euo pipefail
source "$(dirname "$0")/local-demo-common.sh"

"$repo_root/scripts/preflight-local-demo.sh"
"$repo_root/scripts/start-local-clamav.sh"
"$repo_root/scripts/start-local-model-service.sh"
"$repo_root/scripts/warm-local-model-service.sh"
demo_compose up -d backend worker mailpit

backend_port="${BACKEND_PORT:-8000}"
for _ in $(seq 1 60); do
  if curl --fail --silent "http://localhost:$backend_port/api/v1/utils/health-check/" >/dev/null; then
    echo "Local full demo is ready"
    echo "App and API: http://localhost:$backend_port"
    echo "Swagger: http://localhost:$backend_port/docs"
    echo "Mailpit: http://localhost:8025"
    exit 0
  fi
  sleep 1
done

demo_compose ps
demo_compose logs --tail 100 backend worker >&2
exit 1
