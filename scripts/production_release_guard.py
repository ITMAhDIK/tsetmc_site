"""Shared fail-closed guard for remote production migration connections.

Local disposable databases require an explicit MIGRATION_ALLOW_LOCAL_DATABASE
opt-in in development/test/CI. Any non-loopback or production migration
connection must carry the same independently reviewed release evidence that
the production Compose gate validates. This prevents invoking a migration
container or script directly (including Compose --no-deps) from bypassing the
release gate.
"""
from __future__ import annotations

import ipaddress
import os
from pathlib import Path
from psycopg.conninfo import conninfo_to_dict

try:
    from .saas_production_preflight import (
    ReleaseGateError,
    _read_evidence_file,
        validate_evidence,
    )
except ImportError:  # direct execution via python scripts/manage_*_migrations.py
    from saas_production_preflight import (
        ReleaseGateError,
        _read_evidence_file,
        validate_evidence,
    )


def enforce_remote_migration_release_gate(dsn: str, service: str) -> None:
    try:
        params = conninfo_to_dict(dsn)
    except Exception as exc:
        raise RuntimeError(f"{service} migration DSN is invalid") from exc

    hosts = [
        value.strip().lower()
        for value in params.get("host", "localhost").split(",")
        if value.strip()
    ]
    local_hosts = {"localhost", "127.0.0.1", "::1"}
    remote_host = any(host not in local_hosts for host in hosts)

    # libpq permits hostaddr without host; do not let a remote IP hide behind
    # the default host=localhost value.
    # A libpq service file can hide its actual host from conninfo_to_dict.
    # Treat service indirection as remote/unknown and require release evidence.
    if params.get("service") or params.get("servicefile"):
        remote_host = True

    addresses = [value.strip() for value in params.get("hostaddr", "").split(",") if value.strip()]
    for address in addresses:
        try:
            if not ipaddress.ip_address(address).is_loopback:
                remote_host = True
        except ValueError:
            remote_host = True

    environment = os.getenv("APP_ENV", "").strip().lower()
    local_migration_allowed = os.getenv("MIGRATION_ALLOW_LOCAL_DATABASE", "").strip().lower() in {
        "1", "true", "yes",
    }
    if not remote_host and environment in {"development", "test", "ci"}:
        if not local_migration_allowed:
            raise RuntimeError(
                f"{service} migration blocked: set MIGRATION_ALLOW_LOCAL_DATABASE=true only for an explicitly disposable local database"
            )
        return
    if environment not in {"development", "test", "ci", "staging", "production"}:
        raise RuntimeError(
            f"{service} migration blocked: APP_ENV must explicitly be development, test, ci, staging, or production"
        )

    evidence_path = os.getenv("SAAS_RELEASE_EVIDENCE_FILE", "").strip()
    if not evidence_path:
        raise RuntimeError(
            f"{service} remote migration blocked: SAAS_RELEASE_EVIDENCE_FILE is required"
        )
    try:
        evidence = _read_evidence_file(Path(evidence_path))
        accepted = validate_evidence(evidence)
    except (OSError, ValueError, ReleaseGateError) as exc:
        raise RuntimeError(
            f"{service} remote migration blocked by production release evidence: {exc}"
        ) from exc
    if len(accepted) != 14:
        raise RuntimeError(f"{service} remote migration blocked: incomplete release evidence")
