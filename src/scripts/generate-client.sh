#! /usr/bin/env bash

set -e
set -x

cd backend
FASTAPI_ENV=development uv run python -c "import app.main; import json; print(json.dumps(app.main.app.openapi()))" > ../openapi.json
cd ..
mv openapi.json frontend/
if command -v bun >/dev/null 2>&1; then
  bun run --filter frontend generate-client
else
  npx -y bun run --filter frontend generate-client
fi

# The generator emits whitespace-only blank lines. Keep generated output clean
# without running the repository-wide auto-fixer and touching unrelated UI files.
sed -i 's/[[:space:]]\+$//' frontend/src/client/*.ts
