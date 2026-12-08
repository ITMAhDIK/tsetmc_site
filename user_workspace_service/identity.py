"""Fail-closed adapters for Identity and Commerce private contracts."""
from __future__ import annotations

import hmac
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import UUID

from fastapi import HTTPException, Request as FastAPIRequest
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

COOKIE_NAME = "tloomberg_session"
bearer = HTTPBearer(auto_error=False)


def _service_origin(name: str) -> str:
    value = os.getenv(name, "").strip().rstrip("/")
    parsed = urlsplit(value)
    if (not value or parsed.scheme not in {"http", "https"} or not parsed.netloc
            or parsed.path not in {"", "/"} or parsed.query or parsed.fragment
            or parsed.username or parsed.password):
        raise RuntimeError(f"{name} is not configured as a service origin")
    return value


def _json_request(url: str, *, method: str, body: dict | None, headers: dict[str, str], timeout: float = 3.0) -> dict:
    data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
    request = Request(url, data=data, headers={"Accept": "application/json", **headers}, method=method)
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(256 * 1024 + 1)
            if len(raw) > 256 * 1024:
                raise RuntimeError("upstream response too large")
            payload = json.loads(raw.decode("utf-8"))
    except HTTPError as exc:
        if exc.code == 401:
            raise PermissionError("upstream rejected authentication") from None
        if exc.code == 403:
            raise PermissionError("upstream rejected authorization") from None
        raise RuntimeError("upstream request failed") from None
    except (URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError, ValueError):
        raise RuntimeError("upstream unavailable or invalid response") from None
    if not isinstance(payload, dict):
        raise RuntimeError("upstream response must be an object")
    return payload


def current_user(request: FastAPIRequest, credentials: HTTPAuthorizationCredentials | None = None) -> dict:
    token = credentials.credentials if credentials else request.cookies.get(COOKIE_NAME)
    if not token or len(token) > 256:
        raise HTTPException(status_code=401, detail="authentication required")
    try:
        base = _service_origin("IDENTITY_SERVICE_URL")
        secret = os.getenv("IDENTITY_SERVICE_TOKEN", "").strip()
        if len(secret) < 32:
            raise RuntimeError("Identity service credential is not configured")
        result = _json_request(base + "/internal/introspect", method="POST", body={"token": token},
                               headers={"Content-Type": "application/json", "X-Identity-Service-Token": secret})
        principal = result.get("principal")
        user = principal.get("user") if isinstance(principal, dict) else None
        if not isinstance(user, dict) or user.get("status") != "active":
            raise PermissionError("invalid principal")
        user_id = UUID(str(user.get("id")))
        return {"id": user_id, "session_token": token, "roles": principal.get("roles", []),
                "permissions": principal.get("permissions", [])}
    except PermissionError:
        raise HTTPException(status_code=401, detail="invalid or unauthorized session") from None
    except (RuntimeError, TypeError, ValueError, KeyError):
        raise HTTPException(status_code=503, detail="Identity service is temporarily unavailable") from None


def require_pro(principal: dict) -> dict:
    try:
        base = _service_origin("COMMERCE_SERVICE_URL")
        secret = os.getenv("COMMERCE_SERVICE_TOKEN", "").strip()
        if len(secret) < 32:
            raise RuntimeError("Commerce service credential is not configured")
        result = _json_request(base + f"/internal/users/{principal['id']}/entitlements", method="GET", body=None,
                               headers={"X-Commerce-Service-Token": secret})
        entitlements = result.get("entitlements")
        if not isinstance(entitlements, dict) or entitlements.get("premium_analytics") is not True:
            raise PermissionError("active Pro entitlement required")
        return principal
    except PermissionError:
        raise HTTPException(status_code=403, detail="این قابلیت مخصوص کاربران دارای اشتراک فعال Pro است.") from None
    except (RuntimeError, TypeError, ValueError, KeyError):
        raise HTTPException(status_code=503, detail="سرویس بررسی اشتراک موقتاً در دسترس نیست.") from None
