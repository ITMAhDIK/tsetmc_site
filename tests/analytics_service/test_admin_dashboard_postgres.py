"""PostgreSQL integration coverage for the Phase 7 aggregate dashboard."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import psycopg
import pytest
import os
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from analytics_service.admin_dashboard import (
    aggregate_feature_values, present_metric, register_dashboard_query, _daily_series,
    build_overview, build_engagement, build_features, build_navigation,
    build_friction, build_data_quality, build_metadata,
    record_dashboard_denial,
)
from analytics_service.feature_store.worker import COMPUTATION_VERSION, _ensure_definitions

_DSN = os.getenv("ANALYTICS_TEST_DATABASE_URL", "").strip()
_EXPECTED = os.getenv("ANALYTICS_TEST_DATABASE_NAME", "").strip()
pytestmark = pytest.mark.skipif(
    not _DSN or not _EXPECTED,
    reason="requires a separately named disposable Analytics PostgreSQL database",
)


class _RollbackFixture(Exception):
    pass



@pytest.fixture(autouse=True)
def verify_analytics_database():
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != _EXPECTED:
            pytest.fail("refusing Phase 7 integration tests against an unexpected database")
        required = (
            "analytics_sessions", "analytics_audit_logs",
            "analytics_feature_materializations", "analytics_feature_values",
            "analytics_feature_definitions",
        )
        row = conn.execute(
            "SELECT " + ", ".join(
                f"to_regclass('public.{name}') IS NOT NULL AS {name}" for name in required
            )
        ).fetchone()
        missing = [name for name in required if not row[name]]
        if missing:
            pytest.fail("Analytics migrations are incomplete: " + ", ".join(missing))


def _insert_session_materialization(conn, *, user_id, now, value):
    session_id = uuid4()
    conn.execute(
        """INSERT INTO analytics_sessions
           (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
            session_policy_version,reconstruction_status,reconstruction_version,event_count)
           VALUES (%s,%s,%s,%s,%s,'ended_observed','identity-session-v1','trusted','journey-v1',3)""",
        (session_id, user_id, uuid4(), now - timedelta(minutes=5), now),
    )
    materialization_id = conn.execute(
        """INSERT INTO analytics_feature_materializations
           (owner_user_id,analytics_session_id,entity_scope,entity_id,
            observation_window_start,observation_window_end,knowledge_cutoff,
            source_generations,source_schema_versions,computation_version,
            materialization_version,data_quality,publication_status,computed_at,
            published_at,valid_from)
           VALUES (%s,%s,'session',%s,%s,%s,%s,%s,%s,%s,
                   1,%s,'published',%s,%s,%s) RETURNING id""",
        (user_id, session_id, str(session_id), now - timedelta(minutes=5), now,
         now, Jsonb({"phase3_timeline": 1, "phase5_friction": 0}),
         Jsonb({"phase3_timeline": "journey-v1"}),
         COMPUTATION_VERSION, Jsonb({"status": "valid"}), now, now, now),
    ).fetchone()["id"]
    conn.execute(
        """INSERT INTO analytics_feature_values
           (materialization_id,feature_key,definition_version,value,value_type,
            availability_status,reason_code,quality,source_generation_refs)
           VALUES (%s,'session_navigation_count',1,%s,'integer','available',NULL,%s,%s)""",
        (materialization_id, Jsonb(value), Jsonb({"status": "valid"}),
         Jsonb({"phase3_timeline": 1})),
    )
    page_materialization_id = conn.execute(
        """INSERT INTO analytics_feature_materializations
           (owner_user_id,analytics_session_id,entity_scope,entity_id,
            observation_window_start,observation_window_end,knowledge_cutoff,
            source_generations,source_schema_versions,computation_version,
            materialization_version,data_quality,publication_status,computed_at,
            published_at,valid_from)
           VALUES (%s,%s,'page',%s,%s,%s,%s,%s,%s,%s,
                   1,%s,'published',%s,%s,%s) RETURNING id""",
        (user_id, session_id, f"{session_id}:market", now - timedelta(minutes=5), now,
         now, Jsonb({"phase3_timeline": 1}),
         Jsonb({"phase3_timeline": "journey-v1"}),
         COMPUTATION_VERSION, Jsonb({"status": "partial"}), now, now, now),
    ).fetchone()["id"]
    conn.execute(
        """INSERT INTO analytics_feature_values
           (materialization_id,feature_key,definition_version,value,value_type,
            availability_status,reason_code,quality,source_generation_refs)
           VALUES (%s,'page_feature_view_count',1,%s,'integer','available',NULL,%s,%s)""",
        (page_materialization_id, Jsonb(2), Jsonb({"status": "partial"}),
         Jsonb({"phase3_timeline": 1})),
    )
    return session_id


def test_feature_store_aggregates_enforce_k5_and_do_not_return_identifiers(verify_analytics_database):
    now = datetime.now(timezone.utc)
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != _EXPECTED:
            pytest.fail("refusing Phase 7 integration test against an unexpected database")
        try:
            with conn.transaction():
                _ensure_definitions(conn)
                small_users = []
                for _ in range(4):
                    user_id = uuid4()
                    small_users.append(user_id)
                    _insert_session_materialization(conn, user_id=user_id, now=now, value=3)
                suppressed_rows = aggregate_feature_values(
                    conn, scope="session", feature_keys=("session_navigation_count",),
                    start=now - timedelta(days=1), end=now + timedelta(seconds=1),
                )
                suppressed = present_metric(
                    suppressed_rows.get("session_navigation_count"),
                    feature_key="session_navigation_count",
                )
                assert suppressed["availability_status"] == "suppressed"
                assert suppressed["value"] is None
                assert "distinct_users" not in suppressed

                conn.execute("DELETE FROM analytics_sessions WHERE user_id = ANY(%s)", (small_users,))
                for _ in range(5):
                    _insert_session_materialization(conn, user_id=uuid4(), now=now, value=3)
                rows = aggregate_feature_values(
                    conn, scope="session", feature_keys=("session_navigation_count",),
                    start=now - timedelta(days=1), end=now + timedelta(seconds=1),
                )
                metric = present_metric(rows["session_navigation_count"],
                                        feature_key="session_navigation_count")
                assert metric["availability_status"] == "available"
                assert metric["value"] == 15
                assert metric["distinct_users"] == 5
                assert "owner_user_id" not in metric
                assert "analytics_session_id" not in metric
                day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
                daily = _daily_series(conn, start=day_start, end=day_start + timedelta(days=1))
                assert daily[0]["availability_status"] == "available"
                assert daily[0]["value"] == 5
                raise _RollbackFixture()
        except _RollbackFixture:
            pass
        finally:
            conn.rollback()


def test_dashboard_query_ledger_allows_same_window_and_blocks_overlapping_window(verify_analytics_database):
    actor_id = uuid4()
    start = datetime(2098, 4, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=7)
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        try:
            with conn.transaction():
                assert register_dashboard_query(
                    conn, actor_id=actor_id, start=start, end=end, section="overview"
                )
                assert register_dashboard_query(
                    conn, actor_id=actor_id, start=start, end=end, section="features"
                )
                assert not register_dashboard_query(
                    conn, actor_id=actor_id, start=start + timedelta(days=2),
                    end=end + timedelta(days=5), section="overview"
                )
                raise _RollbackFixture()
        except _RollbackFixture:
            pass
        finally:
            conn.rollback()



def test_dashboard_authorization_denial_is_audited_without_behavioral_payload(verify_analytics_database):
    actor_id = uuid4()
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        try:
            with conn.transaction():
                record_dashboard_denial(
                    conn, actor_id=actor_id, reason="recent_mfa_required",
                    request_id="phase7-test-request",
                )
                row = conn.execute(
                    """SELECT action,target_type,target_id,request_id
                       FROM analytics_audit_logs
                       WHERE actor_user_id=%s AND target_type='admin_analytics_authorization'
                       ORDER BY created_at DESC LIMIT 1""",
                    (actor_id,),
                ).fetchone()
                assert row == {
                    "action": "analytics.dashboard.authorization_denied",
                    "target_type": "admin_analytics_authorization",
                    "target_id": "recent_mfa_required",
                    "request_id": "phase7-test-request",
                }
                raise _RollbackFixture()
        except _RollbackFixture:
            pass
        finally:
            conn.rollback()



@pytest.fixture()
def seeded_dashboard_db(verify_analytics_database):
    conn = psycopg.connect(_DSN, row_factory=dict_row)
    now = datetime.now(timezone.utc)
    try:
        _ensure_definitions(conn)
        for _ in range(5):
            _insert_session_materialization(conn, user_id=uuid4(), now=now, value=3)
        yield conn, now
    finally:
        conn.rollback()
        conn.close()


def _window(now):
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def test_overview_section_reads_supported_feature_store_metrics(seeded_dashboard_db):
    conn, now = seeded_dashboard_db
    start, end = _window(now)
    result = build_overview(conn, start=start, end=end, period="7d")
    assert result["metrics"]["observed_sessions"]["availability_status"] == "available"
    assert result["metrics"]["observed_sessions"]["value"] == 5
    assert result["metrics"]["navigation_events"]["value"] == 15
    assert result["metrics"]["active_duration_seconds"]["availability_status"] == "unavailable"


def test_engagement_section_uses_session_start_days_and_preserves_unavailable_duration(seeded_dashboard_db):
    conn, now = seeded_dashboard_db
    start, end = _window(now)
    result = build_engagement(conn, start=start, end=end, period="7d")
    assert result["daily_sessions"][0]["availability_status"] == "available"
    assert result["daily_sessions"][0]["value"] == 5
    assert result["metrics"]["active_duration_seconds"]["availability_status"] == "unavailable"


def test_feature_section_aggregates_registered_page_views_only(seeded_dashboard_db):
    conn, now = seeded_dashboard_db
    start, end = _window(now)
    result = build_features(conn, start=start, end=end, period="7d")
    market = next(item for item in result["pages"] if item["semantic_id"] == "market")
    assert market["availability_status"] == "available"
    assert market["value"] == 10
    assert "owner_user_id" not in str(result)


def test_navigation_section_preserves_phase4_unavailable_state(seeded_dashboard_db):
    conn, now = seeded_dashboard_db
    start, end = _window(now)
    result = build_navigation(conn, start=start, end=end, period="7d")
    assert result["metrics"]["session_navigation_count"]["value"] == 15
    assert result["loop_evidence"]["availability_status"] == "unavailable"


def test_friction_section_labels_phase5_signal_as_candidate_only(seeded_dashboard_db):
    conn, now = seeded_dashboard_db
    start, end = _window(now)
    result = build_friction(conn, start=start, end=end, period="7d")
    assert result["classification"] == "candidate_only"
    assert "not confirmed failures" in result["interpretation"]


def test_data_quality_section_exposes_only_aggregate_worker_state(seeded_dashboard_db):
    conn, now = seeded_dashboard_db
    start, end = _window(now)
    result = build_data_quality(conn, start=start, end=end, period="7d")
    assert result["session_feature_jobs"]["pending"] == 0
    assert result["user_rollup_jobs"]["failed"] == 0
    assert result["published_session_materializations_in_period"]["value"] == 5
    assert "analytics_session_id" not in str(result)


def test_metadata_section_lists_unavailable_definitions_without_filling_them_with_zero(seeded_dashboard_db):
    conn, now = seeded_dashboard_db
    start, end = _window(now)
    result = build_metadata(conn, start=start, end=end, period="7d")
    active = next(item for item in result["features"] if item["feature_key"] == "session_active_duration_seconds")
    loop = next(item for item in result["features"] if item["feature_key"] == "session_confirmed_loop_count")
    assert active["dashboard_support"] == "unavailable"
    assert loop["dashboard_support"] == "unavailable"
    assert result["minimum_cohort"] == 5



def test_current_session_materialization_invariant_is_enforced_by_unique_index(seeded_dashboard_db):
    conn, _ = seeded_dashboard_db
    row = conn.execute(
        """SELECT owner_user_id,analytics_session_id,entity_scope,entity_id,
                  observation_window_start,observation_window_end,knowledge_cutoff,
                  source_generations,source_schema_versions,computation_version,
                  data_quality,computed_at,published_at,valid_from
           FROM analytics_feature_materializations
           WHERE entity_scope='session' AND publication_status='published'
             AND valid_to IS NULL LIMIT 1"""
    ).fetchone()
    with pytest.raises(psycopg.errors.UniqueViolation):
        with conn.transaction():
            conn.execute(
                """INSERT INTO analytics_feature_materializations
                   (owner_user_id,analytics_session_id,entity_scope,entity_id,
                    observation_window_start,observation_window_end,knowledge_cutoff,
                    source_generations,source_schema_versions,computation_version,
                    materialization_version,data_quality,publication_status,computed_at,
                    published_at,valid_from)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,99,%s,'published',%s,%s,%s)""",
                (row["owner_user_id"],row["analytics_session_id"],row["entity_scope"],
                 row["entity_id"],row["observation_window_start"],row["observation_window_end"],
                 row["knowledge_cutoff"],Jsonb(row["source_generations"]),Jsonb(row["source_schema_versions"]),
                 row["computation_version"],Jsonb(row["data_quality"]),row["computed_at"],
                 row["published_at"],row["valid_from"]),
            )



def _call_real_dashboard(endpoint, identity, conn, *, period="7d"):
    from fastapi.testclient import TestClient
    from analytics_service.api import app
    from analytics_service.db import get_conn
    from analytics_service.identity import current_user

    previous_user = app.dependency_overrides.get(current_user)
    previous_conn = app.dependency_overrides.get(get_conn)
    app.dependency_overrides[current_user] = lambda: identity
    app.dependency_overrides[get_conn] = lambda: conn
    try:
        return TestClient(app).get(
            f"/analytics/admin/dashboard/{endpoint}?period={period}"
        )
    finally:
        if previous_user is None:
            app.dependency_overrides.pop(current_user, None)
        else:
            app.dependency_overrides[current_user] = previous_user
        if previous_conn is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = previous_conn


def _real_dashboard_principal(*, roles=None, mfa_verified_at=None):
    return {
        "id": uuid4(),
        "roles": roles or ["superadmin"],
        "permissions": ["analytics.read"],
        "mfa_enabled": True,
        "mfa_verified_at": mfa_verified_at or datetime.now(timezone.utc).isoformat(),
    }


@pytest.mark.parametrize("endpoint", (
    "overview", "engagement", "features", "navigation",
    "friction", "data-quality", "metadata",
))
def test_dashboard_api_sections_execute_against_postgres(endpoint, seeded_dashboard_db):
    conn, _ = seeded_dashboard_db
    response = _call_real_dashboard(
        endpoint, _real_dashboard_principal(), conn,
    )
    assert response.status_code == 200, response.text
    assert "owner_user_id" not in response.text
    assert "analytics_session_id" not in response.text
    assert "source_event_id" not in response.text
    if endpoint == "overview":
        assert response.json()["metrics"]["observed_sessions"]["value"] == 5


def test_dashboard_api_persists_authorization_denial_to_postgres(seeded_dashboard_db):
    conn, _ = seeded_dashboard_db
    actor = _real_dashboard_principal(roles=["user"])
    response = _call_real_dashboard("overview", actor, conn)
    assert response.status_code == 403
    row = conn.execute(
        """SELECT action,target_type,target_id
             FROM analytics_audit_logs
            WHERE actor_user_id=%s AND target_type='admin_analytics_authorization'
            ORDER BY created_at DESC LIMIT 1""",
        (actor["id"],),
    ).fetchone()
    assert row == {
        "action": "analytics.dashboard.authorization_denied",
        "target_type": "admin_analytics_authorization",
        "target_id": "permission_denied",
    }


def test_dashboard_api_blocks_overlapping_windows_against_postgres(seeded_dashboard_db):
    conn, _ = seeded_dashboard_db
    actor = _real_dashboard_principal()
    first = _call_real_dashboard("overview", actor, conn, period="7d")
    second = _call_real_dashboard("engagement", actor, conn, period="30d")
    assert first.status_code == 200, first.text
    assert second.status_code == 409, second.text
    assert second.json()["detail"] == "overlapping_reporting_window_temporarily_suppressed"


def test_all_dashboard_panels_suppress_metadata_and_metrics_below_k5(verify_analytics_database):
    """A four-user cohort must not leak through metadata or repeated panels."""
    from analytics_service.admin_dashboard import (
        period_bounds, build_data_quality, build_metadata,
    )

    now = datetime.now(timezone.utc)
    conn = psycopg.connect(_DSN, row_factory=dict_row)
    try:
        with conn.transaction():
            _ensure_definitions(conn)
            for _ in range(4):
                _insert_session_materialization(
                    conn, user_id=uuid4(), now=now, value=3
                )
            start, end = period_bounds("7d", now=now)

            sections = {
                "overview": build_overview(conn, start=start, end=end, period="7d"),
                "engagement": build_engagement(conn, start=start, end=end, period="7d"),
                "features": build_features(conn, start=start, end=end, period="7d"),
                "navigation": build_navigation(conn, start=start, end=end, period="7d"),
                "friction": build_friction(conn, start=start, end=end, period="7d"),
                "data_quality": build_data_quality(conn, start=start, end=end, period="7d"),
                "metadata": build_metadata(conn, start=start, end=end, period="7d"),
            }

            for name, section in sections.items():
                metadata = section["metadata"]
                assert metadata["availability_status"] == "suppressed", name
                assert metadata["freshness_status"] == "suppressed", name
                assert metadata["data_as_of"] is None, name
                assert metadata["latest_materialization_published_at"] is None, name
                assert metadata["source_generation"] == {
                    "phase3_timeline_max": None,
                    "phase5_friction_max": None,
                }, name

            assert sections["overview"]["metrics"]["observed_sessions"]["availability_status"] == "suppressed"
            assert sections["data_quality"]["published_session_materializations_in_period"]["availability_status"] == "suppressed"

            today = now.astimezone(timezone.utc).date().isoformat()
            today_row = next(
                item for item in sections["engagement"]["daily_sessions"]
                if item["date"] == today
            )
            assert today_row["availability_status"] == "suppressed"
            assert today_row["value"] is None

            for panel in ("features", "navigation"):
                rows = (
                    sections[panel]["pages"]
                    if panel == "features"
                    else sections[panel]["registered_page_views"]
                )
                market = next(item for item in rows if item["semantic_id"] == "market")
                assert market["availability_status"] == "suppressed"
                assert market["value"] is None
                assert "distinct_users" not in market

            assert "distinct_users" not in str(sections)
            raise _RollbackFixture()
    except _RollbackFixture:
        pass
    finally:
        conn.rollback()
        conn.close()


@pytest.mark.skipif(
    os.getenv("PHASE7_LIVE_LOAD_TEST") != "1",
    reason="run only in the dedicated Phase 7 load-acceptance step",
)
def test_dashboard_concurrency_pool_contention_and_api_latency(seeded_dashboard_db, monkeypatch):
    """Exercise all dashboard routes concurrently through the real bounded PG pool."""
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import ExitStack
    from statistics import median
    from time import perf_counter
    from fastapi.testclient import TestClient
    from analytics_service.api import app
    from analytics_service.db import get_conn
    from analytics_service.identity import current_user
    import analytics_service.db as analytics_db

    monkeypatch.setenv("ANALYTICS_DATABASE_URL", _DSN)
    monkeypatch.setenv("ANALYTICS_EXPECTED_DATABASE_NAME", _EXPECTED)
    monkeypatch.setenv("ANALYTICS_DB_POOL_MIN", "1")
    monkeypatch.setenv("ANALYTICS_DB_POOL_MAX", "2")
    monkeypatch.setenv("ANALYTICS_DB_POOL_TIMEOUT_SECONDS", "1")

    principal = _real_dashboard_principal()
    previous_user = app.dependency_overrides.get(current_user)
    previous_conn = app.dependency_overrides.get(get_conn)
    app.dependency_overrides[current_user] = lambda: principal
    app.dependency_overrides.pop(get_conn, None)

    endpoints = (
        "overview", "engagement", "features", "navigation",
        "friction", "data-quality", "metadata",
    )
    try:
        with TestClient(app) as client:
            pool = analytics_db._POOL
            assert pool is not None
            requests = [endpoints[index % len(endpoints)] for index in range(28)]

            def call(endpoint):
                started = perf_counter()
                response = client.get(
                    f"/analytics/admin/dashboard/{endpoint}?period=30d"
                )
                return response.status_code, (perf_counter() - started) * 1000, response.text

            with ThreadPoolExecutor(max_workers=12) as executor:
                results = list(executor.map(call, requests))

            assert all(status == 200 for status, _latency, _body in results), results
            latencies = sorted(latency for _status, latency, _body in results)
            p50 = latencies[int((len(latencies) - 1) * 0.50)]
            p95 = latencies[int((len(latencies) - 1) * 0.95)]
            p99 = latencies[int((len(latencies) - 1) * 0.99)]
            assert p95 < 3000, {"p50_ms": p50, "p95_ms": p95, "p99_ms": p99}
            assert p99 < 5000, {"p50_ms": p50, "p95_ms": p95, "p99_ms": p99}

            stats = pool.get_stats()
            assert stats.get("requests_waiting", 0) == 0, stats
            assert stats.get("pool_available") == stats.get("pool_size"), stats

            # Exhaust the two-connection pool deliberately. The API must fail
            # closed with a bounded 503 rather than hang or open an unpooled DB
            # connection, then recover after the leases are returned.
            with ExitStack() as stack:
                stack.enter_context(pool.connection(timeout=1))
                stack.enter_context(pool.connection(timeout=1))
                saturated = client.get(
                    "/analytics/admin/dashboard/overview?period=30d"
                )
                assert saturated.status_code == 503, saturated.text
                assert saturated.json()["detail"] == "Analytics service is unavailable"

            recovered = client.get(
                "/analytics/admin/dashboard/overview?period=30d"
            )
            assert recovered.status_code == 200, recovered.text
            final_stats = pool.get_stats()
            assert final_stats.get("requests_waiting", 0) == 0, final_stats
            assert final_stats.get("pool_available") == final_stats.get("pool_size"), final_stats

            print({
                "phase": "phase7_concurrent_dashboard",
                "requests": len(results),
                "concurrency": 12,
                "pool_max": 2,
                "latency_ms": {"p50": round(p50, 2), "p95": round(p95, 2), "p99": round(p99, 2)},
                "pool_saturation": "503_then_recovered",
            })
    finally:
        if previous_user is None:
            app.dependency_overrides.pop(current_user, None)
        else:
            app.dependency_overrides[current_user] = previous_user
        if previous_conn is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = previous_conn


def _insert_dimension_materialization(
    conn, *, user_id, session_id, now, scope, semantic_id, feature_key, value=1
):
    materialization_id = conn.execute(
        """INSERT INTO analytics_feature_materializations
           (owner_user_id,analytics_session_id,entity_scope,entity_id,
            observation_window_start,observation_window_end,knowledge_cutoff,
            source_generations,source_schema_versions,computation_version,
            materialization_version,data_quality,publication_status,computed_at,
            published_at,valid_from)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                   1,%s,'published',%s,%s,%s) RETURNING id""",
        (
            user_id, session_id, scope, f"{session_id}:{semantic_id}",
            now - timedelta(minutes=5), now, now,
            Jsonb({"phase3_timeline": 1, "phase5_friction": 0}),
            Jsonb({"phase3_timeline": "journey-v1"}),
            COMPUTATION_VERSION, Jsonb({"status": "partial"}), now, now, now,
        ),
    ).fetchone()["id"]
    conn.execute(
        """INSERT INTO analytics_feature_values
           (materialization_id,feature_key,definition_version,value,value_type,
            availability_status,reason_code,quality,source_generation_refs)
           VALUES (%s,%s,1,%s,'integer','available',NULL,%s,%s)""",
        (
            materialization_id, feature_key, Jsonb(value),
            Jsonb({"status": "partial"}), Jsonb({"phase3_timeline": 1}),
        ),
    )


def test_complementary_suppression_covers_page_tab_panel_and_target_dimensions(
    verify_analytics_database,
):
    """One small semantic group must also hide its sole otherwise-visible peer."""
    from analytics_service.admin_dashboard import (
        period_bounds, build_features, build_navigation, build_friction,
    )

    now = datetime.now(timezone.utc)
    conn = psycopg.connect(_DSN, row_factory=dict_row)
    try:
        with conn.transaction():
            _ensure_definitions(conn)
            for index in range(5):
                user_id = uuid4()
                session_id = _insert_session_materialization(
                    conn, user_id=user_id, now=now, value=2
                )
                _insert_dimension_materialization(
                    conn, user_id=user_id, session_id=session_id, now=now,
                    scope="tab", semantic_id="holders",
                    feature_key="tab_view_count",
                )
                _insert_dimension_materialization(
                    conn, user_id=user_id, session_id=session_id, now=now,
                    scope="panel", semantic_id="stock_holders_panel",
                    feature_key="panel_view_count",
                )
                _insert_dimension_materialization(
                    conn, user_id=user_id, session_id=session_id, now=now,
                    scope="target", semantic_id="market_search",
                    feature_key="target_repeated_click_burst_count",
                )
                if index < 4:
                    _insert_dimension_materialization(
                        conn, user_id=user_id, session_id=session_id, now=now,
                        scope="page", semantic_id="stock_detail",
                        feature_key="page_feature_view_count",
                    )
                    _insert_dimension_materialization(
                        conn, user_id=user_id, session_id=session_id, now=now,
                        scope="tab", semantic_id="overview",
                        feature_key="tab_view_count",
                    )
                    _insert_dimension_materialization(
                        conn, user_id=user_id, session_id=session_id, now=now,
                        scope="panel", semantic_id="stock_overview_panel",
                        feature_key="panel_view_count",
                    )
                    _insert_dimension_materialization(
                        conn, user_id=user_id, session_id=session_id, now=now,
                        scope="target", semantic_id="market_page_next",
                        feature_key="target_repeated_click_burst_count",
                    )

            start, end = period_bounds("7d", now=now)
            features = build_features(conn, start=start, end=end, period="7d")
            navigation = build_navigation(conn, start=start, end=end, period="7d")
            friction = build_friction(conn, start=start, end=end, period="7d")

            def assert_hidden_pair(items, small_id, otherwise_visible_id):
                by_id = {item["semantic_id"]: item for item in items}
                small = by_id[small_id]
                large = by_id[otherwise_visible_id]
                assert small["availability_status"] == "suppressed"
                assert small["value"] is None
                assert large["availability_status"] == "suppressed"
                assert large["value"] is None
                assert large["reason_code"] == "complementary_suppression"
                assert "distinct_users" not in small
                assert "distinct_users" not in large

            assert_hidden_pair(features["pages"], "stock_detail", "market")
            assert_hidden_pair(features["tabs"], "overview", "holders")
            assert_hidden_pair(features["panels"], "stock_overview_panel", "stock_holders_panel")
            assert_hidden_pair(navigation["registered_tab_views"], "overview", "holders")
            assert_hidden_pair(navigation["registered_panel_views"], "stock_overview_panel", "stock_holders_panel")
            assert_hidden_pair(friction["targets"], "market_page_next", "market_search")
            raise _RollbackFixture()
    except _RollbackFixture:
        pass
    finally:
        conn.rollback()
        conn.close()
