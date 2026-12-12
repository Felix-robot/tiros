#!/usr/bin/env bash

set -euo pipefail
source "$(dirname "$0")/local-demo-common.sh"
"$repo_root/scripts/preflight-local-demo.sh"

venv="$DEMO_DATA_ROOT/runtime/model-venv"
export UV_CACHE_DIR="$DEMO_DATA_ROOT/uv-cache"

uv venv --python 3.12 --allow-existing "$venv"
uv pip install --python "$venv/bin/python" \
  --index-url https://download.pytorch.org/whl/cu130 \
  "torch==2.9.1"
uv pip install --python "$venv/bin/python" \
  "fastapi==0.141.1" \
  "uvicorn[standard]==0.38.0" \
  "pydantic==2.13.5" \
  "transformers>=4.44.2,<5" \
  "FlagEmbedding==1.3.5"

"$venv/bin/python" -c \
  'import torch; assert torch.cuda.is_available(); print(torch.__version__, torch.cuda.get_device_name(0))'
echo "GPU model runtime is ready at $venv"
