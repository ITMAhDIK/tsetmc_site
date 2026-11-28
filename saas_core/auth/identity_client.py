"""Private HTTP client and user projection adapter for the Identity Service."""
from __future__ import annotations

import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import UUID
from datetime import datetime
from urllib.parse import urlencode


class IdentityUnavailable(RuntimeError):
    """Identity could not be reached or its response could not be trusted."""


class IdentityUnauthorized(RuntimeError):
    """Identity rejected the user session token."""

class IdentityRequestError(RuntimeError):
    """Identity rejected a validly authenticated internal request."""
    def __init__(self, status_code: int):
        self.status_code = status_code
        super().__init__("Identity request was rejected")


def identity_enabled() -> bool:
    return bool(os.getenv("IDENTITY_SERVICE_URL", "").strip())


def _request(path: str, *, payload: dict | None = None, user_token: str | None = None,
             method: str = "POST", timeout: float = 3.0) -> dict:
    base = os.getenv("IDENTITY_SERVICE_URL", "").strip().rstrip("/")
    service_token = os.getenv("IDENTITY_SERVICE_TOKEN", "").strip()
    if not base or len(service_token) < 32:
        raise IdentityUnavailable("Identity service is not configured")
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "X-Identity-Service-Token": service_token,
    }
    if user_token:
        headers["X-Identity-User-Token"] = user_token
    body = json.dumps(payload or {}, separators=(",", ":")).encode("utf-8")
    request = Request(base + path, data=body if method not in {"GET", "HEAD"} else None,
                      headers=headers, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(256 * 1024)
            value = json.loads(raw.decode("utf-8")) if raw else {}
    except HTTPError as exc:
        if exc.code == 401:
            raise IdentityUnauthorized("Identity rejected the request") from None
        if exc.code in {400, 403, 404, 409, 422, 429}:
            raise IdentityRequestError(exc.code) from None
        raise IdentityUnavailable("Identity returned an error") from None
    except (URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError):
        raise IdentityUnavailable("Identity is temporarily unavailable") from None
    if not isinstance(value, dict):
        raise IdentityUnavailable("Identity returned an invalid response")
    return value


def identity_health() -> dict:
    return _request("/health", method="GET")


def user_summary() -> dict[str, int]:
    """Read aggregate user KPIs from Identity, their authoritative owner."""
    try:
        payload = _request("/internal/users/summary", method="GET")
    except (IdentityUnauthorized, IdentityRequestError, IdentityUnavailable):
        raise IdentityUnavailable("Identity user summary is unavailable") from None
    fields = ("total_users", "active_users", "new_users_30d")
    normalized: dict[str, int] = {}
    for field in fields:
        value = payload.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise IdentityUnavailable("Identity returned invalid user summary values")
        normalized[field] = value
    return normalized

def introspect(token: str) -> dict:
    if not token or len(token) > 256:
        raise IdentityUnauthorized("Authentication required")
    response = _request("/internal/introspect", payload={"token": token})
    principal = response.get("principal")
    if not isinstance(principal, dict) or not isinstance(principal.get("user"), dict):
        raise IdentityUnavailable("Identity returned an invalid principal")
    principal["_identity_token"] = token
    return principal


def user_action(path: str, *, user_token: str, payload: dict | None = None,
                method: str = "POST") -> dict:
    return _request(path, payload=payload, user_token=user_token, method=method)


def _admin_get(path: str, *, user_token: str, params: dict | None = None) -> dict:
    if not user_token:
        raise IdentityUnauthorized("An authenticated Identity session is required")
    query = urlencode({key: value for key, value in (params or {}).items() if value is not None})
    target = f"{path}?{query}" if query else path
    return _request(target, user_token=user_token, method="GET")


def admin_users(*, user_token: str, query: str | None, status: str | None,
                limit: int, offset: int) -> dict:
    payload = _admin_get(
        "/internal/admin/users", user_token=user_token,
        params={"q": query, "status": status, "limit": limit, "offset": offset},
    )
    users, total = payload.get("users"), payload.get("total")
    if not isinstance(users, list) or isinstance(total, bool) or not isinstance(total, int) or total < 0:
        raise IdentityUnavailable("Identity returned an invalid administrative user directory")
    return payload


def admin_user_detail(*, user_token: str, user_id: UUID) -> dict:
    payload = _admin_get("/internal/admin/users/" + str(user_id), user_token=user_token)
    if not isinstance(payload.get("user"), dict):
        raise IdentityUnavailable("Identity returned an invalid administrative user profile")
    return payload


def admin_roles(*, user_token: str) -> dict:
    payload = _admin_get("/internal/admin/roles", user_token=user_token)
    if not isinstance(payload.get("roles"), list):
        raise IdentityUnavailable("Identity returned an invalid role catalogue")
    return payload


def admin_audit_logs(*, user_token: str, actor_id: UUID | None, action: str | None,
                     target_type: str | None, limit: int, offset: int) -> dict:
    payload = _admin_get(
        "/internal/admin/audit-logs", user_token=user_token,
        params={"actor_id": actor_id, "action": action, "target_type": target_type,
                "limit": limit, "offset": offset},
    )
    if not isinstance(payload.get("logs"), list):
        raise IdentityUnavailable("Identity returned invalid administrative audit data")
    return payload


def identity_mfa_status(*, user_token: str) -> dict:
    payload = _admin_get("/internal/mfa/status", user_token=user_token)
    if not isinstance(payload.get("enabled"), bool) or not isinstance(payload.get("verified_for_session"), bool):
        raise IdentityUnavailable("Identity returned an invalid MFA status")
    return payload


def identity_mfa_setup(*, user_token: str) -> dict:
    payload = _request("/internal/mfa/setup", user_token=user_token, method="POST")
    for key in ("secret", "otpauth_uri", "issuer"):
        if not isinstance(payload.get(key), str) or not payload[key]:
            raise IdentityUnavailable("Identity returned invalid MFA enrollment data")
    return payload


def identity_mfa_confirm(*, user_token: str, code: str) -> dict:
    payload = _request("/internal/mfa/confirm", payload={"code": code},
                       user_token=user_token, method="POST")
    if payload.get("enabled") is not True or payload.get("verified_for_session") is not True:
        raise IdentityUnavailable("Identity returned an invalid MFA confirmation")
    return payload


def identity_mfa_verify(*, user_token: str, code: str) -> dict:
    payload = _request("/internal/mfa/verify", payload={"code": code},
                       user_token=user_token, method="POST")
    if payload.get("verified") is not True:
        raise IdentityUnavailable("Identity returned an invalid MFA verification")
    return payload


def project_identity_user(conn, principal: dict) -> dict:
    """Synchronize non-secret user facts for SaaS-owned projections and preferences only."""
    user = principal.get("user")
    if not isinstance(user, dict):
        raise IdentityUnavailable("Identity user projection is missing")
    user_id = UUID(str(user["id"]))
    def _timestamp(value):
        if isinstance(value, str):
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        return value
    normalized_user = dict(user)
    for key in ("phone_verified_at", "email_verified_at", "created_at", "updated_at", "last_login_at"):
        normalized_user[key] = _timestamp(normalized_user.get(key))
    principal["user"] = normalized_user
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO users(
                       id,public_id,username,display_name,account_type,status,
                       phone_e164,phone_verified_at,email,email_verified_at,password_hash,
                       created_at,updated_at,last_login_at
                   ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,NULL,%s,%s,%s)
                   ON CONFLICT(id) DO UPDATE SET
                       public_id=EXCLUDED.public_id, username=EXCLUDED.username,
                       display_name=EXCLUDED.display_name, account_type=EXCLUDED.account_type,
                       status=EXCLUDED.status, phone_e164=EXCLUDED.phone_e164,
                       phone_verified_at=EXCLUDED.phone_verified_at, email=EXCLUDED.email,
                       email_verified_at=EXCLUDED.email_verified_at, password_hash=NULL,
                       updated_at=EXCLUDED.updated_at, last_login_at=EXCLUDED.last_login_at""",
                (user_id, user["public_id"], user.get("username"), user.get("display_name"),
                 user.get("account_type", "standard"), user.get("status", "active"),
                 user.get("phone_e164"), _timestamp(user.get("phone_verified_at")), user.get("email"),
                 _timestamp(user.get("email_verified_at")), _timestamp(user.get("created_at")),
                 _timestamp(user.get("updated_at")), _timestamp(user.get("last_login_at"))),
            )
            cur.execute("INSERT INTO user_preferences(user_id) VALUES (%s) ON CONFLICT DO NOTHING", (user_id,))
    # Preserve the legacy flat principal contract while keeping the nested
    # Identity document available to account-projection and audit consumers.
    for key, value in normalized_user.items():
        if key == "id":
            principal[key] = user_id
        else:
            principal.setdefault(key, value)
    principal["id"] = user_id
    principal["mfa_verified_at"] = _timestamp(principal.get("mfa_verified_at"))
    principal["mfa_enabled"] = bool(principal.get("mfa_enabled"))
    return principal


def sync_target_projection(conn, result: dict) -> None:
    target = result.get("principal")
    if isinstance(target, dict):
        project_identity_user(conn, target)
