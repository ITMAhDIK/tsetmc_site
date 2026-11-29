from uuid import uuid4

import pytest
from fastapi import HTTPException


def test_saas_admin_console_only_mounts_saas_owned_operations():
    from saas_core.auth.api import app as saas_app
    from commerce_service.api import app as commerce_app

    saas_paths = set(saas_app.openapi()["paths"])
    commerce_paths = set(commerce_app.openapi()["paths"])
    assert {
        "/admin/dashboard", "/admin/users", "/admin/users/{user_id}",
        "/admin/identity-audit-logs", "/admin/audit-logs",
    } <= saas_paths
    assert not {
        "/admin/plans", "/admin/subscriptions", "/admin/payments/orders",
        "/admin/withdrawals", "/admin/referrals",
    } & saas_paths
    assert {
        "/admin/plans", "/admin/subscriptions", "/admin/payments/orders",
        "/admin/withdrawals", "/admin/referrals",
    } <= commerce_paths


def test_saas_admin_user_directory_is_a_bff_to_identity(monkeypatch):
    from saas_core.admin import api as admin_api

    principal = {"id": uuid4(), "_identity_token": "identity-session"}
    expected = {"users": [{"id": str(uuid4()), "roles": ["user"]}], "total": 1, "limit": 25, "offset": 50}
    calls = []
    monkeypatch.setattr(admin_api, "_require", lambda *_args: None)
    monkeypatch.setattr(admin_api, "identity_enabled", lambda: True)

    def list_from_identity(**kwargs):
        calls.append(kwargs)
        return expected

    monkeypatch.setattr(admin_api, "admin_users", list_from_identity)
    result = admin_api.users(
        q="alice", status="active", limit=25, offset=50,
        user=principal, conn=object(),
    )
    assert result == expected
    assert calls == [{
        "user_token": "identity-session", "query": "alice", "status": "active",
        "limit": 25, "offset": 50,
    }]


def test_saas_admin_user_directory_fails_closed_without_identity(monkeypatch):
    from saas_core.admin import api as admin_api

    monkeypatch.setattr(admin_api, "_require", lambda *_args: None)
    monkeypatch.setattr(admin_api, "identity_enabled", lambda: False)
    with pytest.raises(HTTPException) as error:
        admin_api.users(user={"id": uuid4()}, conn=object())
    assert error.value.status_code == 503


def test_saas_admin_status_and_roles_never_fallback_to_local_identity_tables(monkeypatch):
    from saas_core.admin import api as admin_api

    monkeypatch.setattr(admin_api, "_require", lambda *_args: None)
    monkeypatch.setattr(admin_api, "identity_enabled", lambda: False)
    with pytest.raises(HTTPException) as status_error:
        admin_api.user_status(
            uuid4(), admin_api.UserStatusBody(status="suspended", reason="review"),
            user={"id": uuid4()}, conn=object(),
        )
    assert status_error.value.status_code == 503
    with pytest.raises(HTTPException) as roles_error:
        admin_api.roles(user={"id": uuid4()}, conn=object())
    assert roles_error.value.status_code == 503


def test_saas_admin_dashboard_requires_identity_and_commerce_together(monkeypatch):
    from saas_core.admin import api as admin_api
    from saas_core.auth import commerce_client

    monkeypatch.setattr(admin_api, "_require", lambda *_args: None)
    monkeypatch.setattr(admin_api, "identity_enabled", lambda: True)
    monkeypatch.setattr(commerce_client, "commerce_enabled", lambda: False)
    with pytest.raises(HTTPException) as error:
        admin_api.dashboard(user={"id": uuid4()}, conn=object())
    assert error.value.status_code == 503


def test_saas_admin_dashboard_aggregates_identity_and_commerce_sources(monkeypatch):
    from saas_core.admin import api as admin_api
    from saas_core.auth import commerce_client

    monkeypatch.setattr(admin_api, "_require", lambda *_args: None)
    monkeypatch.setattr(admin_api, "identity_enabled", lambda: True)
    monkeypatch.setattr(admin_api, "user_summary", lambda: {
        "total_users": 25, "active_users": 20, "new_users_30d": 4,
    })
    commerce_metrics = {
        "active_subscriptions": 12,
        "pending_payment_orders": 3,
        "paid_orders_30d": 18,
        "gross_paid_toman_30d": 14500000,
        "pending_withdrawals": 2,
        "pending_referrals": 6,
    }
    monkeypatch.setattr(commerce_client, "commerce_enabled", lambda: True)
    monkeypatch.setattr(commerce_client, "admin_financial_summary", lambda: commerce_metrics)
    result = admin_api.dashboard(user={"id": uuid4()}, conn=object())
    assert result["summary"] == {
        "total_users": 25, "active_users": 20, "new_users_30d": 4, **commerce_metrics,
    }


