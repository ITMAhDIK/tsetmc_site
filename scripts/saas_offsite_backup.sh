#!/usr/bin/env bash
# Publish one encrypted SaaS backup to an immutable off-host remote.
# Retention is scoped to one backup class and runs only after read-back verification.
set -Eeuo pipefail

: "${SAAS_BACKUP_REMOTE:?Set SAAS_BACKUP_REMOTE to an approved off-host rclone destination}"
: "${SAAS_BACKUP_DIR:?Set SAAS_BACKUP_DIR to the private local backup directory}"

# systemd invokes this entry point directly; the API holds the same lock around
# both subprocesses and sets SAAS_BACKUP_LOCK_HELD=true to avoid re-locking.
if [[ "${SAAS_BACKUP_LOCK_HELD:-false}" != "true" ]]; then
  command -v flock >/dev/null 2>&1 || { printf 'Required command not found: flock\n' >&2; exit 127; }
  lock_path="${SAAS_BACKUP_LOCK_PATH:-${SAAS_BACKUP_DIR%/}/.backup.lock}"
  mkdir -p -- "$(dirname -- "$lock_path")"
  export SAAS_BACKUP_LOCK_HELD=true
  exec flock --nonblock "$lock_path" bash "$0" "$@"
fi
command -v rclone >/dev/null 2>&1 || { printf 'Required command not found: rclone\n' >&2; exit 127; }
command -v sha256sum >/dev/null 2>&1 || { printf 'Required command not found: sha256sum\n' >&2; exit 127; }

case "$SAAS_BACKUP_REMOTE" in
  *:*) ;;
  *) printf 'SAAS_BACKUP_REMOTE must name an rclone remote, not a local path.\n' >&2; exit 2 ;;
esac
case "$SAAS_BACKUP_REMOTE" in
  *'..'*|*'?'*|*'#'*|*' '*)
    printf 'SAAS_BACKUP_REMOTE contains a disallowed path character.\n' >&2
    exit 2
    ;;
esac

backup_kind="${SAAS_BACKUP_KIND:-daily}"
case "$backup_kind" in daily|weekly|monthly|migration) ;;
  *) printf 'Invalid backup class.\n' >&2; exit 2 ;;
esac

backup_file="${1:-}"
if [[ -z "$backup_file" ]]; then
  class_dir="${SAAS_BACKUP_DIR%/}/$backup_kind"
  mkdir -p -- "$class_dir"
  export SAAS_BACKUP_DIR="$class_dir"
  export SAAS_BACKUP_KIND="$backup_kind"
  backup_output="$(bash "$(dirname -- "${BASH_SOURCE[0]}")/saas_db_backup.sh")"
  backup_file="$(printf '%s\n' "$backup_output" | sed -n 's/^Backup created: //p' | tail -n 1)"
fi

if [[ -z "$backup_file" || "$backup_file" != *.dump.age || ! -f "$backup_file" || -L "$backup_file" ]]; then
  printf 'A regular age-encrypted *.dump.age backup file is required.\n' >&2
  exit 2
fi
backup_name="$(basename -- "$backup_file")"
if [[ ! "$backup_name" =~ ^tloomberg-saas-(daily|weekly|monthly|migration)-([0-9]{8}T[0-9]{6}Z)-[0-9]+\.dump\.age$ ]]; then
  printf 'Backup filename does not match the approved category/time format.\n' >&2
  exit 2
fi
backup_kind="${BASH_REMATCH[1]}"
case "$backup_kind" in daily|weekly|monthly|migration) ;; *) exit 2 ;; esac

migration_id=""
if [[ "$backup_kind" == "migration" ]]; then
  migration_id="$(basename -- "$(dirname -- "$backup_file")")"
  if [[ ! "$migration_id" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{2,79}$ ]]; then
    printf 'Migration backup directory must carry its validated migration ID.\n' >&2
    exit 2
  fi
fi

checksum_file="$backup_file.sha256"
if [[ ! -f "$checksum_file" || -L "$checksum_file" || ! -s "$backup_file" ]]; then
  printf 'Backup archive or SHA-256 sidecar is missing/invalid.\n' >&2
  exit 2
fi

