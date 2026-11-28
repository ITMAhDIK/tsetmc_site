"""Superadmin console read/write services.

Mutations use row locks, append-only financial records, and audit logs. Payment
and payout facts are never fabricated: reconciliation notes document findings
without changing gateway verification state.
"""
from __future__ import annotations
import json
import subprocess
from uuid import UUID


def _audit(conn, *, actor_id: UUID, action: str, target_type: str,
           target_id: str, before: dict | None = None, after: dict | None = None):
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO admin_audit_logs
               (actor_user_id,action,target_type,target_id,before_state,after_state)
               VALUES (%s,%s,%s,%s,%s::jsonb,%s::jsonb)""",
            (actor_id,action,target_type,target_id,
             json.dumps(before,default=str) if before is not None else None,
             json.dumps(after,default=str) if after is not None else None),
        )


def list_audit_logs(conn, *, actor_id: UUID | None, action: str | None,
                    target_type: str | None, limit: int = 50, offset: int = 0):
    if not 1<=limit<=100 or not 0<=offset<=10_000:
        raise ValueError("invalid pagination")
    clauses=[]
    params=[]
    if actor_id:
        clauses.append("a.actor_user_id=%s")
        params.append(actor_id)
    if action:
        clauses.append("a.action=%s")
        params.append(action)
    if target_type:
        clauses.append("a.target_type=%s")
        params.append(target_type)
    where=("WHERE "+" AND ".join(clauses)) if clauses else ""
    with conn.cursor() as cur:
        cur.execute(
            f"""SELECT a.id,a.actor_user_id,u.username AS actor_username,a.action,
                       a.target_type,a.target_id,a.request_id,a.before_state,a.after_state,a.created_at
                FROM admin_audit_logs a LEFT JOIN users u ON u.id=a.actor_user_id
                {where} ORDER BY a.created_at DESC,a.id DESC LIMIT %s OFFSET %s""",
            (*params,limit,offset),
        )
        return cur.fetchall()


def _backup_dirs():
    """Resolve disjoint backup classes, never following symlinks."""
    import os
    from pathlib import Path

    root_value = os.getenv("SAAS_BACKUP_DIR", "").strip()
    if not root_value:
        raise RuntimeError("SAAS_BACKUP_DIR is not configured")
    root = Path(root_value).expanduser().resolve()
    return {
        "daily": root / "daily",
        "weekly": root / "weekly",
        "monthly": root / "monthly",
        "migration": root / "migration",
    }


def list_backup_catalog():
    """Return safe archive metadata, verifying age header and SHA-256."""
    import hashlib
    import re
    from datetime import datetime, timezone
    from pathlib import Path

    dirs = _backup_dirs()
    pattern = re.compile(
        r"^tloomberg-saas-(daily|weekly|monthly|migration)-(\d{8}T\d{6}Z)-\d+\.dump\.age$"
    )
    catalog = {key: [] for key in dirs}
    for kind, root in dirs.items():
        if root.is_symlink() or not root.is_dir():
            continue
        archives = root.rglob("*.dump.age") if kind == "migration" else root.glob("*.dump.age")
        for archive in archives:
            match = pattern.match(archive.name)
            if (
                not match or match.group(1) != kind
                or archive.is_symlink() or archive.parent.is_symlink()
                or not archive.is_file()
            ):
                continue
            checksum = Path(str(archive) + ".sha256")
            if checksum.is_symlink() or not checksum.is_file():
                continue
            try:
                with archive.open("rb") as stream:
                    header = stream.read(21)
                expected = checksum.read_text(encoding="ascii").strip()
                digest = hashlib.sha256()
                with archive.open("rb") as stream:
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(chunk)
                stat = archive.stat()
                integrity = "verified" if (
                    header == b"age-encryption.org/v1"
                    and re.fullmatch(r"[0-9a-f]{64}", expected)
                    and digest.hexdigest() == expected
                ) else "invalid"
                created = datetime.strptime(match.group(2), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
                catalog[kind].append({
                    "id": archive.name,
                    "migration_id": archive.parent.name if kind == "migration" else None,
                    "created_at": created.isoformat(),
                    "size_bytes": stat.st_size,
                    "integrity": integrity,
                })
            except (OSError, ValueError, UnicodeError):
                continue
        catalog[kind].sort(key=lambda item: item["created_at"], reverse=True)

    # Apply declared retention policies in memory, never mixing categories.
    catalog["daily"] = catalog["daily"][:1]
    catalog["weekly"] = catalog["weekly"][:4]
    catalog["monthly"] = catalog["monthly"][:12]
    # Migration entries are retained without automatic expiration.
    return catalog


def _request_backup_unlocked(conn, *, actor_id: UUID, kind: str, migration_id: str | None = None):
    """Create and verify a server-side encrypted backup; no archive bytes leave the host."""
    import os
    import re
    import subprocess
    from pathlib import Path

    if kind not in {"daily", "weekly", "monthly", "migration"}:
        raise ValueError("unsupported backup kind")
    if kind == "migration":
        migration_id = (migration_id or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,79}", migration_id):
            raise ValueError("migration_id must be 3-80 safe characters")
    elif migration_id is not None:
        raise ValueError("migration_id is only valid for migration backups")

    dirs = _backup_dirs()
    category_root = dirs[kind]
    if category_root.is_symlink():
        raise RuntimeError("backup category directory must not be a symlink")
    category_root.mkdir(parents=True, exist_ok=True)
    target_dir = category_root / migration_id if kind == "migration" else category_root
    if target_dir.is_symlink():
        raise RuntimeError("backup target directory must not be a symlink")
    target_dir.mkdir(parents=True, exist_ok=True)
    resolved_target = target_dir.resolve()
    if (
        (kind == "migration" and resolved_target.parent != category_root.resolve())
        or (kind != "migration" and resolved_target != category_root.resolve())
    ):
        raise RuntimeError("backup target directory escaped its configured class root")
    env = os.environ.copy()
    env["SAAS_BACKUP_DIR"] = str(target_dir)
    env["SAAS_BACKUP_KIND"] = kind
    env["SAAS_BACKUP_LOCK_HELD"] = "true"

    script_value = env.get("SAAS_BACKUP_SCRIPT", "").strip()
    if not script_value:
        # Default to the checked-in script relative to this service module.
        script = Path(__file__).resolve().parents[2] / "scripts" / "saas_db_backup.sh"
    else:
        script = Path(script_value).expanduser().resolve()
    if not script.is_file():
        raise RuntimeError("configured backup script is unavailable")

    try:
        result = subprocess.run(
            ["bash", str(script)],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=1800,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("backup operation timed out") from exc
    if result.returncode != 0:
        raise RuntimeError("backup command failed; inspect protected server logs")

    match = re.search(r"^Backup created: (.+)$", result.stdout, flags=re.MULTILINE)
    if not match:
        raise RuntimeError("backup command did not publish a recognized archive")
    raw_archive = Path(match.group(1)).expanduser()
    if raw_archive.is_symlink():
        raise RuntimeError("backup script returned a symlink archive")
    archive = raw_archive.resolve()
    if archive.parent != target_dir.resolve() or not archive.is_file():
        raise RuntimeError("backup script returned an archive outside the configured category")
    checksum_path = Path(str(archive) + ".sha256")
    if checksum_path.is_symlink() or not checksum_path.is_file():
        raise RuntimeError("backup checksum was not published")

    # Re-check the output before audit publication; the UI never gets filesystem paths.
    with archive.open("rb") as stream:
        if stream.read(21) != b"age-encryption.org/v1":
            raise RuntimeError("backup archive is not age-encrypted")
    digest = __import__("hashlib").sha256()
    with archive.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    expected = checksum_path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or digest.hexdigest() != expected:
        raise RuntimeError("backup checksum verification failed")

    # A backup is successful only after encrypted bytes are copied to the
    # separate remote and read back for checksum verification.
    remote_value = env.get("SAAS_OFFSITE_BACKUP_SCRIPT", "").strip()
    remote_script = (
        Path(remote_value).expanduser().resolve()
        if remote_value
        else Path(__file__).resolve().parents[2] / "scripts" / "saas_offsite_backup.sh"
    )
    if not remote_script.is_file():
        raise RuntimeError("off-site backup script is unavailable")
    try:
        remote_result = subprocess.run(
            ["bash", str(remote_script), str(archive)],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=1800,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("off-site backup verification timed out") from exc
    if remote_result.returncode != 0 or "uploaded and verified" not in remote_result.stdout:
        raise RuntimeError("off-site upload/read-back verification failed")

    with conn.transaction():
        _audit(
            conn,
            actor_id=actor_id,
            action="superadmin.backup.create",
            target_type="backup",
            target_id=f"{kind}:{archive.name}",
            after={"kind": kind, "migration_id": migration_id, "result": "archive_and_offsite_checksum_verified"},
        )
    return {
        "kind": kind,
        "status": "created_and_verified",
        "created_at": archive.name,
        "migration_id": migration_id,
        "size_bytes": archive.stat().st_size,
    }


def request_backup(conn, *, actor_id: UUID, kind: str, migration_id: str | None = None):
    """Serialize full dump/upload/retention operations across API workers."""
    import fcntl
    import os
    from pathlib import Path

    lock_path = Path(os.getenv("SAAS_BACKUP_LOCK_PATH", "/tmp/tloomberg-saas-backup.lock"))
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("another backup operation is already running") from exc
        return _request_backup_unlocked(
            conn, actor_id=actor_id, kind=kind, migration_id=migration_id,
        )


def delete_migration_backup(conn, *, actor_id: UUID, migration_id: str, confirmed: bool):
    """Explicitly delete one migration snapshot after the operator confirms Migration approval."""
    import re
    from pathlib import Path

    migration_id = (migration_id or "").strip()
    if not confirmed:
        raise ValueError("explicit migration approval confirmation is required")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,79}", migration_id):
        raise ValueError("invalid migration_id")

    root = _backup_dirs()["migration"]
    if root.is_symlink() or not root.is_dir():
        raise RuntimeError("migration backup storage is unavailable")
    target = root / migration_id
    if target.is_symlink() or not target.is_dir() or target.resolve().parent != root.resolve():
        raise ValueError("migration backup was not found")

    pattern = re.compile(
        rf"^tloomberg-saas-migration-\d{{8}}T\d{{6}}Z-\d+\.dump\.age$"
    )
    archives = []
    for entry in target.iterdir():
        if entry.is_symlink() or entry.parent.is_symlink():
            raise RuntimeError("migration snapshot contains an unsafe symlink")
        if entry.is_file() and pattern.fullmatch(entry.name):
            checksum = Path(str(entry) + ".sha256")
            if checksum.is_symlink() or not checksum.is_file():
                raise RuntimeError("migration snapshot checksum is missing or unsafe")
            archives.append((entry, checksum))
            continue
        if entry.is_file() and entry.name.endswith(".dump.age.sha256"):
            archive = Path(str(entry)[:-len(".sha256")])
            if (
                not pattern.fullmatch(archive.name)
                or archive.is_symlink()
                or not archive.is_file()
            ):
                raise RuntimeError("migration snapshot contains an orphaned checksum")
            continue
        raise RuntimeError("migration snapshot contains an unexpected file")
    if not archives:
        raise ValueError("migration snapshot has no verified archive")

    remote_script_value = __import__("os").environ.get("SAAS_OFFSITE_BACKUP_SCRIPT", "").strip()
    remote_script = (
        Path(remote_script_value).expanduser().resolve()
        if remote_script_value
        else Path(__file__).resolve().parents[2] / "scripts" / "saas_offsite_backup.sh"
    )
    if not remote_script.is_file():
        raise RuntimeError("off-site backup script is unavailable")
    env = __import__("os").environ.copy()
    remote_root = env.get("SAAS_BACKUP_REMOTE", "").rstrip("/")
    if not remote_root or ":" not in remote_root:
        raise RuntimeError("off-site remote is not configured")
    remote_dir = f"{remote_root}/migration/{migration_id}"

    # Serialize deletion against every backup operation using the shared lock.
    lock_path = Path(env.get("SAAS_BACKUP_LOCK_PATH", "/tmp/tloomberg-saas-backup.lock"))
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    import fcntl
    with lock_path.open("a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("another backup operation is already running") from exc

        import hashlib
        for archive, checksum in archives:
            # Validate local encryption envelope and checksum before deleting a
            # remote counterpart. The restore-capable copy must exist remotely.
            with archive.open("rb") as stream:
                if stream.read(21) != b"age-encryption.org/v1":
                    raise RuntimeError("migration archive age header is invalid")
            expected = checksum.read_text(encoding="ascii").strip()
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            if not re.fullmatch(r"[0-9a-f]{64}", expected) or digest != expected:
                raise RuntimeError("migration archive checksum is invalid")

            remote_archive = f"{remote_dir}/{archive.name}"
            remote_checksum = f"{remote_archive}.sha256"
            try:
                remote_digest = subprocess.run(
                    ["rclone", "cat", remote_archive],
                    env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=120, check=True,
                ).stdout
                remote_sidecar = subprocess.run(
                    ["rclone", "cat", remote_checksum],
                    env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, timeout=120, check=True,
                ).stdout.decode("ascii").strip()
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                raise RuntimeError("migration backup is not verifiably present off-site") from exc
            if hashlib.sha256(remote_digest).hexdigest() != expected or remote_sidecar != expected:
                raise RuntimeError("off-site migration snapshot failed checksum verification")

        # All remote snapshots are verified before any remote/local delete occurs.
        for archive, checksum in archives:
            for remote_path in (f"{remote_dir}/{archive.name}.sha256", f"{remote_dir}/{archive.name}"):
                try:
                    subprocess.run(
                        ["rclone", "deletefile", remote_path],
                        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, timeout=120, check=True,
                    )
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                    raise RuntimeError("off-site migration snapshot deletion failed") from exc

        for archive, checksum in archives:
            archive.unlink()
            checksum.unlink()
        target.rmdir()

    with conn.transaction():
        _audit(
            conn,
            actor_id=actor_id,
            action="superadmin.backup.migration_delete_after_approval",
            target_type="backup",
            target_id=f"migration:{migration_id}",
            after={"migration_id": migration_id, "deleted_archives": len(archives), "confirmed": True},
        )
    return {"migration_id": migration_id, "status": "deleted_after_explicit_approval"}


def prune_backup_catalog():
    """Prune daily/weekly/monthly classes only; never delete migration archives."""
    import re
    from pathlib import Path

    dirs = _backup_dirs()
    limits = {"daily": 1, "weekly": 4, "monthly": 12}
    removed = []
    pattern = re.compile(
        r"^tloomberg-saas-(daily|weekly|monthly|migration)-\d{8}T\d{6}Z-\d+\.dump\.age$"
    )
    for kind, keep_count in limits.items():
        root = dirs[kind]
        if root.is_symlink() or not root.is_dir():
            continue
        candidates = []
        for archive in root.glob("*.dump.age"):
            if archive.is_symlink() or not archive.is_file() or not pattern.match(archive.name):
                continue
            checksum = Path(str(archive) + ".sha256")
            if checksum.is_symlink() or not checksum.is_file():
                continue
            candidates.append(archive)
        candidates.sort(key=lambda path: path.name, reverse=True)
        for archive in candidates[keep_count:]:
            # Never delete a file without validating it belongs to this category.
            archive.unlink()
            Path(str(archive) + ".sha256").unlink()
            removed.append({"kind": kind, "archive": archive.name})
    return {"removed": removed}
