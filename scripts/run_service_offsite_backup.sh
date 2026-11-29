#!/usr/bin/env bash
# Create and remotely verify one encrypted backup for exactly one service owner.
set -Eeuo pipefail

service="${1:-}"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"

case "$service" in
  commerce)
    backup_script="commerce_db_backup.sh"
    upload_script="commerce_offsite_backup.sh"
    ;;
  analytics)
    backup_script="analytics_db_backup.sh"
    upload_script="analytics_offsite_backup.sh"
    ;;
  identity|crm|notification)
    backup_script="service_db_backup.sh"
    upload_script="service_offsite_backup.sh"
    ;;
  *)
    printf 'Usage: %s commerce|analytics|identity|crm|notification\n' "$0" >&2
    exit 2
    ;;
esac

if [[ "$service" == "identity" || "$service" == "crm" || "$service" == "notification" ]]; then
  backup_output="$(bash "$script_dir/$backup_script" "$service")"
else
  backup_output="$(bash "$script_dir/$backup_script")"
fi
printf '%s\n' "$backup_output"

archive="$(printf '%s\n' "$backup_output" | sed -n 's/^Backup created: //p' | tail -n 1)"
if [[ -z "$archive" || "$archive" != *.dump.age || ! -f "$archive" || -L "$archive" ]]; then
  printf 'Backup command did not return a valid encrypted archive path.\n' >&2
  exit 3
fi

if [[ "$service" == "identity" || "$service" == "crm" || "$service" == "notification" ]]; then
  bash "$script_dir/$upload_script" "$service" "$archive"
else
  bash "$script_dir/$upload_script" "$archive"
fi
