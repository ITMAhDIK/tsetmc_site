#!/usr/bin/env bash
# Restore a service backup into a pre-created, empty, explicitly non-production database.
set -Eeuo pipefail
service="${1:-}"; backup_file="${2:-}"
case "$service" in identity|crm|notification) ;; *) printf 'Usage: %s identity|crm|notification <archive.dump.age>\n' "$0" >&2; exit 2 ;; esac
prefix="$(printf '%s' "$service" | tr '[:lower:]' '[:upper:]')"
restore_url_var="${prefix}_RESTORE_VERIFY_DATABASE_URL"; restore_db_var="${prefix}_RESTORE_VERIFY_EXPECTED_DB_NAME"
prod_db_var="${prefix}_PRODUCTION_DB_NAME"; identity_var="${prefix}_BACKUP_AGE_IDENTITY"
restore_url="${!restore_url_var:-}"; restore_db="${!restore_db_var:-}"
production_db="${!prod_db_var:-}"; age_identity="${!identity_var:-}"
: "${backup_file:?Encrypted archive path is required}"; : "${restore_url:?$restore_url_var is required}"
: "${restore_db:?$restore_db_var is required}"; : "${production_db:?$prod_db_var is required}"
: "${age_identity:?$identity_var is required}"
for tool in psql pg_restore sha256sum awk age; do command -v "$tool" >/dev/null 2>&1 || { printf 'Required command not found: %s\n' "$tool" >&2; exit 127; }; done
if [[ "$restore_url" == *"password="* || "$restore_url" =~ ^[[:alpha:]][[:alnum:]+.-]*://[^/]*:[^/@]*@ ]]; then printf 'Do not embed a database password in the DSN; use a protected PGPASSFILE.\n' >&2; exit 2; fi
[[ -f "$backup_file" && ! -L "$backup_file" && "$backup_file" == *.dump.age ]] || { printf 'A regular encrypted .dump.age archive is required.\n' >&2; exit 2; }
[[ -f "$backup_file.sha256" && ! -L "$backup_file.sha256" ]] || { printf 'Backup checksum sidecar is missing.\n' >&2; exit 2; }
expected="$(tr -d '[:space:]' < "$backup_file.sha256")"; actual="$(sha256sum "$backup_file" | awk '{print $1}')"
[[ "$expected" =~ ^[a-fA-F0-9]{64}$ && "$actual" == "$expected" ]] || { printf 'Backup checksum verification failed.\n' >&2; exit 3; }
[[ "$(head -c 21 -- "$backup_file" 2>/dev/null || true)" == "age-encryption.org/v1" ]] || { printf 'Archive does not have an age encryption header.\n' >&2; exit 4; }
[[ -f "$age_identity" && ! -L "$age_identity" ]] || { printf 'Protected age private identity is missing or unsafe.\n' >&2; exit 4; }
identity_mode="$(stat -c '%a' "$age_identity")"
identity_permissions=$((8#$identity_mode))
[[ "$(stat -c '%u' "$age_identity")" == "$(id -u)" ]] || { printf 'Age private identity must be owned by the restore process user.\n' >&2; exit 4; }
if (( (identity_permissions & 0400) == 0 || (identity_permissions & 0077) != 0 )); then
  printf 'Age private identity must be owner-readable and inaccessible to group/other users.\n' >&2
  exit 4
fi
dsn_host=""
if [[ "$restore_url" =~ ^postgres(ql)?://([^/@?]+@)?(\[[^]]+\]|[^:/?]+) ]]; then
  dsn_host="${BASH_REMATCH[3]}"; dsn_host="${dsn_host#[}"; dsn_host="${dsn_host%]}"
elif [[ "$restore_url" =~ (^|[[:space:]])host=([^[:space:]]+) ]]; then dsn_host="${BASH_REMATCH[2]}"; else dsn_host="localhost"; fi
for host in ${dsn_host//,/ }; do
  case "$host" in localhost|127.0.0.1|::1) ;; *)
    [[ "$restore_url" == *"sslmode=verify-full"* ]] || { printf 'Remote restore target requires sslmode=verify-full.\n' >&2; exit 4; } ;;
  esac
done
actual_db="$(psql "$restore_url" -X -A -t -q -c 'SELECT current_database()')"
[[ "$actual_db" == "$restore_db" ]] || { printf 'Restore target does not match expected database.\n' >&2; exit 5; }
[[ "$actual_db" != "$production_db" ]] || { printf 'Refusing to restore into production database.\n' >&2; exit 6; }
objects="$(psql "$restore_url" -X -A -t -q -c "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg_toast%' AND c.relkind IN ('r','p','v','m','S','f')")"
[[ "$objects" == "0" ]] || { printf 'Restore target is not empty.\n' >&2; exit 7; }
umask 077; tmp_dump="$(mktemp "${TMPDIR:-/tmp}/tloomberg-$service-restore.XXXXXX.dump")"
cleanup() { rm -f -- "$tmp_dump"; }; trap cleanup EXIT
age --decrypt --identity "$age_identity" --output "$tmp_dump" "$backup_file"
pg_restore --list "$tmp_dump" >/dev/null
pg_restore --exit-on-error --single-transaction --no-owner --no-acl --dbname="$restore_url" "$tmp_dump"
case "$service" in
 identity) required="users sessions roles permissions role_permissions user_roles user_admin_mfa legal_acceptances notification_outbox admin_audit_logs" ;;
 crm) required="crm_customers crm_interactions crm_followups crm_audit_log crm_support_tickets crm_support_messages crm_support_faq_articles" ;;
 notification) required="notification_preferences notifications notification_deliveries notification_idempotency notification_audit_log" ;;
esac
sql_array=""
for table in $required; do sql_array="${sql_array:+$sql_array,}'$table'"; done
tables_ok="$(psql "$restore_url" -X -A -t -q -c "SELECT bool_and(to_regclass('public.' || name) IS NOT NULL) FROM unnest(ARRAY[$sql_array]::text[]) AS required(name)")"
[[ "$tables_ok" == "t" ]] || { printf 'Restore completed but required %s tables are missing.\n' "$service" >&2; exit 8; }
printf 'Restore verification passed: service=%s database=%s\n' "$service" "$actual_db"
