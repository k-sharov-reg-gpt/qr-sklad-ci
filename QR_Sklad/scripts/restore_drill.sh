#!/usr/bin/env bash
set -Eeuo pipefail
: "${QR_SKLAD_RESTORE_DSN:?Set QR_SKLAD_RESTORE_DSN to an isolated restore target}"
: "${QR_SKLAD_BACKUP_FILE:?Set QR_SKLAD_BACKUP_FILE to a verified custom-format dump}"
if [[ "${QR_SKLAD_RESTORE_CONFIRM:-}" != "RESTORE_TO_ISOLATED_DATABASE" ]]; then
  echo "Refusing restore: set QR_SKLAD_RESTORE_CONFIRM=RESTORE_TO_ISOLATED_DATABASE" >&2
  exit 2
fi
if [[ ! -r "$QR_SKLAD_BACKUP_FILE" ]]; then
  echo "Backup file is not readable" >&2
  exit 2
fi
target_db="$(psql "$QR_SKLAD_RESTORE_DSN" -Atqc 'SELECT current_database()')"
if [[ ! "$target_db" =~ (_restore|_drill)$ ]]; then
  echo "Refusing restore: target database name must end in _restore or _drill (got: $target_db)" >&2
  exit 2
fi
if [[ ! -r "$QR_SKLAD_BACKUP_FILE.sha256" ]]; then
  echo "Backup checksum sidecar is required" >&2
  exit 2
fi
(cd "$(dirname "$QR_SKLAD_BACKUP_FILE")" && sha256sum -c "$(basename "$QR_SKLAD_BACKUP_FILE").sha256")
pg_restore --clean --if-exists --no-owner --no-acl --exit-on-error \
  --dbname "$QR_SKLAD_RESTORE_DSN" "$QR_SKLAD_BACKUP_FILE"
psql "$QR_SKLAD_RESTORE_DSN" -v ON_ERROR_STOP=1 -c "SELECT count(*) AS products FROM qr_sklad.products"
echo "Restore drill completed. Validate business invariants and record RTO/RPO."
