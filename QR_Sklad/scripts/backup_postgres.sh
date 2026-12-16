#!/usr/bin/env bash
set -Eeuo pipefail
: "${QR_SKLAD_DSN:?QR_SKLAD_DSN must be set}"
: "${QR_SKLAD_BACKUP_DIR:?QR_SKLAD_BACKUP_DIR must be set}"
mkdir -p "$QR_SKLAD_BACKUP_DIR"
chmod 0700 "$QR_SKLAD_BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
file="$QR_SKLAD_BACKUP_DIR/qr_sklad-$stamp.dump"
umask 077
pg_dump --format=custom --no-owner --no-acl --file "$file" "$QR_SKLAD_DSN"
pg_restore --list "$file" >/dev/null
sha256sum "$file" > "$file.sha256"
echo "Backup created and archive listing verified: $file"
