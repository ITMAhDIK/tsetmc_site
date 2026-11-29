"""Session introspection against Identity; CRM never reads Identity tables."""
from __future__ import annotations
import json,os
from datetime import datetime
from urllib.request import Request
from shared_security.internal_http import validate_internal_service_base_url, service_urlopen

def urlopen(request, timeout=3):
    return service_urlopen(request, timeout=timeout)
from urllib.error import HTTPError,URLError
from uuid import UUID
from datetime import datetime, timezone
from fastapi import Depends,HTTPException,Request as FastAPIRequest
from crm_service.db import get_conn
from fastapi.security import HTTPAuthorizationCredentials,HTTPBearer
COOKIE_NAME="tloomberg_session"
bearer=HTTPBearer(auto_error=False)
def _introspect(token):
    try:\n        base=validate_internal_service_base_url(os.getenv("IDENTITY_SERVICE_URL",""))\n    except ValueError:\n        raise RuntimeError("Identity unavailable") from None\n    secret=os.getenv("IDENTITY_SERVICE_TOKEN","").strip()
    if len(secret)<32: raise RuntimeError("Identity unavailable")
    req=Request(base+"/internal/introspect",data=json.dumps({"token":token}).encode(),headers={"Content-Type":"application/json","X-Identity-Service-Token":secret},method="POST")
    try:
        with urlopen(req,timeout=3) as response: raw=response.read(65537)
    except HTTPError as exc:
        if exc.code>=500 or exc.code in {403,404,408,429}: raise RuntimeError("Identity unavailable") from None
        raise PermissionError("Invalid session") from None
    except (URLError,TimeoutError,OSError): raise RuntimeError("Identity unavailable") from None
    if len(raw)>65536: raise RuntimeError("Identity response too large")
    try:
        principal=json.loads(raw)["principal"]; user=principal["user"]
        if user.get("status")!="active": raise ValueError()
        roles=principal["roles"]; permissions=principal["permissions"]
        if not isinstance(roles,list) or not isinstance(permissions,list): raise ValueError()
        user_id=UUID(str(user["id"]))
        created_at=user.get("created_at")
        if isinstance(created_at,str):
            created_at=datetime.fromisoformat(created_at.replace("Z","+00:00"))
        if not isinstance(created_at,datetime) or created_at.tzinfo is None:
            raise ValueError()
        return {
            "id":user_id,
            "roles":roles,
            "permissions":permissions,
            "mfa_enabled":principal["mfa_enabled"],
            "mfa_verified_at":principal.get("mfa_verified_at"),
            "username":str(user.get("username") or f"user_{user_id.hex[:12]}"),
            "display_name":str(user.get("display_name") or ""),
            "account_status":user["status"],
            "phone_verified":bool(user.get("phone_verified_at")),
            "email_verified":bool(user.get("email_verified_at")),
            "created_at":created_at,
        }
    except (KeyError,TypeError,ValueError): raise RuntimeError("Invalid Identity response") from None
def current_user(
    request:FastAPIRequest,
    credentials:HTTPAuthorizationCredentials|None=Depends(bearer),
    conn=Depends(get_conn),
):
    token=credentials.credentials if credentials else request.cookies.get(COOKIE_NAME)
    if not token: raise HTTPException(401,detail="authentication required")
    try:
        principal=_introspect(token)
    except PermissionError:
        raise HTTPException(401,detail="invalid session") from None
    except RuntimeError:
        raise HTTPException(503,detail="Identity service unavailable") from None

    # Project only non-secret Identity-owned attributes into CRM. No shared
    # foreign keys, passwords, tokens or direct Identity database reads.
    with conn.transaction():
        conn.execute(
            """INSERT INTO crm_customers
               (user_id,username,display_name,account_status,phone_verified,
                email_verified,created_at,projected_at)
               VALUES(%s,%s,%s,%s,%s,%s,%s,now())
               ON CONFLICT(user_id) DO UPDATE SET
                 username=EXCLUDED.username,
                 display_name=EXCLUDED.display_name,
                 account_status=EXCLUDED.account_status,
                 phone_verified=EXCLUDED.phone_verified,
                 email_verified=EXCLUDED.email_verified,
                 projected_at=now()""",
            (
                principal["id"],principal["username"],principal["display_name"],
                principal["account_status"],principal["phone_verified"],
                principal["email_verified"],principal["created_at"],
            ),
        )
    return principal


def user_has_staff_role(user_id: UUID) -> bool:
    """Ask Identity whether a UUID is an active support/admin assignee."""
    try:
        base=validate_internal_service_base_url(os.getenv("IDENTITY_SERVICE_URL",""))
    except ValueError:
        raise RuntimeError("Identity unavailable") from None
    secret=os.getenv("IDENTITY_SERVICE_TOKEN","").strip()
    if len(secret)<32:
        raise RuntimeError("Identity unavailable")
    req=Request(
        base+f"/internal/users/{user_id}/authorization",
        headers={"X-Identity-Service-Token":secret},
        method="GET",
    )
    try:
        with urlopen(req,timeout=3) as response:
            raw=response.read(65537)
    except HTTPError as exc:
        if exc.code==404:
            return False
        raise RuntimeError("Identity unavailable") from None
    except (URLError,TimeoutError,OSError):
        raise RuntimeError("Identity unavailable") from None
    if len(raw)>65536:
        raise RuntimeError("Identity response too large")
    try:
        payload=json.loads(raw)
        roles=payload["roles"]
        if not isinstance(payload["active"],bool) or not isinstance(roles,list):
            raise ValueError()
        return payload["active"] and bool({"support","admin","superadmin"} & set(roles))
    except (KeyError,TypeError,ValueError):
        raise RuntimeError("Invalid Identity role response") from None
