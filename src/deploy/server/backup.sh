#!/usr/bin/env bash
# Back up the Tiros database and uploaded files into /opt/tiros/backups (kept 14 days).
# Installed on the server as /opt/tiros/bin/backup.sh and run daily by tiros-backup.timer;
# deploy/server/release.sh also runs it before every release. Usage: backup.sh [label]
set -euo pipefail
DIR=/opt/tiros/backups
KEEP_DAYS=${KEEP_DAYS:-14}
LABEL=${1:-daily}
TS=$(date +%Y%m%d-%H%M)
umask 077
mkdir -p "$DIR"

db="$DIR/tiros-db-$TS-$LABEL.dump"
docker exec tiros-db-1 pg_dump -U postgres -d tiros -Fc > "$db.part"
docker exec -i tiros-db-1 pg_restore --list < "$db.part" > /dev/null   # the archive must be readable
mv "$db.part" "$db"

media="$DIR/tiros-media-$TS-$LABEL.tar.gz"
docker exec tiros-api-1 tar -czf - -C /media . > "$media.part"
tar -tzf "$media.part" > /dev/null
mv "$media.part" "$media"

find "$DIR" -maxdepth 1 -name 'tiros-*' -mtime +"$KEEP_DAYS" -delete
echo "backup ok: $(du -h "$db" | cut -f1) db, $(du -h "$media" | cut -f1) media, $(ls "$DIR" | wc -l) files kept"
