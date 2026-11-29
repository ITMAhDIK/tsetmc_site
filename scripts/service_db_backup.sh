#!/usr/bin/env bash
# Encrypted custom-format backup for an independently owned Identity/CRM/Notification DB.
set -Eeuo pipefail
service="${1:-}"
case "$service" in identity|crm|notification) ;; *) printf 'Usage: %s identity|crm|notification\n' "$0" >&2; exit 2 ;; esac
prefix="$(printf '%s' "$service" | tr '[:lower:]' '[:upper:]')"
url_var="${prefix}_BACKUP_DATABASE_URL"; db_var="${prefix}_EXPECTED_DATABASE_NAME"
dir_var="${prefix}_BACKUP_DIR"; recipient_var="${prefix}_BACKUP_AGE_RECIPIENT"; kind_var="${prefix}_BACKUP_KIND"
database_url="${!url_var:-}"; expected_db="${!db_var:-}"; backup_dir_value="${!dir_var:-}"
recipient="${!recipient_var:-}"; backup_kind="${!kind_var:-daily}"
: "${database_url:?$url_var is required}"; : "${expected_db:?$db_var is required}"
: "${backup_dir_value:?$dir_var is required}"; : "${recipient:?$recipient_var is required}"
case "$backup_kind" in daily|weekly|monthly|migration) ;; *) printf 'Invalid backup kind.\n' >&2; exit 2 ;; esac
for tool in psql pg_dump pg_restore sha256sum awk age; do command -v "$tool" >/dev/null 2>&1 || { printf 'Required command not found: %s\n' "$tool" >&2; exit 127; }; done
if [[ "$database_url" == *"password="* || "$database_url" =~ ^[[:alpha:]][[:alnum:]+.-]*://[^/]*:[^/@]*@ ]]; then
  printf 'Do not embed a database password in the DSN; use a protected PGPASSFILE.\n' >&2; exit 2
fi
umask 077
[[ ! -L "$backup_dir_value" ]] || { printf 'Backup directory must not be a symlink.\n' >&2; exit 2; }
mkdir -p -- "$backup_dir_value"
backup_dir="$(cd -- "$backup_dir_value" && pwd -P)"
[[ -d "$backup_dir" && ! -L "$backup_dir" ]] || { printf 'Backup directory is not a regular directory.\n' >&2; exit 2; }
[[ "$(stat -c '%u' "$backup_dir")" == "$(id -u)" ]] || { printf 'Backup directory must be owned by the backup process user.\n' >&2; exit 2; }
chmod 700 "$backup_dir"
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
if repo_root="$(git -C "$script_dir" rev-parse --show-toplevel 2>/dev/null)"; then
  repo_root="$(cd -- "$repo_root" && pwd -P)"
  case "$backup_dir/" in "$repo_root/"*) printf 'Refusing to write backup inside the Git repository.\n' >&2; exit 2 ;; esac
fi
dsn_host=""
if [[ "$database_url" =~ ^postgres(ql)?://([^/@?]+@)?(\[[^]]+\]|[^:/?]+) ]]; then
  dsn_host="${BASH_REMATCH[3]}"; dsn_host="${dsn_host#[}"; dsn_host="${dsn_host%]}"
elif [[ "$database_url" =~ (^|[[:space:]])host=([^[:space:]]+) ]]; then dsn_host="${BASH_REMATCH[2]}"; else dsn_host="localhost"; fi
for host in ${dsn_host//,/ }; do
  case "$host" in localhost|127.0.0.1|::1) ;; *)
    [[ "$database_url" == *"sslmode=verify-full"* ]] || { printf 'Remote backup database connections require sslmode=verify-full.\n' >&2; exit 2; } ;;
  esac
done
actual_db="$(psql "$database_url" -X -A -t -q -c 'SELECT current_database()')"
[[ "$actual_db" == "$expected_db" ]] || { printf 'Connected database name does not match %s.\n' "$db_var" >&2; exit 3; }
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"; base_name="tloomberg-$service-$backup_kind-$timestamp-$$"
final_archive="$backup_dir/$base_name.dump.age"; final_checksum="$final_archive.sha256"
[[ ! -e "$final_archive" && ! -e "$final_checksum" ]] || { printf 'Refusing to overwrite an existing backup.\n' >&2; exit 4; }
umask 077
tmp_dump="$(mktemp "$backup_dir/.$service-dump.XXXXXX")"
tmp_archive="$(mktemp "$backup_dir/.$service-archive.XXXXXX")"; tmp_checksum="$tmp_archive.sha256"
cleanup() { [[ -z "$tmp_dump" ]] || rm -f -- "$tmp_dump"; [[ -z "$tmp_archive" ]] || rm -f -- "$tmp_archive"; [[ -z "$tmp_checksum" ]] || rm -f -- "$tmp_checksum"; }
trap cleanup EXIT
pg_dump --format=custom --no-owner --no-acl --file="$tmp_dump" "$database_url"
pg_restore --list "$tmp_dump" >/dev/null
rm -f -- "$tmp_archive"
age --encrypt --recipient "$recipient" --output "$tmp_archive" "$tmp_dump"
sha256sum "$tmp_archive" | awk '{print $1}' > "$tmp_checksum"
chmod 600 "$tmp_archive" "$tmp_checksum"
mv -- "$tmp_archive" "$final_archive"; tmp_archive=""
mv -- "$tmp_checksum" "$final_checksum"; tmp_checksum=""
rm -f -- "$tmp_dump"; tmp_dump=""
printf 'Backup created: %s\n' "$final_archive"
printf 'SHA-256 file: %s\n' "$final_checksum"
printf 'Service: %s; encryption: age recipient key only.\n' "$service"
