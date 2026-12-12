#!/usr/bin/env bash

set -euo pipefail
source "$(dirname "$0")/local-demo-common.sh"
"$repo_root/scripts/preflight-local-demo.sh"

root="$DEMO_DATA_ROOT/runtime/clamav"
install="$root/root"
socket_path="$root/socket/clamd.sock"
lib_dir="$install/usr/lib/x86_64-linux-gnu"
cert_dir="$install/etc/clamav/certs"
mkdir -p "$root/packages" "$root/signatures" "$root/socket" "$root/logs"

scanner_ready() {
  python3 - "$socket_path" <<'PY'
import socket
import sys

try:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(2)
        connection.connect(sys.argv[1])
        connection.sendall(b"zPING\0")
        if connection.recv(16).strip(b"\0") != b"PONG":
            raise OSError("unexpected scanner reply")
except OSError:
    raise SystemExit(1)
PY
}

if [[ ! -x "$install/usr/sbin/clamd" ]]; then
  (cd "$root/packages" && apt download clamav-base clamav-daemon clamav-freshclam libclamav12 libmspack0 libjson-c5)
  mkdir -p "$install"
  for package in "$root"/packages/*.deb; do
    dpkg-deb -x "$package" "$install"
  done
fi

cat >"$root/freshclam.conf" <<EOF
DatabaseDirectory $root/signatures
DatabaseOwner $(id -un)
DatabaseMirror database.clamav.net
UpdateLogFile $root/logs/freshclam.log
LogTime yes
EOF
cat >"$root/clamd.conf" <<EOF
DatabaseDirectory $root/signatures
LocalSocket $socket_path
LocalSocketMode 660
User $(id -un)
Foreground yes
LogFile $root/logs/clamd.log
LogTime yes
StreamMaxLength 30M
MaxFileSize 30M
MaxScanSize 100M
EOF

export LD_LIBRARY_PATH="$lib_dir"
export CVD_CERTS_DIR="$cert_dir"
daily_db="$root/signatures/daily.cld"
if [[ ! -f "$daily_db" ]]; then
  daily_db="$root/signatures/daily.cvd"
fi
if [[ ! -f "$daily_db" ]] || [[ -n "$(find "$daily_db" -mmin +1440 -print)" ]]; then
  "$install/usr/bin/freshclam" --config-file="$root/freshclam.conf" --cvdcertsdir="$cert_dir" --quiet
fi

if scanner_ready; then
  echo "ClamAV is ready on the external disk"
  exit 0
fi

docker image inspect backend:latest >/dev/null
if ! docker container inspect tiros-clamav >/dev/null 2>&1; then
  if [[ -S "$socket_path" ]]; then
    unlink "$socket_path"
  fi
  mkdir -p "$root/tmp"
  docker run -d --name tiros-clamav --read-only \
    --user "$(id -u):$(id -g)" -v "$root:$root" \
    -e "LD_LIBRARY_PATH=$lib_dir" -e "CVD_CERTS_DIR=$cert_dir" -e "TMPDIR=$root/tmp" \
    backend:latest "$install/usr/sbin/clamd" --foreground \
    --config-file="$root/clamd.conf" --cvdcertsdir="$cert_dir" >/dev/null
else
  docker start tiros-clamav >/dev/null
fi
for _ in $(seq 1 90); do
  if scanner_ready; then
    echo "ClamAV is ready on the external disk"
    exit 0
  fi
  sleep 1
done
docker logs --tail 40 tiros-clamav >&2
exit 1