header="$(head -c 21 -- "$backup_file" 2>/dev/null || true)"
if [[ "$header" != "age-encryption.org/v1" ]]; then
  printf 'Refusing to upload an archive without an age encryption header.\n' >&2
  exit 2
fi
expected="$(tr -d '[:space:]' < "$checksum_file")"
actual="$(sha256sum -- "$backup_file" | awk '{print $1}')"
if [[ ! "$expected" =~ ^[a-fA-F0-9]{64}$ || "$actual" != "$expected" ]]; then
  printf 'Local backup SHA-256 verification failed.\n' >&2
  exit 3
fi

remote_dir="${SAAS_BACKUP_REMOTE%/}/$backup_kind"
if [[ "$backup_kind" == "migration" ]]; then
  remote_dir="$remote_dir/$migration_id"
fi
remote_archive="$remote_dir/$backup_name"
remote_checksum="$remote_archive.sha256"

# Never overwrite an existing off-host archive.
rclone copyto --immutable --checksum --retries 3 --low-level-retries 10 \
  "$backup_file" "$remote_archive"
rclone copyto --immutable --checksum --retries 3 --low-level-retries 10 \
  "$checksum_file" "$remote_checksum"
rclone lsf "$remote_archive" >/dev/null
rclone lsf "$remote_checksum" >/dev/null

# Verify the bytes read back from the separate server, not only object metadata.
remote_actual="$(rclone cat "$remote_archive" | sha256sum | awk '{print $1}')"
remote_sidecar="$(rclone cat "$remote_checksum" | tr -d '[:space:]')"
if [[ "$remote_actual" != "$expected" || "$remote_sidecar" != "$expected" ]]; then
  printf 'Off-host backup content verification failed.\n' >&2
  exit 4
fi

# Only after verified read-back, prune this one class. Migration snapshots have
# no automatic retention and are never included in any pruning loop.
case "$backup_kind" in
  daily) keep=1 ;;
  weekly) keep=4 ;;
  monthly) keep=12 ;;
  migration) keep=0 ;;
esac

if [[ "$backup_kind" != "migration" ]]; then
  # Pin the just-verified backup at index 0, independent of clock/PID ordering.
  local_dir="$(cd -- "$(dirname -- "$backup_file")" && pwd -P)"
  mapfile -t local_listed < <(
    find "$local_dir" -maxdepth 1 -type f -name "tloomberg-saas-$backup_kind-*.dump.age" -printf '%f\\n' | sort -r
  )
  local_archives=("$backup_name")
  for old in "${local_listed[@]}"; do
    [[ "$old" == "$backup_name" ]] || local_archives+=("$old")
  done
  for ((i=keep; i<${#local_archives[@]}; i++)); do
    old="${local_archives[$i]}"
    [[ -f "$local_dir/$old" && ! -L "$local_dir/$old" ]] && rm -f -- "$local_dir/$old"
    [[ -f "$local_dir/$old.sha256" && ! -L "$local_dir/$old.sha256" ]] && rm -f -- "$local_dir/$old.sha256"
  done

  # Remote deletion may be deferred by provider object-lock. In that case an
  # extra old archive is safer than a failed/new backup being lost.
  mapfile -t remote_listed < <(
    rclone lsf "$remote_dir" 2>/dev/null | grep -E "^tloomberg-saas-$backup_kind-[0-9]{8}T[0-9]{6}Z-[0-9]+\\.dump\\.age$" | sort -r || true
  )
  remote_archives=("$backup_name")
  for old in "${remote_listed[@]}"; do
    [[ "$old" == "$backup_name" ]] || remote_archives+=("$old")
  done
  for ((i=keep; i<${#remote_archives[@]}; i++)); do
    old="${remote_archives[$i]}"
    if ! rclone deletefile "$remote_dir/$old" >/dev/null 2>&1; then
      printf 'Retention deferred for remote archive: %s\\n' "$old" >&2
      continue
    fi
    rclone deletefile "$remote_dir/$old.sha256" >/dev/null 2>&1 || true
  done

fi

printf 'Off-host encrypted backup uploaded and verified: %s\n' "$remote_archive"
printf 'Off-host checksum uploaded: %s\n' "$remote_checksum"
printf 'Retention class applied: %s\n' "$backup_kind"
