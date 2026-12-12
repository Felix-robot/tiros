#!/usr/bin/env bash

set -euo pipefail
source "$(dirname "$0")/local-demo-common.sh"

service_name="supply-demand-model-service.service"
pid_file="$DEMO_DATA_ROOT/runtime/model-service.pid"
if ! systemctl --user is-active --quiet "$service_name"; then
  [[ ! -f "$pid_file" ]] || unlink "$pid_file"
  echo "Model service is not running"
  exit 0
fi
systemctl --user stop "$service_name"
[[ ! -f "$pid_file" ]] || unlink "$pid_file"
echo "Model service stopped"
