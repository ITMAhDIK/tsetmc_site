"""Superadmin-only operational console API."""
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from saas_core.auth.api import current_user, get_conn, require_admin_mfa
from saas_core.auth.authorization import AuthorizationDenied, require_permission
from saas_core.auth.identity_client import (
    identity_enabled, user_action, sync_target_projection, user_summary,
    admin_users, admin_user_detail, admin_roles, admin_audit_logs,
    IdentityUnauthorized, IdentityUnavailable, IdentityRequestError,
)
from .service import (
    list_audit_logs, list_backup_catalog, request_backup, delete_migration_backup,
)

router=APIRouter(prefix="/admin",tags=["superadmin"],dependencies=[Depends(require_admin_mfa)])


def _require(conn, principal, permission):
    user_id = principal["id"]
    if identity_enabled():
        roles = principal.get("roles")
        if not isinstance(roles, list) or not isinstance(principal.get("permissions"), list):
            raise HTTPException(status_code=503, detail="Identity authorization claims are unavailable")
        if "superadmin" not in roles:
            raise HTTPException(status_code=403, detail="Super Admin role required")
    else:
        # Legacy/local development mode still checks the authoritative local
        # role table; a copied permission set alone must never imply root access.
        with conn.cursor() as cur:
            cur.execute(
                """SELECT EXISTS(
                    SELECT 1 FROM user_roles ur
                    JOIN roles r ON r.id=ur.role_id
                    WHERE ur.user_id=%s AND r.code='superadmin'
                ) AS allowed""",
                (user_id,),
            )
            if not cur.fetchone()["allowed"]:
                raise HTTPException(status_code=403, detail="Super Admin role required")
    try:
        require_permission(conn, user_id, "superadmin.console.access", principal=principal)
        require_permission(conn,user_id,permission,principal=principal)
    except AuthorizationDenied:
        raise HTTPException(status_code=403,detail="superadmin permission required")


class UserStatusBody(BaseModel):
    status: str = Field(pattern="^(active|suspended)$")
    reason: str = Field(min_length=3,max_length=500)


class RoleBody(BaseModel):
    grant: bool


@router.get("/dashboard")
def dashboard(user=Depends(current_user),conn=Depends(get_conn)):
    _require(conn, user,"users.read")
    from saas_core.auth.commerce_client import (
        CommerceUnavailable, admin_financial_summary, commerce_enabled,
    )
    if not identity_enabled() or not commerce_enabled():
        raise HTTPException(
            status_code=503,
            detail="Identity and Commerce services must both be configured for the admin dashboard",
        )
    try:
        summary = user_summary()
        summary.update(admin_financial_summary())
    except (IdentityUnavailable, CommerceUnavailable):
        raise HTTPException(
            status_code=503,
            detail="An authoritative admin dashboard service is temporarily unavailable",
        ) from None
    return {"summary": summary}


@router.get("/users")
def users(q:str|None=None,status:str|None=None,
          limit:int=Query(default=50,ge=1,le=100),
          offset:int=Query(default=0,ge=0,le=10_000),
          user=Depends(current_user),conn=Depends(get_conn)):
    _require(conn, user,"users.read")
    if not identity_enabled():
        raise HTTPException(status_code=503, detail="Identity service is not configured")
    try:
        return admin_users(
            user_token=user.get("_identity_token", ""), query=q, status=status,
            limit=limit, offset=offset,
        )
    except IdentityUnauthorized:
        raise HTTPException(status_code=401, detail="Identity rejected the acting session") from None
    except IdentityRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail="Identity rejected the user search") from None
    except IdentityUnavailable:
        raise HTTPException(status_code=503, detail="Identity user directory is temporarily unavailable") from None


@router.get("/users/{user_id}")
def user_detail(user_id:UUID,user=Depends(current_user),conn=Depends(get_conn)):
    _require(conn, user,"users.read")
    if not identity_enabled():
        raise HTTPException(status_code=503, detail="Identity service is not configured")
    try:
        return admin_user_detail(user_token=user.get("_identity_token", ""), user_id=user_id)
    except IdentityUnauthorized:
        raise HTTPException(status_code=401, detail="Identity rejected the acting session") from None
    except IdentityRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail="Identity rejected the user detail request") from None
    except IdentityUnavailable:
        raise HTTPException(status_code=503, detail="Identity user detail is temporarily unavailable") from None


