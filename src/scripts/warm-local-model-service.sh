#!/usr/bin/env bash

set -euo pipefail
source "$(dirname "$0")/local-demo-common.sh"

base_url="http://172.17.0.1:8001"
curl --fail --silent --show-error \
  --max-time 1800 \
  -H 'Content-Type: application/json' \
  -d '{"texts":["寻找数据科学伙伴完成指标分析","提供 Python 和数据分析服务"]}' \
  "$base_url/embed" >"$DEMO_DATA_ROOT/runtime/embed-smoke.json"

curl --fail --silent --show-error \
  --max-time 1800 \
  -H 'Content-Type: application/json' \
  -d '{"query":"寻找 Flutter 工程师开发移动应用","documents":["资深 Flutter 工程师，接受远程合作","只提供线下会计服务"]}' \
  "$base_url/rerank" >"$DEMO_DATA_ROOT/runtime/rerank-smoke.json"

"$DEMO_DATA_ROOT/runtime/model-venv/bin/python" - <<'PY'
import json
import os
from pathlib import Path

root = Path(os.environ["DEMO_DATA_ROOT"]) / "runtime"
embedding = json.loads((root / "embed-smoke.json").read_text())
reranking = json.loads((root / "rerank-smoke.json").read_text())
assert embedding["model_version"] == "BAAI/bge-m3"
assert embedding["fallback"] is False
assert len(embedding["vectors"]) == 2
assert all(len(vector) == 1024 for vector in embedding["vectors"])
assert reranking["model_version"] == "BAAI/bge-reranker-v2-m3"
assert len(reranking["scores"]) == 2
assert reranking["scores"][0] > reranking["scores"][1]
print("BGE-M3 and reranker warmup passed")
PY

curl --fail --silent "$base_url/health"
echo
nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader
