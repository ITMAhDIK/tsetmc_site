from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from analytics_service.admin_dashboard import (
    DashboardAuthorizationError, period_bounds, present_metric,
    apply_complementary_suppression,
    require_dashboard_admin, MIN_COHORT, UNAVAILABLE_METRICS,
)


NOW = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def principal(**overrides):
    value = {
        "id": uuid4(),
        "roles": ["admin"],
        "permissions": ["analytics.read"],
        "mfa_enabled": True,
        "mfa_verified_at": (NOW - timedelta(minutes=5)).isoformat(),
    }
    value.update(overrides)
    return value


def test_dashboard_requires_analytics_permission_and_admin_role():
    require_dashboard_admin(principal(), now=NOW)
    with pytest.raises(DashboardAuthorizationError):
        require_dashboard_admin(principal(permissions=[]), now=NOW)
    with pytest.raises(DashboardAuthorizationError):
        require_dashboard_admin(principal(roles=["user"]), now=NOW)


def test_dashboard_requires_enabled_and_recent_mfa():
    with pytest.raises(DashboardAuthorizationError):
        require_dashboard_admin(principal(mfa_enabled=False), now=NOW)
    with pytest.raises(DashboardAuthorizationError):
        require_dashboard_admin(principal(mfa_verified_at=None), now=NOW)
    with pytest.raises(DashboardAuthorizationError):
        require_dashboard_admin(
            principal(mfa_verified_at=(NOW - timedelta(minutes=16)).isoformat()), now=NOW
        )
    with pytest.raises(DashboardAuthorizationError):
        require_dashboard_admin(
            principal(mfa_verified_at=(NOW + timedelta(minutes=3)).isoformat()), now=NOW
        )


@pytest.mark.parametrize("period,days", [("7d", 7), ("30d", 30), ("90d", 90)])
def test_reporting_periods_are_bounded_utc_calendar_days(period, days):
    start, end = period_bounds(period, now=NOW)
    assert start.tzinfo == timezone.utc
    assert end - start == timedelta(days=days)
    assert start.hour == end.hour == 0


def test_arbitrary_reporting_ranges_are_not_accepted():
    with pytest.raises(ValueError, match="unsupported_reporting_period"):
        period_bounds("custom", now=NOW)


def test_small_cohorts_are_suppressed_without_leaking_counts_or_values():
    result = present_metric(
        {
            "eligible_users": MIN_COHORT - 1,
            "eligible_sessions": 4,
            "total_value": 999,
            "average_value": 99,
            "partial_values": 0,
            "unavailable_values": 0,
        },
        feature_key="session_navigation_count",
    )
    assert result["availability_status"] == "suppressed"
    assert result["value"] is None
    assert "distinct_users" not in result
    assert "observed_sessions" not in result
    assert "total_value" not in result


def test_unavailable_phase4_and_active_duration_features_are_not_zero():
    for key, reason in UNAVAILABLE_METRICS.items():
        result = present_metric(None, feature_key=key)
        assert result["availability_status"] == "unavailable"
        assert result["value"] is None
        assert result["reason_code"] == reason


def test_available_metric_requires_five_distinct_users_and_keeps_provenance():
    result = present_metric(
        {
            "eligible_users": 5,
            "eligible_sessions": 8,
            "total_value": 12,
            "average_value": 1.5,
            "partial_values": 1,
            "unavailable_values": 0,
            "latest_published_at": NOW,
            "max_timeline_generation": 9,
            "max_friction_generation": 4,
        },
        feature_key="session_navigation_count",
    )
    assert result["availability_status"] == "available"
    assert result["value"] == 12
    assert result["distinct_users"] == 5
    assert result["observed_sessions"] == 8
    assert result["quality_status"] == "partial"
    assert result["source_generation"]["phase3_timeline_max"] == 9



def test_complementary_suppression_hides_a_second_cell_when_only_one_is_suppressed():
    items = [
        {"semantic_id": "a", "value": 20, "availability_status": "available", "distinct_users": 9},
        {"semantic_id": "b", "value": None, "availability_status": "suppressed"},
        {"semantic_id": "c", "value": 8, "availability_status": "available", "distinct_users": 6},
    ]
    result = apply_complementary_suppression(items)
    assert result[1]["availability_status"] == "suppressed"
    assert result[2]["availability_status"] == "suppressed"
    assert result[2]["value"] is None
    assert "distinct_users" not in result[2]


def test_complementary_suppression_does_not_hide_values_when_multiple_cells_are_suppressed():
    items = [
        {"value": None, "availability_status": "suppressed"},
        {"value": 20, "availability_status": "available"},
        {"value": None, "availability_status": "suppressed"},
    ]
    result = apply_complementary_suppression(items)
    assert result[1]["value"] == 20
    assert result[1]["availability_status"] == "available"



def test_dashboard_api_routes_are_mounted_and_reject_non_admin_or_stale_mfa():
    from fastapi.testclient import TestClient
    from analytics_service.api import app
    from analytics_service.db import get_conn
    from analytics_service.identity import current_user

    previous_user = app.dependency_overrides.get(current_user)
    previous_conn = app.dependency_overrides.get(get_conn)
    app.dependency_overrides[get_conn] = lambda: object()
    try:
        cases = [
            principal(roles=["user"]),
            principal(permissions=[]),
            principal(mfa_verified_at=(NOW - timedelta(minutes=16)).isoformat()),
        ]
        for identity in cases:
            app.dependency_overrides[current_user] = lambda identity=identity: identity
            response = TestClient(app).get("/analytics/admin/dashboard/overview?period=30d")
            assert response.status_code == 403
        paths = set(app.openapi()["paths"])
        assert "/analytics/admin/dashboard/overview" in paths
        assert "/analytics/admin/dashboard/data-quality" in paths
    finally:
        if previous_user is None:
            app.dependency_overrides.pop(current_user, None)
        else:
            app.dependency_overrides[current_user] = previous_user
        if previous_conn is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = previous_conn



class _FakeResult:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class _DashboardFakeConnection:
    def __init__(self, *, blocked=False):
        self.blocked = blocked

    def transaction(self):
        from contextlib import nullcontext
        return nullcontext()

    def execute(self, query, params=None):
        if query.startswith("SET LOCAL"):
            return _FakeResult()
        if "pg_advisory_xact_lock" in query:
            return _FakeResult()
        if "SELECT EXISTS(" in query:
            return _FakeResult([{"blocked": self.blocked}])
        if "INSERT INTO analytics_audit_logs" in query:
            return _FakeResult()
        if "WITH per_user AS (" in query and "FROM analytics_feature_materializations" in query:
            return _FakeResult([{
                "sessions": 0, "users": 0, "latest_published_at": None,
                "data_as_of": None, "max_timeline_generation": None,
                "max_friction_generation": None,
            }])
        if "FROM analytics_feature_jobs" in query:
            return _FakeResult([{"pending": 0, "running": 0, "failed": 0, "expired_leases": 0}])
        if "FROM analytics_user_feature_jobs" in query:
            return _FakeResult([{"pending": 0, "running": 0, "failed": 0, "expired_leases": 0}])
        if "FROM analytics_feature_materializations" in query and "AS count" in query:
            return _FakeResult([{"count": 0}])
        if "SELECT (m.observation_window_start AT TIME ZONE 'UTC')::date AS day" in query:
            return _FakeResult()
        if "WITH current_materializations AS" in query:
            return _FakeResult()
        raise AssertionError("Unexpected dashboard query: " + query[:160])


_DASHBOARD_ENDPOINTS = (
    "overview", "engagement", "features", "navigation",
    "friction", "data-quality", "metadata",
)


def _call_dashboard(endpoint, identity, connection=None):
    from fastapi.testclient import TestClient
    from analytics_service.api import app
    from analytics_service.db import get_conn
    from analytics_service.identity import current_user

    previous_user = app.dependency_overrides.get(current_user)
    previous_conn = app.dependency_overrides.get(get_conn)
    app.dependency_overrides[current_user] = lambda: identity
    app.dependency_overrides[get_conn] = lambda: connection or _DashboardFakeConnection()
    try:
        return TestClient(app).get(f"/analytics/admin/dashboard/{endpoint}?period=30d")
    finally:
        if previous_user is None:
            app.dependency_overrides.pop(current_user, None)
        else:
            app.dependency_overrides[current_user] = previous_user
        if previous_conn is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = previous_conn


@pytest.mark.parametrize("endpoint", _DASHBOARD_ENDPOINTS)
def test_each_dashboard_api_section_returns_aggregate_only_response(endpoint):
    identity = principal(mfa_verified_at=datetime.now(timezone.utc).isoformat())
    response = _call_dashboard(endpoint, identity)
    assert response.status_code == 200, response.text
    assert "owner_user_id" not in response.text
    assert "analytics_session_id" not in response.text
    assert "source_event_id" not in response.text


@pytest.mark.parametrize("endpoint", _DASHBOARD_ENDPOINTS)
def test_each_dashboard_api_section_denies_non_admin_role(endpoint):
    identity = principal(roles=["user"], mfa_verified_at=datetime.now(timezone.utc).isoformat())
    response = _call_dashboard(endpoint, identity)
    assert response.status_code == 403


@pytest.mark.parametrize("endpoint", _DASHBOARD_ENDPOINTS)
def test_each_dashboard_api_section_denies_expired_mfa(endpoint):
    identity = principal(mfa_verified_at=(datetime.now(timezone.utc) - timedelta(minutes=16)).isoformat())
    response = _call_dashboard(endpoint, identity)
    assert response.status_code == 403


def test_dashboard_api_rejects_overlapping_reporting_window():
    identity = principal(mfa_verified_at=datetime.now(timezone.utc).isoformat())
    response = _call_dashboard("overview", identity, _DashboardFakeConnection(blocked=True))
    assert response.status_code == 409
