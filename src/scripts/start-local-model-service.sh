#!/usr/bin/env bash

set -euo pipefail
source "$(dirname "$0")/local-demo-common.sh"
"$repo_root/scripts/preflight-local-demo.sh"

venv="$DEMO_DATA_ROOT/runtime/model-venv"
python="$venv/bin/python"
pid_file="$DEMO_DATA_ROOT/runtime/model-service.pid"
log_file="$DEMO_DATA_ROOT/logs/model-service.log"
service_name="supply-demand-model-service.service"

if [[ ! -x "$python" ]]; then
  echo "Model runtime is missing; run scripts/prepare-local-model-runtime.sh" >&2
  exit 1
fi
if systemctl --user is-active --quiet "$service_name"; then
  echo "Model service is already running"
  exit 0
fi
[[ ! -f "$pid_file" ]] || unlink "$pid_file"

export HF_HOME="$DEMO_DATA_ROOT/models"
export HF_HUB_DISABLE_XET
export MODEL_BACKEND MODEL_DEVICE MODEL_USE_FP16
export MODEL_EMBED_BATCH_SIZE MODEL_EMBED_MAX_LENGTH
export MODEL_RERANK_BATCH_SIZE MODEL_RERANK_QUERY_MAX_LENGTH
export MODEL_RERANK_PASSAGE_MAX_LENGTH

: >"$log_file"
systemctl --user reset-failed "$service_name" 2>/dev/null || true
systemd-run --user \
  --unit "$service_name" \
  --property "WorkingDirectory=$repo_root" \
  --property "Restart=on-failure" \
  --property "RestartSec=3" \
  --property "StandardOutput=append:$log_file" \
  --property "StandardError=append:$log_file" \
  --setenv "HF_HOME=$HF_HOME" \
  --setenv "HF_HUB_DISABLE_XET=$HF_HUB_DISABLE_XET" \
  --setenv "MODEL_BACKEND=$MODEL_BACKEND" \
  --setenv "MODEL_DEVICE=$MODEL_DEVICE" \
  --setenv "MODEL_USE_FP16=$MODEL_USE_FP16" \
  --setenv "MODEL_EMBED_BATCH_SIZE=$MODEL_EMBED_BATCH_SIZE" \
  --setenv "MODEL_EMBED_MAX_LENGTH=$MODEL_EMBED_MAX_LENGTH" \
  --setenv "MODEL_RERANK_BATCH_SIZE=$MODEL_RERANK_BATCH_SIZE" \
  --setenv "MODEL_RERANK_QUERY_MAX_LENGTH=$MODEL_RERANK_QUERY_MAX_LENGTH" \
  --setenv "MODEL_RERANK_PASSAGE_MAX_LENGTH=$MODEL_RERANK_PASSAGE_MAX_LENGTH" \
  "$python" -m uvicorn model_service.main:app \
    --app-dir "$repo_root" \
    --host 172.17.0.1 \
    --port 8001 >/dev/null

for _ in $(seq 1 30); do
  if curl --fail --silent http://172.17.0.1:8001/health >/dev/null; then
    echo "Model service started as $service_name"
    exit 0
  fi
  if ! systemctl --user is-active --quiet "$service_name"; then
    tail -100 "$log_file" >&2
    exit 1
  fi
  sleep 1
done

echo "Model service did not become healthy; see $log_file" >&2
exit 1
