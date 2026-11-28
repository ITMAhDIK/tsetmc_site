"""Shared CRM authorization and audit primitives."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException


def _mfa(principal: dict) -> None:
    verified = principal.get("mfa_verified_at")
    if not principal.get("mfa_enabled") or not verified:
        raise HTTPException(403, detail="recent MFA verification required")
    try:
        stamp = (
            datetime.fromisoformat(verified.replace("Z", "+00:00"))
            if isinstance(verified, str) else verified
        )
        now = datetime.now(timezone.utc)
        if stamp.tzinfo is None:
            raise ValueError()
        age = now - stamp.astimezone(timezone.utc)
        if age > timedelta(minutes=15) or age < timedelta(seconds=-120):
            raise ValueError()
    except (TypeError, ValueError, OverflowError):
        raise HTTPException(403, detail="recent MFA verification required") from None


def _permission(principal: dict, code: str) -> None:
    permissions = principal.get("permissions")
    if not isinstance(permissions, list) or code not in permissions:
        raise HTTPException(403, detail="CRM permission required")
    _mfa(principal)


def _audit(conn, actor, action, kind, target, metadata=None) -> None:
    conn.execute(
        """INSERT INTO crm_audit_log
           (actor_user_id,action,target_type,target_id,metadata)
           VALUES(%s,%s,%s,%s,%s::jsonb)""",
        (actor, action, kind, str(target),
         json.dumps(metadata or {}, separators=(",", ":"))),
    )
