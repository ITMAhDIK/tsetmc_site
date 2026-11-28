"""Authorization adapter: Identity owns permissions; Commerce owns entitlements."""
from __future__ import annotations

from uuid import UUID


class AuthorizationDenied(Exception):
    """The authenticated principal lacks the requested capability."""


def has_permission(conn, user_id: UUID, permission: str, principal: dict | None = None) -> bool:
    """Resolve permission claims from Identity; local projection is a dev/test fallback."""
    if principal is not None:
        permissions = principal.get("permissions")
        if isinstance(permissions, list):
            return permission in permissions
        from .identity_client import identity_enabled
        if identity_enabled():
            return False
    with conn.cursor() as cur:
        cur.execute(
            """SELECT EXISTS(
                SELECT 1 FROM user_roles ur
                JOIN role_permissions rp ON rp.role_id=ur.role_id
                JOIN permissions p ON p.id=rp.permission_id
                WHERE ur.user_id=%s AND p.code=%s
            ) AS allowed""",
            (user_id, permission),
        )
        return bool(cur.fetchone()["allowed"])


def require_permission(conn, user_id: UUID, permission: str, principal: dict | None = None) -> None:
    if not has_permission(conn, user_id, permission, principal=principal):
        raise AuthorizationDenied("permission denied")


def has_entitlement(conn, user_id: UUID, entitlement: str, principal: dict | None = None) -> bool:
    """Resolve paid features from Commerce only; never read legacy SaaS subscription tables."""
    if entitlement == "data_management":
        return has_permission(conn, user_id, "market.admin", principal=principal)
    if entitlement not in {"premium_analytics", "ownership_graphs", "investor_history"}:
        raise ValueError("unknown entitlement")

    roles = principal.get("roles") if principal is not None else None
    if isinstance(roles, list):
        is_superadmin = "superadmin" in roles
    else:
        from .identity_client import identity_enabled
        if identity_enabled():
            is_superadmin = False
        else:
            with conn.cursor() as cur:
                cur.execute(
                    """SELECT EXISTS(
                        SELECT 1 FROM user_roles ur JOIN roles r ON r.id=ur.role_id
                        WHERE ur.user_id=%s AND r.code='superadmin'
                    ) AS allowed""",
                    (user_id,),
                )
                is_superadmin = bool(cur.fetchone()["allowed"])
    if is_superadmin:
        return True

    from .commerce_client import commerce_enabled, get_entitlements
    if not commerce_enabled():
        return False
    return bool(get_entitlements(user_id).get(entitlement, False))


def require_entitlement(conn, user_id: UUID, entitlement: str, principal: dict | None = None) -> None:
    if not has_entitlement(conn, user_id, entitlement, principal=principal):
        raise AuthorizationDenied("active subscription required")
