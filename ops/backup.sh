#!/bin/sh
set -eu
umask 077
: "${AVAY_BACKUP_DIR:?Set AVAY_BACKUP_DIR}"
: "${AVAY_BACKUP_AGE_RECIPIENT:?Set AVAY_BACKUP_AGE_RECIPIENT}"
mkdir -p "$AVAY_BACKUP_DIR"
target="$AVAY_BACKUP_DIR/avay-$(date -u +%Y%m%dT%H%M%SZ).dump.age"
raw="$(mktemp "$AVAY_BACKUP_DIR/.avay-dump.XXXXXXXX")"
encrypted="$(mktemp "$AVAY_BACKUP_DIR/.avay-age.XXXXXXXX")"
trap 'rm -f "$raw" "$encrypted"' EXIT HUP INT TERM
docker compose exec -T db sh -c 'exec pg_dump --format=custom --username "$POSTGRES_USER" "$POSTGRES_DB"' > "$raw"
test -s "$raw"
age --encrypt --recipient "$AVAY_BACKUP_AGE_RECIPIENT" --output "$encrypted" "$raw"
mv "$encrypted" "$target"
printf '%s\n' "$target"
