"""Shared fail-closed guard for remote production migration connections.

Local disposable databases remain usable in CI. Any non-loopback migration
connection must carry the same independently reviewed release evidence that
the production Compose gate validates. This prevents invoking a migration
container or script directly (including Compose --no-deps) from bypassing the
release gate.
"""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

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
    if not any(host not in local_hosts for host in hosts):
        return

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