@router.patch("/users/{user_id}/status")
def user_status(user_id:UUID,body:UserStatusBody,user=Depends(current_user),conn=Depends(get_conn)):
    _require(conn, user,"users.manage")
    if not identity_enabled():
        raise HTTPException(status_code=503, detail="Identity service is not configured")
    try:
        result = user_action(
            f"/internal/users/{user_id}/status",
            user_token=user.get("_identity_token", ""),
            payload=body.model_dump(),
        )
        sync_target_projection(conn, result)
        return {"user": result.get("principal", {}).get("user")}
    except IdentityUnauthorized:
        raise HTTPException(status_code=401, detail="Identity rejected the acting session") from None
    except IdentityRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail="Identity rejected the status change") from None
    except IdentityUnavailable:
        raise HTTPException(status_code=503, detail="Identity service is temporarily unavailable") from None


@router.get("/roles")
def roles(user=Depends(current_user),conn=Depends(get_conn)):
    _require(conn, user,"roles.manage")
    if not identity_enabled():
        raise HTTPException(status_code=503, detail="Identity service is not configured")
    try:
        return admin_roles(user_token=user.get("_identity_token", ""))
    except IdentityUnauthorized:
        raise HTTPException(status_code=401, detail="Identity rejected the acting session") from None
    except IdentityRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail="Identity rejected the role catalogue request") from None
    except IdentityUnavailable:
        raise HTTPException(status_code=503, detail="Identity role catalogue is temporarily unavailable") from None


@router.put("/users/{user_id}/roles/{role_code}")
def user_role(user_id:UUID,role_code:str,body:RoleBody,
              user=Depends(current_user),conn=Depends(get_conn)):
    _require(conn, user,"roles.manage")
    if not identity_enabled():
        raise HTTPException(status_code=503, detail="Identity service is not configured")
    try:
        result = user_action(
            f"/internal/users/{user_id}/roles/{role_code}",
            user_token=user.get("_identity_token", ""),
            payload=body.model_dump(), method="PUT",
        )
        sync_target_projection(conn, result)
        return {"user_id": user_id, "role": role_code, "granted": body.grant}
    except IdentityUnauthorized:
        raise HTTPException(status_code=401, detail="Identity rejected the acting session") from None
    except IdentityRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail="Identity rejected the role change") from None
    except IdentityUnavailable:
        raise HTTPException(status_code=503, detail="Identity service is temporarily unavailable") from None


class BackupRequestBody(BaseModel):
    kind: str = Field(pattern="^(daily|weekly|monthly|migration)$")
    migration_id: str | None = Field(default=None, min_length=3, max_length=80)


@router.get("/backups")
def backups(user=Depends(current_user), conn=Depends(get_conn)):
    _require(conn, user, "backups.manage")
    try:
        return {"backups": list_backup_catalog()}
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="backup storage is not configured") from exc


@router.post("/backups", status_code=201)
def create_backup(body: BackupRequestBody, user=Depends(current_user), conn=Depends(get_conn)):
    _require(conn, user, "backups.manage")
    try:
        return request_backup(
            conn, actor_id=user["id"], kind=body.kind, migration_id=body.migration_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="backup operation failed; inspect protected server logs") from exc


class MigrationBackupDeleteBody(BaseModel):
    migration_id: str = Field(min_length=3, max_length=80)
    confirmed: bool


@router.delete("/backups/migration")
def delete_approved_migration_backup(
    body: MigrationBackupDeleteBody,
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    _require(conn, user, "backups.manage")
    try:
        return delete_migration_backup(
            conn, actor_id=user["id"], migration_id=body.migration_id,
            confirmed=body.confirmed,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="Migration backup deletion failed; inspect protected logs") from exc


@router.get("/audit-logs")
def audit_logs(actor_id:UUID|None=None,action:str|None=None,target_type:str|None=None,
               limit:int=Query(default=50,ge=1,le=100),
               offset:int=Query(default=0,ge=0,le=10_000),
               user=Depends(current_user),conn=Depends(get_conn)):
    _require(conn, user,"audit.read")
    return {"logs":list_audit_logs(conn,actor_id=actor_id,action=action,
                                   target_type=target_type,limit=limit,offset=offset)}


@router.get("/identity-audit-logs")
def identity_audit_logs(
    actor_id: UUID | None = None, action: str | None = None, target_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10_000),
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(conn, user, "audit.read")
    if not identity_enabled():
        raise HTTPException(status_code=503, detail="Identity service is not configured")
    try:
        return admin_audit_logs(
            user_token=user.get("_identity_token", ""), actor_id=actor_id, action=action,
            target_type=target_type, limit=limit, offset=offset,
        )
    except IdentityUnauthorized:
        raise HTTPException(status_code=401, detail="Identity rejected the acting session") from None
    except IdentityRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail="Identity rejected the audit request") from None
    except IdentityUnavailable:
        raise HTTPException(status_code=503, detail="Identity audit history is temporarily unavailable") from None
