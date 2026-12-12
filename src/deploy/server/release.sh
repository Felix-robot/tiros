#!/usr/bin/env bash
# Install a release package built by deploy/pack-release.sh. Run on the server as ubuntu:
#   bash release.sh /tmp/tiros-release.tar.gz
# Steps: back up, unpack to /opt/tiros/release.new, build the image on the server, switch directories
# (the previous one stays as release.prev), start with the new image tag, wait for the health check.
# Rollback without a schema change: cd /opt/tiros/release.prev/deploy &&
#   sudo IMAGE_TAG=$(cat /opt/tiros/previous-tag) docker compose -f compose.tiros-hk.yml up -d
set -euo pipefail
PKG=${1:-/tmp/tiros-release.tar.gz}
BASE=/opt/tiros
TAG=$(date +%m%d%H%M)
[ -f "$PKG" ] || { echo "no package at $PKG"; exit 1; }

if [ -x $BASE/bin/backup.sh ]; then sudo $BASE/bin/backup.sh pre-$TAG; else echo "warning: no backup script installed"; fi

sudo rm -rf $BASE/release.new && sudo mkdir -p $BASE/release.new
sudo tar -xzf "$PKG" -C $BASE/release.new
sudo chown -R root:root $BASE/release.new
# the package root comes from mktemp (0700); compose runs from inside it as ubuntu
sudo chmod -R go+rX $BASE/release.new
echo "revision: $(cat $BASE/release.new/REVISION 2>/dev/null || echo unknown)"
if [ -f $BASE/release.new/deploy/server/cos_sync.py ]; then
  sudo python3 $BASE/release.new/deploy/server/cos_sync.py $BASE/release.new/backend/app/frontend/assets
fi

sudo docker build -q -f $BASE/release.new/deploy/Dockerfile.cloud -t tiros:$TAG $BASE/release.new > /dev/null
OLD=$(sudo docker inspect -f '{{.Config.Image}}' tiros-api-1 2>/dev/null || true)

sudo rm -rf $BASE/release.prev
[ -d $BASE/release ] && sudo mv $BASE/release $BASE/release.prev
sudo mv $BASE/release.new $BASE/release
if [ -f $BASE/release/deploy/server/autoscale.sh ]; then
  sudo bash $BASE/release/deploy/server/autoscale.sh
fi
if [ -f $BASE/release/deploy/server/tiros-autoscale.service ]; then
  sudo cp -f $BASE/release/deploy/server/tiros-autoscale.service /etc/systemd/system/tiros-autoscale.service
  sudo systemctl daemon-reload
  sudo systemctl enable tiros-autoscale.service >/dev/null 2>&1 || true
fi
cd $BASE/release/deploy
sudo IMAGE_TAG=$TAG docker compose -f compose.tiros-hk.yml up -d

ok=
for _ in $(seq 1 40); do
  if curl -sf https://tiro.tryalook.cn/api/v1/utils/health-check/ > /dev/null; then ok=1; break; fi
  sleep 3
done
[ -n "$ok" ] || { echo "health check failed; see: sudo docker logs --tail 80 tiros-api-1"; exit 1; }

echo "${OLD#tiros:}" | sudo tee $BASE/previous-tag > /dev/null
echo "$TAG" | sudo tee $BASE/current-tag > /dev/null
# keep the current and the previous image, remove older tiros images
for img in $(sudo docker images tiros --format '{{.Repository}}:{{.Tag}}'); do
  [ "$img" = "tiros:$TAG" ] || [ "$img" = "$OLD" ] || sudo docker image rm "$img" > /dev/null 2>&1 || true
done
rm -f "$PKG"
echo "released tiros:$TAG (previous $OLD)"