def test_saas_admin_dashboard_fails_closed_if_identity_or_commerce_unavailable(monkeypatch):
    from saas_core.admin import api as admin_api
    from saas_core.auth import commerce_client, identity_client

    monkeypatch.setattr(admin_api, "_require", lambda *_args: None)
    monkeypatch.setattr(admin_api, "identity_enabled", lambda: True)
    monkeypatch.setattr(commerce_client, "commerce_enabled", lambda: True)

    def unavailable():
        raise identity_client.IdentityUnavailable("service offline")

    monkeypatch.setattr(admin_api, "user_summary", unavailable)
    with pytest.raises(HTTPException) as error:
        admin_api.dashboard(user={"id": uuid4()}, conn=object())
    assert error.value.status_code == 503


def test_identity_admin_client_encodes_filters_and_validates_directory_response(monkeypatch):
    from saas_core.auth import identity_client

    calls = []

    def request(path, *, payload=None, user_token=None, method="POST", timeout=3.0):
        calls.append((path, user_token, method))
        return {"users": [], "total": 0, "limit": 10, "offset": 20}

    monkeypatch.setattr(identity_client, "_request", request)
    result = identity_client.admin_users(
        user_token="opaque-session", query="alice & bob", status="active", limit=10, offset=20,
    )
    assert result["total"] == 0
    assert calls == [(
        "/internal/admin/users?q=alice+%26+bob&status=active&limit=10&offset=20",
        "opaque-session", "GET",
    )]

    monkeypatch.setattr(
        identity_client, "_request",
        lambda *_args, **_kwargs: {"users": [], "total": True},
    )
    with pytest.raises(identity_client.IdentityUnavailable):
        identity_client.admin_users(
            user_token="opaque-session", query=None, status=None, limit=10, offset=0,
        )


def test_saas_identity_authorization_fails_closed_when_claims_are_missing(monkeypatch):
    from saas_core.auth.authorization import has_permission, has_entitlement

    monkeypatch.setenv("IDENTITY_SERVICE_URL", "http://identity-api:8000")
    assert has_permission(None, uuid4(), "users.manage", principal={"roles": ["superadmin"]}) is False
    assert has_permission(None, uuid4(), "users.manage", principal=None) is False
    assert has_entitlement(
        None, uuid4(), "premium_analytics", principal={"permissions": ["users.manage"]},
    ) is False


def test_commerce_admin_summary_client_rejects_untrusted_financial_values(monkeypatch):
    from saas_core.auth import commerce_client

    valid = {
        "active_subscriptions": 1,
        "pending_payment_orders": 2,
        "paid_orders_30d": 3,
        "gross_paid_toman_30d": 4500,
        "pending_withdrawals": 0,
        "pending_referrals": 1,
    }
    monkeypatch.setattr(commerce_client, "_request", lambda _path: {"summary": valid})
    assert commerce_client.admin_financial_summary()["gross_paid_toman_30d"] == 4500

    invalid = {**valid, "active_subscriptions": True}
    monkeypatch.setattr(commerce_client, "_request", lambda _path: {"summary": invalid})
    with pytest.raises(commerce_client.CommerceUnavailable):
        commerce_client.admin_financial_summary()


def test_identity_user_summary_client_validates_aggregate_values(monkeypatch):
    from saas_core.auth import identity_client

    valid = {"total_users": 100, "active_users": 82, "new_users_30d": 9}
    calls = []

    def request(path, *, payload=None, user_token=None, method="POST", timeout=3.0):
        calls.append((path, method))
        return valid

    monkeypatch.setattr(identity_client, "_request", request)
    assert identity_client.user_summary() == valid
    assert calls == [("/internal/users/summary", "GET")]

    monkeypatch.setattr(
        identity_client, "_request",
        lambda *_args, **_kwargs: {"total_users": True, "active_users": 82, "new_users_30d": 9},
    )
    with pytest.raises(identity_client.IdentityUnavailable):
        identity_client.user_summary()


def test_saas_admin_audit_bff_reads_identity_owned_audit_stream(monkeypatch):
    from saas_core.admin import api as admin_api

    calls = []
    monkeypatch.setattr(admin_api, "_require", lambda *_args: None)
    monkeypatch.setattr(admin_api, "identity_enabled", lambda: True)
    monkeypatch.setattr(admin_api, "admin_audit_logs", lambda **kwargs: calls.append(kwargs) or {
        "logs": [{"action": "identity.user.status"}], "total": 1,
    })
    result = admin_api.identity_audit_logs(
        actor_id=None, action="identity.user.status", target_type=None,
        limit=20, offset=0, user={"id": uuid4(), "_identity_token": "session"}, conn=object(),
    )
    assert result["total"] == 1
    assert calls[0]["user_token"] == "session"
    assert calls[0]["action"] == "identity.user.status"


