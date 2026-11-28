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
