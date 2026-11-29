#!/usr/bin/env python3
"""Fail-closed evidence gate for the Tloomberg SaaS production Compose stack."""
from __future__ import annotations

import json
import os
import re
import sys
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REQUIRED_GATES = (
    "public_dns_and_tls",
    "hosting_firewall_and_network",
    "postgresql_service_databases_and_roles",
    "production_secrets_and_rotation",
    "sms_provider_sandbox_and_delivery",
    "payment_provider_sandbox_and_callbacks",
    "bank_payout_sandbox_and_reconciliation",
    "web_application_firewall_and_origin_lockdown",
    "distributed_rate_limit_redis_acl_and_replica_tests",
    "independent_penetration_test",
    "monitoring_alert_delivery_and_oncall",
    "encrypted_offsite_backup_and_restore",
    "staging_load_soak_and_disaster_recovery",
    "privacy_and_legal_review",
)
PLACEHOLDER = re.compile(r"(replace[-_ ]?me|replace[-_ ]?with|todo|tbd|example\.com|pending|not[-_ ]?set)", re.I)


class ReleaseGateError(ValueError):
    """The production release evidence is incomplete, stale, or malformed."""


@dataclass(frozen=True)
class GateEvidence:
    name: str
    owner: str
    evidence_ref: str
    verified_at: datetime
    expires_at: datetime


def _timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ReleaseGateError(f"{field} must be an ISO-8601 UTC timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReleaseGateError(f"{field} must be an ISO-8601 UTC timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ReleaseGateError(f"{field} must include a UTC timezone")
    if parsed.utcoffset().total_seconds() != 0:
        raise ReleaseGateError(f"{field} must be recorded in UTC")
    return parsed.astimezone(timezone.utc)


def validate_evidence(document: Any, *, now: datetime | None = None) -> tuple[GateEvidence, ...]:
    """Validate explicit, owned, time-bounded evidence for every public release gate."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ReleaseGateError("validation clock must be timezone-aware")
    current = current.astimezone(timezone.utc)
    if not isinstance(document, dict) or document.get("version") != 1:
        raise ReleaseGateError("evidence document must be an object with version=1")
    gates = document.get("gates")
    if not isinstance(gates, dict):
        raise ReleaseGateError("evidence document must contain a gates object")

    problems: list[str] = []
    accepted: list[GateEvidence] = []
    for name in REQUIRED_GATES:
        item = gates.get(name)
        if not isinstance(item, dict):
            problems.append(f"{name}: missing evidence record")
            continue
        status = item.get("status")
        owner = item.get("owner")
        reference = item.get("evidence_ref")
        if status != "verified":
            problems.append(f"{name}: status is not verified")
            continue
        if not isinstance(owner, str) or not owner.strip() or PLACEHOLDER.search(owner):
            problems.append(f"{name}: accountable owner is missing or a placeholder")
            continue
        if not isinstance(reference, str) or not reference.strip() or PLACEHOLDER.search(reference):
            problems.append(f"{name}: evidence reference is missing or a placeholder")
            continue
        try:
            verified_at = _timestamp(item.get("verified_at"), f"{name}.verified_at")
            expires_at = _timestamp(item.get("expires_at"), f"{name}.expires_at")
        except ReleaseGateError as exc:
            problems.append(str(exc))
            continue
        if verified_at > current.replace(microsecond=0):
            problems.append(f"{name}: verification timestamp is in the future")
            continue
        if expires_at <= current:
            problems.append(f"{name}: evidence has expired")
            continue
        if expires_at <= verified_at:
            problems.append(f"{name}: expiry must be later than verification")
            continue
        accepted.append(GateEvidence(name, owner.strip(), reference.strip(), verified_at, expires_at))

    if problems:
        raise ReleaseGateError("production release blocked:\n- " + "\n- ".join(problems))
    return tuple(accepted)


def _read_evidence_file(path: Path) -> Any:
    try:
        metadata = path.lstat()
    except OSError as exc:
        raise ReleaseGateError("release evidence file cannot be read") from exc
    if not stat.S_ISREG(metadata.st_mode):
        raise ReleaseGateError("release evidence must be a regular, non-symlink file")
    permissions = metadata.st_mode & 0o777
    if metadata.st_uid != os.geteuid() or not permissions & 0o400 or permissions & 0o037:
        raise ReleaseGateError(
            "release evidence must be owned by the container user, owner-readable, not group-writable/executable, and not world-accessible"
        )
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ReleaseGateError("release evidence file is not readable valid JSON") from exc


def main() -> int:
    path_value = os.getenv("SAAS_RELEASE_EVIDENCE_FILE", "").strip()
    if not path_value:
        print("Production release blocked: SAAS_RELEASE_EVIDENCE_FILE is required", file=sys.stderr)
        return 2
    path = Path(path_value)
    try:
        document = _read_evidence_file(path)
        accepted = validate_evidence(document)
    except (OSError, json.JSONDecodeError, ReleaseGateError) as exc:
        print(f"Production release blocked: {exc}", file=sys.stderr)
        return 2
    print(f"Production release evidence verified: {len(accepted)}/{len(REQUIRED_GATES)} gates.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