def test_saas_mfa_bff_uses_identity_for_status_setup_confirm_and_verify(monkeypatch):
    from uuid import uuid4
    from saas_core.auth import api as auth_api

    calls = []
    principal = {
        "id": uuid4(),
        "_identity_token": "identity-browser-session",
        "permissions": ["superadmin.console.access"],
        "roles": ["superadmin"],
        "mfa_enabled": False,
        "mfa_verified_at": None,
    }
    monkeypatch.setattr(auth_api, "identity_enabled", lambda: True)
    monkeypatch.setattr(auth_api, "_require_privileged_account", lambda *a, **k: None)
    monkeypatch.setattr(auth_api, "identity_mfa_status", lambda **kwargs: calls.append(("status", kwargs)) or {
        "enabled": False, "verified_for_session": False,
    })
    monkeypatch.setattr(auth_api, "identity_mfa_setup", lambda **kwargs: calls.append(("setup", kwargs)) or {
        "secret": "ONE_TIME_SECRET", "otpauth_uri": "otpauth://totp/test", "issuer": "Tloomberg",
    })
    monkeypatch.setattr(auth_api, "identity_mfa_confirm", lambda **kwargs: calls.append(("confirm", kwargs)) or {
        "enabled": True, "verified_for_session": True,
    })
    monkeypatch.setattr(auth_api, "identity_mfa_verify", lambda **kwargs: calls.append(("verify", kwargs)) or {
        "verified": True, "verified_at": "session-bound",
    })

    assert auth_api.mfa_status(user=principal, conn=object())["enabled"] is False
    assert auth_api.mfa_setup(user=principal, conn=object())["secret"] == "ONE_TIME_SECRET"
    assert auth_api.mfa_confirm(
        body=auth_api.MfaCodeBody(code="123456"), user=principal, conn=object(),
    )["enabled"] is True
    assert auth_api.mfa_verify(
        body=auth_api.MfaCodeBody(code="654321"), user=principal, conn=object(),
    )["verified"] is True
    assert [name for name, _ in calls] == ["status", "setup", "confirm", "verify"]
    assert all(kwargs["user_token"] == "identity-browser-session" for _, kwargs in calls)
    assert calls[2][1]["code"] == "123456"
    assert calls[3][1]["code"] == "654321"



def test_commerce_plan_update_rejects_boolean_integer_fields():
    from pydantic import ValidationError
    from commerce_service.admin_api import PlanUpdateBody

    with pytest.raises(ValidationError):
        PlanUpdateBody(price_toman=True)
    with pytest.raises(ValidationError):
        PlanUpdateBody(duration_days=False)


def test_commerce_plan_update_rejects_fields_outside_the_allowlist():
    from pydantic import ValidationError
    from commerce_service.admin_api import PlanUpdateBody

    with pytest.raises(ValidationError):
        PlanUpdateBody(created_at="2026-01-01T00:00:00Z")


def test_saas_owned_audit_pagination_is_bounded():
    from saas_core.admin.service import list_audit_logs

    with pytest.raises(ValueError, match="pagination"):
        list_audit_logs(
            None, actor_id=None, action=None, target_type=None, limit=101, offset=0,
        )
    with pytest.raises(ValueError, match="pagination"):
        list_audit_logs(
            None, actor_id=None, action=None, target_type=None, limit=20, offset=10001,
        )


def test_identity_user_directory_and_audit_routes_are_mounted_on_owners():
    from identity_service.api import app as identity_app
    from commerce_service.api import app as commerce_app
    from saas_core.auth.api import app as saas_app

    identity_paths = set(identity_app.openapi()["paths"])
    commerce_paths = set(commerce_app.openapi()["paths"])
    saas_paths = set(saas_app.openapi()["paths"])
    assert {
        "/internal/admin/users", "/internal/admin/users/{user_id}",
        "/internal/admin/roles", "/internal/admin/audit-logs",
        "/internal/users/{user_id}/roles/{role_code}",
    } <= identity_paths
    assert "/admin/plans/{plan_id}" in commerce_paths
    assert "/admin/audit-logs" in saas_paths
    assert "/admin/identity-audit-logs" in saas_paths



def test_saas_admin_requires_explicit_superadmin_role_even_with_root_permissions(monkeypatch):
    from fastapi import HTTPException
    from saas_core.admin import api as admin_api

    monkeypatch.setattr(admin_api, "identity_enabled", lambda: True)
    # Simulate accidental permission assignment to an ordinary admin. Both
    # permission strings and MFA are present, but the role boundary is not.
    principal = {
        "id": uuid4(),
        "roles": ["admin"],
        "permissions": ["superadmin.console.access", "users.read"],
        "mfa_enabled": True,
        "mfa_verified_at": "2026-11-29T09:00:00+00:00",
    }
    with pytest.raises(HTTPException) as error:
        admin_api._require(object(), principal, "users.read")
    assert error.value.status_code == 403

    # Missing authoritative role claims are an availability/security failure,
    # not a reason to fall back to local SaaS permission tables.
    with pytest.raises(HTTPException) as missing:
        admin_api._require(object(), {**principal, "roles": None}, "users.read")
    assert missing.value.status_code == 503
