#!/usr/bin/env bash
# Build the frontend and pack the current commit into a release package for deploy/server/release.sh.
# Usage (clean work tree): bash deploy/pack-release.sh [out.tar.gz]
# TIROS_ASSET_BASE (optional, e.g. a COS/CDN bucket URL): the page loads the hashed
# files under assets/ from there (frontend/vite.config.ts). Upload backend/app/frontend/assets to it before the
# server switches to this package (deploy/server/cos_sync.py).
set -euo pipefail
umask 022  # the server reads the package as another user
cd "$(dirname "$0")/.."
PFX=$(git rev-parse --show-prefix)
[ -z "$(git status --porcelain .)" ] || { echo "work tree not clean: the package is built from HEAD"; exit 1; }
OUT=$(realpath -m "${1:-tiros-release.tar.gz}")
REV=$(git rev-parse --short HEAD)
echo "asset base: ${TIROS_ASSET_BASE:-(own server)}"
(cd frontend && VITE_API_URL= TIROS_ASSET_BASE="${TIROS_ASSET_BASE:-}" bun run build)
TMP=$(mktemp -d)
chmod 755 "$TMP"
trap 'rm -rf "$TMP"' EXIT
git archive "HEAD:${PFX%/}" | tar -x -C "$TMP"
mkdir -p "$TMP/backend/app/frontend"
cp -a backend/app/frontend/. "$TMP/backend/app/frontend/"
echo "$REV" > "$TMP/REVISION"
tar -czf "$OUT" -C "$TMP" .
echo "packed $REV -> $OUT ($(du -h "$OUT" | cut -f1))"
echo "then: copy it to the server's /tmp and run: bash /opt/tiros/release/deploy/server/release.sh /tmp/$(basename "$OUT")"
