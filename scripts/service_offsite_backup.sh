#!/usr/bin/env bash
# Upload and read back an encrypted Identity/CRM/Notification archive to an immutable off-host remote.
set -Eeuo pipefail
service="${1:-}"; backup_file="${2:-}"
case "$service" in identity|crm|notification) ;; *) printf 'Usage: %s identity|crm|notification <archive.dump.age>\n' "$0" >&2; exit 2 ;; esac
prefix="$(printf '%s' "$service" | tr '[:lower:]' '[:upper:]')"; remote_var="${prefix}_BACKUP_REMOTE"; remote="${!remote_var:-}"
: "${remote:?$remote_var is required}"; : "${backup_file:?Encrypted backup file argument is required}"
command -v rclone >/dev/null 2>&1 || { printf 'Required command not found: rclone\n' >&2; exit 127; }
command -v sha256sum >/dev/null 2>&1 || { printf 'Required command not found: sha256sum\n' >&2; exit 127; }
case "$remote" in *:*) ;; *) printf 'Remote must be an rclone remote, not a local path.\n' >&2; exit 2 ;; esac
case "$remote" in *'..'*|*'?'*|*'#'*|*' '*) printf 'Remote path contains disallowed characters.\n' >&2; exit 2 ;; esac
[[ -f "$backup_file" && ! -L "$backup_file" && "$backup_file" == *.dump.age ]] || { printf 'A regular encrypted .dump.age archive is required.\n' >&2; exit 2; }
[[ -f "$backup_file.sha256" && ! -L "$backup_file.sha256" ]] || { printf 'Backup checksum sidecar missing.\n' >&2; exit 2; }
[[ "$(head -c 21 -- "$backup_file" 2>/dev/null || true)" == "age-encryption.org/v1" ]] || { printf 'Archive is not age-encrypted.\n' >&2; exit 2; }
expected="$(tr -d '[:space:]' < "$backup_file.sha256")"; actual="$(sha256sum "$backup_file" | awk '{print $1}')"
[[ "$expected" =~ ^[a-fA-F0-9]{64}$ && "$actual" == "$expected" ]] || { printf 'Local checksum verification failed.\n' >&2; exit 3; }
remote_archive="${remote%/}/$(basename -- "$backup_file")"; remote_checksum="$remote_archive.sha256"
rclone copyto --immutable --checksum --retries 3 --low-level-retries 10 "$backup_file" "$remote_archive"
rclone copyto --immutable --checksum --retries 3 --low-level-retries 10 "$backup_file.sha256" "$remote_checksum"
rclone lsf "$remote_archive" >/dev/null; rclone lsf "$remote_checksum" >/dev/null
remote_actual="$(rclone cat "$remote_archive" | sha256sum | awk '{print $1}')"
remote_sidecar="$(rclone cat "$remote_checksum" | tr -d '[:space:]')"
[[ "$remote_actual" == "$expected" && "$remote_sidecar" == "$expected" ]] || { printf 'Off-host read-back verification failed.\n' >&2; exit 4; }
printf 'Off-host encrypted %s backup uploaded and verified: %s\n' "$service" "$remote_archive"
