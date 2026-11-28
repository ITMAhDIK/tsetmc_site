import pytest
from uuid import uuid4


def test_role_console_never_manages_superadmin_role():
    from saas_core.admin.service import change_user_role
    with pytest.raises(ValueError):
        change_user_role(None,actor_id=uuid4(),user_id=uuid4(),
                         role_code="superadmin",grant=True)


@pytest.mark.parametrize("limit,offset",[(0,0),(101,0),(10,-1),(10,10001)])
def test_user_list_pagination_is_bounded(limit,offset):
    from saas_core.admin.service import list_users
    with pytest.raises(ValueError):
        list_users(None,query=None,status=None,limit=limit,offset=offset)


def test_audit_pagination_is_bounded():
    from saas_core.admin.service import list_audit_logs
    with pytest.raises(ValueError):
        list_audit_logs(None,actor_id=None,action=None,target_type=None,limit=101)


def test_admin_roles_cannot_be_changed_by_user_themselves():
    from saas_core.admin.service import change_user_role
    actor_id=uuid4()
    with pytest.raises(ValueError,match="self role changes"):
        change_user_role(None,actor_id=actor_id,user_id=actor_id,
                         role_code="support",grant=True)


def test_saas_admin_console_only_mounts_saas_owned_operations():
    from saas_core.auth.api import app as saas_app
    from commerce_service.api import app as commerce_app

    saas_paths=set(saas_app.openapi()["paths"])
    commerce_paths=set(commerce_app.openapi()["paths"])
    assert {"/admin/dashboard","/admin/users","/admin/audit-logs"} <= saas_paths
    assert not {
        "/admin/plans","/admin/subscriptions","/admin/payments/orders",
        "/admin/withdrawals","/admin/referrals",
    } & saas_paths
    assert {
        "/admin/plans","/admin/subscriptions","/admin/payments/orders",
        "/admin/withdrawals","/admin/referrals",
    } <= commerce_paths


def test_saas_admin_dashboard_aggregates_identity_and_commerce_metrics_without_database_sharing(monkeypatch):
    from saas_core.admin import api as admin_api
    from saas_core.auth import commerce_client, identity_client

    monkeypatch.setattr(admin_api, "_require", lambda *_args: None)
    identity_metrics = {
        "total_users": 25,
        "active_users": 20,
        "new_users_30d": 4,
    }
    commerce_metrics = {
        "active_subscriptions": 12,
        "pending_payment_orders": 3,
        "paid_orders_30d": 18,
        "gross_paid_toman_30d": 14500000,
        "pending_withdrawals": 2,
        "pending_referrals": 6,
    }
    monkeypatch.setattr(identity_client, "identity_enabled", lambda: True)
    monkeypatch.setattr(identity_client, "user_summary", lambda: identity_metrics)
    monkeypatch.setattr(commerce_client, "commerce_enabled", lambda: True)
    monkeypatch.setattr(commerce_client, "admin_financial_summary", lambda: commerce_metrics)

    result = admin_api.dashboard(user={"id": uuid4()}, conn=object())
    assert result["summary"] == {**identity_metrics, **commerce_metrics}


def test_saas_dashboard_fails_closed_when_identity_summary_is_unavailable(monkeypatch):
    from fastapi import HTTPException
    from saas_core.admin import api as admin_api
    from saas_core.auth import identity_client

    monkeypatch.setattr(admin_api, "_require", lambda *_args: None)
    monkeypatch.setattr(identity_client, "identity_enabled", lambda: True)

    def unavailable():
        raise identity_client.IdentityUnavailable("service offline")

    monkeypatch.setattr(identity_client, "user_summary", unavailable)
    with pytest.raises(HTTPException) as error:
        admin_api.dashboard(user={"id": uuid4()}, conn=object())
    assert error.value.status_code == 503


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
    monkeypatch.setattr(
        commerce_client, "_request",
        lambda _path: {"summary": valid},
    )
    assert commerce_client.admin_financial_summary()["gross_paid_toman_30d"] == 4500

    invalid = {**valid, "active_subscriptions": True}
    monkeypatch.setattr(
        commerce_client, "_request",
        lambda _path: {"summary": invalid},
    )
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
        identity_client,
        "_request",
        lambda *_args, **_kwargs: {
            "total_users": True, "active_users": 82, "new_users_30d": 9,
        },
    )
    with pytest.raises(identity_client.IdentityUnavailable):
        identity_client.user_summary()
