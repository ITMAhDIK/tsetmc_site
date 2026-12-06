"""PostgreSQL integration tests against a dedicated disposable Analytics DB."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

from analytics_service.api import app
from analytics_service.db import get_conn
from analytics_service.identity import current_user
from analytics_service.feature_store.worker import run_once
from analytics_service.feature_store.backfill import cancel_backfill, create_backfill, run_backfill_batch

_DSN = os.getenv("ANALYTICS_TEST_DATABASE_URL", "").strip()
_EXPECTED = os.getenv("ANALYTICS_TEST_DATABASE_NAME", "").strip()

pytestmark = pytest.mark.skipif(
    not _DSN or not _EXPECTED,
    reason="requires a separately named disposable Analytics PostgreSQL database",
)

_PRINCIPALS: dict[str, dict] = {}


@pytest.fixture(scope="module", autouse=True)
def verify_analytics_database():
    if not _DSN or not _EXPECTED:
        pytest.skip("Analytics PostgreSQL database is not configured")
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != _EXPECTED:
            pytest.fail("refusing Analytics integration tests against an unexpected database")
        names = ("analytics_consents", "analytics_consent_history",
                 "analytics_events", "analytics_ingestion_limits",
                 "analytics_audit_logs", "analytics_schema_migrations",
                 "analytics_reconstruction_jobs", "analytics_sessions",
                 "analytics_timeline_entries", "analytics_reconstruction_checkpoints",
                 "analytics_loop_detection_jobs", "analytics_loop_detections",
                 "analytics_loop_occurrences", "analytics_loop_occurrence_entries",
                 "analytics_friction_jobs", "analytics_friction_findings",
                 "analytics_friction_evidence", "analytics_feature_definitions",
                 "analytics_feature_jobs", "analytics_feature_materializations",
                 "analytics_feature_values", "analytics_feature_backfills",
                 "analytics_feature_backfill_checkpoints", "analytics_user_feature_jobs",
                 "analytics_user_feature_contributions", "analytics_user_feature_rollup_state",
                 "analytics_user_feature_dimension_members")
        row = conn.execute(
            "SELECT " + ", ".join(
                f"to_regclass('public.{name}') IS NOT NULL AS {name}" for name in names
            )
        ).fetchone()
        missing = [name for name in names if not row[name]]
        if missing:
            pytest.fail("Analytics migrations are incomplete: " + ", ".join(missing))


@pytest.fixture()
def db(verify_analytics_database):
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            "TRUNCATE TABLE analytics_audit_logs, analytics_ingestion_limits, analytics_events, "
            "analytics_consent_history, analytics_consents, analytics_reconstruction_jobs, "
            "analytics_user_feature_rollup_state, analytics_user_feature_dimension_members, "
            "analytics_user_feature_jobs, analytics_reconstruction_checkpoints, analytics_sessions CASCADE"
        )
        conn.commit()
    yield
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            "TRUNCATE TABLE analytics_audit_logs, analytics_ingestion_limits, analytics_events, "
            "analytics_consent_history, analytics_consents, analytics_reconstruction_jobs, "
            "analytics_user_feature_rollup_state, analytics_user_feature_dimension_members, "
            "analytics_user_feature_jobs, analytics_reconstruction_checkpoints, analytics_sessions CASCADE"
        )
        conn.commit()


@pytest.fixture()
def client(db):
    def database_dependency():
        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            yield conn

    # Use a request-injected override. The real production dependency uses
    # Identity introspection and is tested separately in unit coverage.
    def test_identity(request: Request):
        from fastapi import HTTPException
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if not token or token not in _PRINCIPALS:
            raise HTTPException(status_code=401, detail="authentication required")
        return _PRINCIPALS[token]

    previous_conn = app.dependency_overrides.get(get_conn)
    previous_identity = app.dependency_overrides.get(current_user)
    app.dependency_overrides[get_conn] = database_dependency
    app.dependency_overrides[current_user] = test_identity
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        if previous_conn is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = previous_conn
        if previous_identity is None:
            app.dependency_overrides.pop(current_user, None)
        else:
            app.dependency_overrides[current_user] = previous_identity
        _PRINCIPALS.clear()


def actor(*permissions: str) -> tuple[str, dict]:
    user_id = uuid4()
    session_id = uuid4()
    token = str(uuid4())
    return token, {
        "id": user_id, "session_id": session_id,
        "permissions": list(permissions), "roles": [],
        "user": {"id": user_id, "status": "active"},
        "mfa_enabled": bool(
            {"analytics.users.read", "analytics.retention.manage"} & set(permissions)
        ),
        "mfa_verified_at": (
            __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
            if {"analytics.users.read", "analytics.retention.manage"} & set(permissions)
            else None
        ),
    }


def send_event(client, token: str, event_name: str, path: str, **extra):
    payload = {
        "client_event_id": str(uuid4()),
        "event_name": event_name,
        "page_path": path,
        **extra,
    }
    return client.post(
        "/analytics/events",
        headers={"Authorization": f"Bearer {token}"},
        json={"events": [payload]},
    )


def opt_in(client, token: str):
    response = client.put(
        "/analytics/consent",
        headers={"Authorization": f"Bearer {token}"},
        json={"product_analytics": True},
    )
    assert response.status_code == 200, response.text


def test_consent_ingestion_idempotency_auditing_and_erasure(client, db):
    readiness = client.get("/ready")
    assert readiness.status_code == 200
    assert readiness.json() == {"status": "ready", "service": "analytics"}
    user_token, user = actor()
    admin_token, admin = actor("analytics.users.read", "analytics.read")
    admin["roles"] = ["superadmin"]
    _PRINCIPALS[user_token] = user
    _PRINCIPALS[admin_token] = admin
    headers = {"Authorization": f"Bearer {user_token}"}

    status = client.get("/analytics/consent", headers=headers)
    assert status.status_code == 200
    assert status.json()["consent"]["product_analytics"] is False
    event_id = str(uuid4())
    payload = {"events": [{
        "client_event_id": event_id, "event_name": "page_view",
        "page_path": "/stocks/123456",
    }]}
    assert client.post("/analytics/events", headers=headers, json=payload).status_code == 403

    opt_in(client, user_token)
    first = client.post("/analytics/events", headers=headers, json=payload)
    assert first.status_code == 200
    assert first.json() == {"received": 1, "inserted": 1, "duplicates": 0}
    duplicate = client.post("/analytics/events", headers=headers, json=payload)
    assert duplicate.status_code == 200
    assert duplicate.json() == {"received": 1, "inserted": 0, "duplicates": 1}

    forbidden = client.get(
        f"/analytics/admin/users/{user['id']}/events", headers=headers
    )
    assert forbidden.status_code == 403
    history = client.get(
        f"/analytics/admin/users/{user['id']}/events",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert history.status_code == 200
    assert len(history.json()["events"]) == 1

    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        audit = conn.execute(
            "SELECT action,target_id FROM analytics_audit_logs "
            "WHERE actor_user_id=%s ORDER BY created_at DESC LIMIT 1",
            (admin["id"],),
        ).fetchone()
        assert audit["action"] == "analytics.user_events.read"
        assert audit["target_id"] == str(user["id"])

    with psycopg.connect(_DSN) as conn:
        conn.execute(
            """INSERT INTO analytics_feature_materializations
               (owner_user_id,entity_scope,entity_id,observation_window_start,
                observation_window_end,knowledge_cutoff,source_generations,
                source_schema_versions,computation_version,materialization_version,
                data_quality,publication_status,computed_at,published_at,valid_from)
               VALUES (%s,'user',%s,now(),now(),now(),'{}'::jsonb,'{}'::jsonb,
                       'test-consent-delete',1,'{}'::jsonb,'published',now(),now(),now())""",
            (user["id"],str(user["id"])),
        )
    revoked = client.put(
        "/analytics/consent", headers=headers, json={"product_analytics": False}
    )
    assert revoked.status_code == 200
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_events WHERE user_id=%s",
            (user["id"],),
        ).fetchone()["n"] == 0
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_feature_materializations WHERE owner_user_id=%s",
            (user["id"],),
        ).fetchone()["n"] == 0
        consent_rows = conn.execute(
            "SELECT count(*) AS n FROM analytics_consent_history WHERE user_id=%s",
            (user["id"],),
        ).fetchone()["n"]
        assert consent_rows == 2
        with conn.transaction():
            with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
                # The nested transaction is a savepoint. Let the database error
                # roll back to it before pytest catches the expected exception.
                with conn.transaction():
                    conn.execute(
                        "UPDATE analytics_consent_history SET product_analytics=TRUE WHERE user_id=%s",
                        (user["id"],),
                    )


def test_aggregate_cohort_suppression_and_same_session_paths(client):
    admin_token, admin = actor("analytics.read")
    _PRINCIPALS[admin_token] = admin
    tokens = []
    for index in range(4):
        token, principal = actor()
        tokens.append(token)
        _PRINCIPALS[token] = principal
        opt_in(client, token)
        for path in ("/", "/market", "/stocks/123456",
                     "/", "/market", "/stocks/123456"):
            response = send_event(client, token, "page_view", path)
            assert response.status_code == 200, response.text
        click = send_event(
            client, token, "click", "/stocks/123456",
            x_pct=52.5, y_pct=47.5,
        )
        assert click.status_code == 200, click.text

    suppressed = client.get(
        "/analytics/admin/overview?days=30",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert suppressed.status_code == 200
    assert suppressed.json()["overview"] == {
        "suppressed": True, "minimum_cohort": 5
    }

    token, principal = actor()
    _PRINCIPALS[token] = principal
    opt_in(client, token)
    for path in ("/", "/market", "/stocks/123456",
                 "/", "/market", "/stocks/123456"):
        response = send_event(client, token, "page_view", path)
        assert response.status_code == 200, response.text
    click = send_event(
        client, token, "click", "/stocks/123456",
        x_pct=52.5, y_pct=47.5,
    )
    assert click.status_code == 200, click.text

    overview = client.get(
        "/analytics/admin/overview?days=30",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert overview.status_code == 200
    result = overview.json()["overview"]
    assert result["suppressed"] is False
    assert result["active_users"] == 5

    paths = client.get(
        "/analytics/admin/paths?days=30&max_steps=3",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert paths.status_code == 200
    journey = next(
        item for item in paths.json()["paths"]
        if item["path"] == ["/", "/market", "/stocks/:id"]
    )
    assert journey["users"] == 5
    assert journey["repetitions"] == 10

    heatmap = client.get(
        "/analytics/admin/heatmap",
        params={"page_path": "/stocks/123456", "days": 30},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert heatmap.status_code == 200, heatmap.text
    assert heatmap.json()["page_path"] == "/stocks/:id"
    assert heatmap.json()["cells"] == [{
        "x_bin": 50, "y_bin": 45, "clicks": 5, "users": 5,
    }]



def test_legacy_transfer_is_read_only_compatible_and_idempotent(db):
    source_dsn = os.getenv("SAAS_TEST_DATABASE_URL", "").strip()
    source_name = os.getenv("SAAS_TEST_DATABASE_NAME", "").strip()
    if not source_dsn or not source_name:
        pytest.skip("legacy SaaS test database is not configured")

    from saas_core.auth.repository import create_session, register_password_user
    from saas_core.auth.service import hash_session_token
    from scripts.migrate_legacy_analytics import migrate, source_counts

    username = "phase7_import_" + uuid4().hex[:16]
    with psycopg.connect(source_dsn, row_factory=dict_row) as source:
        actual = source.execute("SELECT current_database() AS name").fetchone()["name"]
        assert actual == source_name
        initial_source_counts = source_counts(source)
        user = register_password_user(
            source, username, "legacy-import-test-password-2026",
            display_name="Legacy Import Test",
        )
        token, _expires = create_session(source, user["id"])
        session_id = source.execute(
            "SELECT id FROM sessions WHERE token_hash=%s",
            (hash_session_token(token),),
        ).fetchone()["id"]
        event_id = uuid4()
        source.execute(
            """INSERT INTO analytics_consents
               (user_id,essential,product_analytics,consent_version,updated_at)
               VALUES (%s,TRUE,TRUE,'v1',now())""",
            (user["id"],),
        )
        source.execute(
            """INSERT INTO analytics_events
               (user_id,session_id,event_name,page_path,occurred_at,metadata,client_event_id)
               VALUES
                 (%s,%s,'page_view','/legacy/:id',now(),'{"source":"legacy-test"}'::jsonb,%s),
                 (%s,%s,'click','/profile/john-doe?email=secret@example.com#private',now(),'{}'::jsonb,NULL)""",
            (user["id"],session_id,event_id,user["id"],session_id),
        )
        source.execute(
            """INSERT INTO admin_audit_logs
               (actor_user_id,action,target_type,target_id)
               VALUES (%s,'analytics.user_events.read','user',%s)""",
            (user["id"],str(user["id"])),
        )
        source.commit()
        source.execute("SET default_transaction_read_only = on")
        source.commit()

        before = source_counts(source)
        assert before["events"] == initial_source_counts["events"] + 2
        assert before["linked_events"] == initial_source_counts["linked_events"] + 2
        with psycopg.connect(_DSN, row_factory=dict_row) as target:
            first = migrate(source, target, batch_size=1)
            second = migrate(source, target, batch_size=1)
            assert first == second
            assert target.execute(
                "SELECT count(*) AS n FROM analytics_events WHERE user_id=%s",
                (user["id"],),
            ).fetchone()["n"] == 2
            assert target.execute(
                "SELECT count(*) AS n FROM analytics_consent_history "
                "WHERE user_id=%s AND source='legacy_import'",
                (user["id"],),
            ).fetchone()["n"] == 1
            assert target.execute(
                "SELECT count(*) AS n FROM analytics_audit_logs "
                "WHERE actor_user_id=%s AND action='analytics.user_events.read'",
                (user["id"],),
            ).fetchone()["n"] == 1
            imported = target.execute(
                "SELECT client_event_id,id FROM analytics_events "
                "WHERE user_id=%s AND event_name='click'",
                (user["id"],),
            ).fetchone()
            assert imported["client_event_id"] == imported["id"]
            imported_path = target.execute(
                "SELECT page_path FROM analytics_events "
                "WHERE user_id=%s AND event_name='click'",
                (user["id"],),
            ).fetchone()
            assert imported_path["page_path"] == "/profile/:id"
            imported_metadata = target.execute(
                "SELECT metadata FROM analytics_events "
                "WHERE user_id=%s AND event_name='page_view'",
                (user["id"],),
            ).fetchone()
            assert imported_metadata["metadata"] == {}

        after = source_counts(source)
        assert after == before



def test_consent_policy_version_rotation_requires_fresh_opt_in(client, db, monkeypatch):
    from analytics_service import api as analytics_api
    from analytics_service import event_time_api

    token, principal = actor()
    _PRINCIPALS[token] = principal
    opt_in(client, token)

    monkeypatch.setattr(analytics_api, "CONSENT_VERSION", "v2")
    monkeypatch.setattr(event_time_api, "CONSENT_VERSION", "v2")
    status = client.get(
        "/analytics/consent",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert status.status_code == 200
    assert status.json()["consent"]["product_analytics"] is False
    assert status.json()["consent"]["consent_stale"] is True

    denied = send_event(client, token, "page_view", "/market")
    assert denied.status_code == 403

    renewed = client.put(
        "/analytics/consent",
        headers={"Authorization": f"Bearer {token}"},
        json={"product_analytics": True},
    )
    assert renewed.status_code == 200
    assert renewed.json()["consent"]["consent_version"] == "v2"
    accepted = send_event(client, token, "page_view", "/market")
    assert accepted.status_code == 200



def test_privileged_retention_purge_is_mfa_gated_and_audited(client, db, monkeypatch):
    user_token, user = actor()
    admin_token, admin = actor("analytics.retention.manage")
    admin["roles"] = ["superadmin"]
    _PRINCIPALS[user_token] = user
    _PRINCIPALS[admin_token] = admin
    opt_in(client, user_token)
    event = send_event(client, user_token, "page_view", "/market")
    assert event.status_code == 200

    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            "UPDATE analytics_events SET occurred_at=now()-interval '31 days' WHERE user_id=%s",
            (user["id"],),
        )
        conn.commit()

    monkeypatch.setenv("SAAS_ANALYTICS_RETENTION_DAYS", "30")
    # The account has permission but an absent/expired MFA proof must still fail closed.
    admin_without_mfa = dict(admin)
    admin_without_mfa["mfa_verified_at"] = None
    _PRINCIPALS["no-mfa"] = admin_without_mfa
    denied = client.delete(
        "/analytics/admin/retention/expired",
        headers={"Authorization": "Bearer no-mfa"},
    )
    assert denied.status_code == 403

    purged = client.delete(
        "/analytics/admin/retention/expired",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert purged.status_code == 200
    assert purged.json()["deleted_events"] == 1
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_events WHERE user_id=%s",
            (user["id"],),
        ).fetchone()["n"] == 0
        audit = conn.execute(
            "SELECT action,target_id FROM analytics_audit_logs WHERE actor_user_id=%s "
            "ORDER BY created_at DESC LIMIT 1",
            (admin["id"],),
        ).fetchone()
        assert audit["action"] == "analytics.retention.purge"
        assert audit["target_id"] == "retention_days=30;deleted=1"



def test_event_ingestion_is_rate_limited_per_user_across_batches(client, db, monkeypatch):
    token, principal = actor()
    _PRINCIPALS[token] = principal
    opt_in(client, token)
    monkeypatch.setenv("ANALYTICS_EVENTS_PER_MINUTE", "60")

    first_batch = {
        "events": [
            {
                "client_event_id": str(uuid4()),
                "event_name": "page_view",
                "page_path": "/market",
            }
            for _ in range(50)
        ]
    }
    second_batch = {
        "events": [
            {
                "client_event_id": str(uuid4()),
                "event_name": "page_view",
                "page_path": "/market",
            }
            for _ in range(10)
        ]
    }
    headers = {"Authorization": f"Bearer {token}"}
    first = client.post("/analytics/events", headers=headers, json=first_batch)
    second = client.post("/analytics/events", headers=headers, json=second_batch)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text

    duplicate = client.post(
        "/analytics/events",
        headers=headers,
        json={"events": [first_batch["events"][0]]},
    )
    assert duplicate.status_code == 200
    assert duplicate.json() == {"received": 1, "inserted": 0, "duplicates": 1}

    overflow = send_event(client, token, "page_view", "/market")
    assert overflow.status_code == 429
    assert overflow.headers["retry-after"] == "60"

    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_events WHERE user_id=%s",
            (principal["id"],),
        ).fetchone()["n"] == 60
        count = conn.execute(
            "SELECT event_count FROM analytics_ingestion_limits WHERE user_id=%s",
            (principal["id"],),
        ).fetchone()["event_count"]
        assert count == 60



def test_funnel_uses_database_event_order_for_equal_timestamps(client, db):
    admin_token, admin = actor("analytics.read")
    _PRINCIPALS[admin_token] = admin
    event_time = "2026-11-27T12:00:00+00:00"

    for index in range(6):
        user_id, session_id = uuid4(), uuid4()
        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            conn.execute(
                """INSERT INTO analytics_consents
                   (user_id,essential,product_analytics,consent_version)
                   VALUES (%s,TRUE,TRUE,'v1')""",
                (user_id,),
            )
            if index == 5:
                event_names = ("click", "page_view")
            else:
                event_names = ("page_view", "click")
            for event_name in event_names:
                conn.execute(
                    """INSERT INTO analytics_events
                       (user_id,session_id,event_name,page_path,occurred_at,client_event_id)
                       VALUES (%s,%s,%s,'/market',%s,%s)""",
                    (user_id,session_id,event_name,event_time,uuid4()),
                )
            conn.commit()

    response = client.get(
        "/analytics/admin/funnel?steps=page_view&steps=click&days=30",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["suppressed"] is False
    assert result["steps"][0]["users"] == 6
    assert result["steps"][1]["users"] == 5


def test_funnel_uses_client_sequence_for_equal_trusted_timestamps(client, db):
    admin_token, admin = actor("analytics.read")
    _PRINCIPALS[admin_token] = admin
    event_time = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    for index in range(6):
        user_id, session_id, instance_id = uuid4(), uuid4(), uuid4()
        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            conn.execute(
                """INSERT INTO analytics_consents
                   (user_id,essential,product_analytics,consent_version)
                   VALUES (%s,TRUE,TRUE,'v1')""", (user_id,)
            )
            # For the sixth user, deliberately insert in reverse delivery order:
            # sequence 2 (click) reaches PostgreSQL before sequence 1 (page_view).
            events = (
                (("click", 2), ("page_view", 1))
                if index == 5 else (("page_view", 1), ("click", 2))
            )
            for event_name, sequence in events:
                conn.execute(
                    """INSERT INTO analytics_events
                       (user_id,session_id,event_name,page_path,occurred_at,received_at,
                        client_event_id,client_instance_id,client_sequence,client_occurred_at,
                        event_schema_version,timestamp_validation_status)
                       VALUES (%s,%s,%s,'/market',%s,%s,%s,%s,%s,%s,1,'trusted')""",
                    (user_id, session_id, event_name, event_time, event_time, uuid4(),
                     instance_id, sequence, event_time),
                )
            conn.commit()

    response = client.get(
        "/analytics/admin/funnel?steps=page_view&steps=click&days=30",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["suppressed"] is False
    assert result["steps"][0]["users"] == 6
    assert result["steps"][1]["users"] == 6


def test_v1_api_returns_event_level_idempotency_acknowledgements(client, db):
    token, principal = actor()
    _PRINCIPALS[token] = principal
    user_id = principal["id"]
    session_id = principal["session_id"]
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            """INSERT INTO analytics_consents
               (user_id,essential,product_analytics,consent_version)
               VALUES (%s,TRUE,TRUE,'v1')""", (user_id,)
        )
        conn.commit()
    event = {
        "client_event_id": str(uuid4()),
        "event_schema_version": 1,
        "client_instance_id": str(uuid4()),
        "client_sequence": 1,
        "client_occurred_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        ).isoformat(),
        "event_name": "page_view",
        "page_path": "/phase-1-api",
    }
    headers = {"Authorization": f"Bearer {token}"}
    first = client.post("/analytics/events", json={"events": [event]}, headers=headers)
    assert first.status_code == 200, first.text
    first_result = first.json()
    assert first_result["event_results"][0]["status"] == "accepted"
    assert first_result["inserted"] == 1

    duplicate = client.post("/analytics/events", json={"events": [event]}, headers=headers)
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["event_results"][0]["status"] == "duplicate"
    assert duplicate.json()["duplicates"] == 1

    changed = {**event, "page_path": "/changed"}
    conflict = client.post("/analytics/events", json={"events": [changed]}, headers=headers)
    assert conflict.status_code == 200, conflict.text
    assert conflict.json()["event_results"][0]["status"] == "conflict"
    assert conflict.json()["event_results"][0]["reason"] == "idempotency_conflict"



def test_semantic_api_accepts_tab_change_and_rejects_private_metadata(client):
    token,principal=actor()
    _PRINCIPALS[token]=principal
    opt_in(client,token)
    now=__import__("datetime").datetime.now(__import__("datetime").timezone.utc)
    interaction_id=uuid4()
    event={"client_event_id":str(uuid4()),"event_schema_version":1,"client_instance_id":str(uuid4()),
           "client_sequence":1,"client_occurred_at":now.isoformat().replace("+00:00","Z"),
           "event_name":"tab_change","page_path":"/stock","page_key":"stock_detail","tab_key":"holders",
           "target_id":"stock_tab_holders","interaction_id":str(interaction_id),
           "metadata":{"source":"user_action"}}
    headers={"Authorization":f"Bearer {token}"}
    response=client.post("/analytics/events",headers=headers,json={"events":[event]})
    assert response.status_code==200
    assert response.json()["event_results"][0]["status"]=="accepted"
    with psycopg.connect(_DSN,row_factory=dict_row) as conn:
        stored=conn.execute(
            """SELECT page_key,tab_key,target_id,interaction_id,metadata
               FROM analytics_events WHERE user_id=%s AND client_event_id=%s""",
            (principal["id"],event["client_event_id"]),
        ).fetchone()
    assert stored["page_key"]=="stock_detail" and stored["tab_key"]=="holders"
    assert stored["target_id"]=="stock_tab_holders" and str(stored["interaction_id"])==str(interaction_id)
    assert stored["metadata"]=={"source":"user_action"}
    rejected={**event,"client_event_id":str(uuid4()),"client_sequence":2,
              "metadata":{"source":"user_action","search_text":"must-not-be-collected"}}
    denied=client.post("/analytics/events",headers=headers,json={"events":[rejected]})
    assert denied.status_code==200 and denied.json()["event_results"][0]["status"]=="rejected"


def _phase3_send_v1(client, token, instance, sequence, event_name, **fields):
    from datetime import datetime, timezone
    event={"client_event_id":str(uuid4()),"event_schema_version":1,
           "client_instance_id":str(instance),"client_sequence":sequence,
           "client_occurred_at":datetime.now(timezone.utc).isoformat().replace("+00:00","Z"),
           "event_name":event_name,"page_path":"/market",**fields}
    response=client.post("/analytics/events",headers={"Authorization":f"Bearer {token}"},
                         json={"events":[event]})
    assert response.status_code==200,response.text
    return event


def test_phase3_outbox_worker_and_paginated_self_timeline(client,db):
    from analytics_service.timeline import run_once
    token,principal=actor()
    _PRINCIPALS[token]=principal
    opt_in(client,token)
    instance,nav,interaction=uuid4(),uuid4(),uuid4()
    _phase3_send_v1(client,token,instance,1,"navigation",page_key="market",navigation_id=str(nav))
    _phase3_send_v1(client,token,instance,2,"page_view",page_key="market",navigation_id=str(nav))
    _phase3_send_v1(client,token,instance,3,"export_start",page_key="shareholders",
                     target_id="screener_export",interaction_id=str(interaction),
                     metadata={"export_type":"xlsx","source":"user_action"})
    pending=client.get("/analytics/timeline",headers={"Authorization":f"Bearer {token}"})
    assert pending.status_code==200 and pending.json()["sessions"]==[]
    with psycopg.connect(_DSN,row_factory=dict_row) as conn:
        assert run_once(conn,"phase3-test-worker") is True
        assert conn.execute("SELECT status FROM analytics_reconstruction_jobs WHERE user_id=%s",
                            (principal["id"],)).fetchone()["status"]=="completed"
        session=conn.execute("SELECT id,event_count FROM analytics_sessions WHERE user_id=%s",
                             (principal["id"],)).fetchone()
        assert session["event_count"]==3
        assert conn.execute("SELECT outcome_status FROM analytics_interactions WHERE analytics_session_id=%s",
                            (session["id"],)).fetchone()["outcome_status"]=="incomplete"
    sessions=client.get("/analytics/timeline",headers={"Authorization":f"Bearer {token}"})
    assert sessions.status_code==200 and len(sessions.json()["sessions"])==1
    sid=sessions.json()["sessions"][0]["analytics_session_id"]
    page=client.get(f"/analytics/timeline/sessions/{sid}?limit=2",
                    headers={"Authorization":f"Bearer {token}"})
    assert page.status_code==200 and len(page.json()["entries"])==2 and page.json()["has_more"]
    assert "metadata" not in page.text and "page_path" not in page.text
    next_page=client.get(f"/analytics/timeline/sessions/{sid}?limit=2&after_position=2",
                         headers={"Authorization":f"Bearer {token}"})
    assert len(next_page.json()["entries"])==1
    stranger,other=actor()
    _PRINCIPALS[stranger]=other
    denied=client.get(f"/analytics/timeline/sessions/{sid}",headers={"Authorization":f"Bearer {stranger}"})
    assert denied.status_code==404


def test_phase3_consent_withdrawal_removes_derived_projection_and_jobs(client,db):
    from analytics_service.timeline import run_once
    token,principal=actor()
    _PRINCIPALS[token]=principal
    opt_in(client,token)
    _phase3_send_v1(client,token,uuid4(),1,"page_view",page_key="market",navigation_id=str(uuid4()))
    with psycopg.connect(_DSN,row_factory=dict_row) as conn:
        assert run_once(conn,"phase3-consent-test") is True
    response=client.put("/analytics/consent",headers={"Authorization":f"Bearer {token}"},
                        json={"product_analytics":False})
    assert response.status_code==200
    with psycopg.connect(_DSN,row_factory=dict_row) as conn:
        for table in ("analytics_events","analytics_reconstruction_jobs","analytics_sessions",
                      "analytics_timeline_entries","analytics_reconstruction_checkpoints"):
            assert conn.execute(f"SELECT count(*) AS n FROM {table} WHERE user_id=%s",
                                (principal["id"],)).fetchone()["n"]==0
        # Phase 5 tables are session-scoped, not user-scoped; the deleted
        # Analytics session must cascade to every friction row.
        for table in ("analytics_friction_jobs","analytics_friction_findings","analytics_friction_evidence"):
            assert conn.execute(f"SELECT count(*) AS n FROM {table}").fetchone()["n"]==0


def test_phase3_late_event_requeues_and_rebuilds_same_projection_idempotently(client,db):
    from datetime import datetime,timezone,timedelta
    from analytics_service.timeline import run_once
    token,principal=actor()
    _PRINCIPALS[token]=principal
    opt_in(client,token)
    instance,nav=uuid4(),uuid4()
    later=datetime.now(timezone.utc)
    # Sequence 2 is delivered first; sequence 1 arrives late with an earlier trusted event time.
    _phase3_send_v1(client,token,instance,2,"page_view",page_key="market",navigation_id=str(nav),
                    client_occurred_at=later.isoformat().replace("+00:00","Z"))
    with psycopg.connect(_DSN,row_factory=dict_row) as conn:
        assert run_once(conn,"phase3-late-test") is True
    earlier=later-timedelta(seconds=10)
    _phase3_send_v1(client,token,instance,1,"tab_view",page_key="stock_detail",tab_key="holders",
                    client_occurred_at=earlier.isoformat().replace("+00:00","Z"))
    with psycopg.connect(_DSN,row_factory=dict_row) as conn:
        assert run_once(conn,"phase3-late-test") is True
        assert conn.execute("SELECT count(*) AS n FROM analytics_timeline_entries").fetchone()["n"]==2
        assert conn.execute("SELECT count(DISTINCT source_event_id) AS n FROM analytics_timeline_entries").fetchone()["n"]==2
        ordered=conn.execute(
            "SELECT event_name,client_sequence,sequence_gap_before FROM analytics_timeline_entries ORDER BY timeline_position"
        ).fetchall()
        assert [row["client_sequence"] for row in ordered]==[1,2]
        assert [row["event_name"] for row in ordered]==["tab_view","page_view"]
        assert not any(row["sequence_gap_before"] for row in ordered)
        assert conn.execute("SELECT status FROM analytics_reconstruction_jobs").fetchone()["status"]=="completed"



def test_phase5_detects_click_burst_and_associates_only_valid_phase4_context(client, db):
    from analytics_service.timeline import run_once as reconstruct
    from analytics_service.loop_worker import run_once as detect_loops
    from analytics_service.friction.worker import run_once as detect_friction
    token, principal = actor()
    _PRINCIPALS[token] = principal
    opt_in(client, token)
    instance = uuid4()
    events = [
        ("tab_change", {"page_key":"stock_detail","tab_key":"overview","target_id":"stock_tab_overview",
                        "interaction_id":str(uuid4()),"metadata":{"source":"user_action"},"page_path":"/stock"}),
        ("click", {"page_key":"stock_detail","target_id":"stock_tab_holders",
                   "metadata":{"source":"user_action"},"page_path":"/stock"}),
        ("click", {"page_key":"stock_detail","target_id":"stock_tab_holders",
                   "metadata":{"source":"user_action"},"page_path":"/stock"}),
        ("click", {"page_key":"stock_detail","target_id":"stock_tab_holders",
                   "metadata":{"source":"user_action"},"page_path":"/stock"}),
        ("tab_change", {"page_key":"stock_detail","tab_key":"holders","target_id":"stock_tab_holders",
                        "interaction_id":str(uuid4()),"metadata":{"source":"user_action"},"page_path":"/stock"}),
        ("tab_change", {"page_key":"stock_detail","tab_key":"overview","target_id":"stock_tab_overview",
                        "interaction_id":str(uuid4()),"metadata":{"source":"user_action"},"page_path":"/stock"}),
        ("tab_change", {"page_key":"stock_detail","tab_key":"holders","target_id":"stock_tab_holders",
                        "interaction_id":str(uuid4()),"metadata":{"source":"user_action"},"page_path":"/stock"}),
        ("tab_change", {"page_key":"stock_detail","tab_key":"overview","target_id":"stock_tab_overview",
                        "interaction_id":str(uuid4()),"metadata":{"source":"user_action"},"page_path":"/stock"}),
        ("tab_change", {"page_key":"stock_detail","tab_key":"holders","target_id":"stock_tab_holders",
                        "interaction_id":str(uuid4()),"metadata":{"source":"user_action"},"page_path":"/stock"}),
    ]
    for sequence, (name, fields) in enumerate(events, 1):
        _phase3_send_v1(client, token, instance, sequence, name, **fields)
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        assert reconstruct(conn, "phase5-reconstruction-worker") is True
        assert detect_loops(conn, "phase5-loop-worker") is True
        assert detect_friction(conn, "phase5-friction-worker") is True
        finding = conn.execute(
            """SELECT friction_id,classification,severity,occurrence_count,
                      source_timeline_generation,source_loop_generation,
                      (SELECT count(*) FROM analytics_friction_evidence e
                       WHERE e.friction_id=f.friction_id AND e.evidence_type='event') AS event_evidence,
                      (SELECT count(*) FROM analytics_friction_evidence e
                       WHERE e.friction_id=f.friction_id AND e.evidence_type='loop') AS loop_evidence
               FROM analytics_friction_findings f
               WHERE analytics_session_id=(SELECT id FROM analytics_sessions WHERE user_id=%s)""",
            (principal["id"],),
        ).fetchone()
        assert finding is not None
        assert finding["classification"] == "candidate"
        assert finding["severity"] == "low"
        assert finding["occurrence_count"] == 3
        assert finding["event_evidence"] == 3
        assert finding["loop_evidence"] == 1
        assert finding["source_loop_generation"] == finding["source_timeline_generation"]
        session_id = conn.execute(
            "SELECT id FROM analytics_sessions WHERE user_id=%s", (principal["id"],)
        ).fetchone()["id"]
        feature_job = conn.execute(
            """INSERT INTO analytics_feature_jobs
               (analytics_session_id,source_timeline_generation,source_friction_generation,
                computation_version)
               VALUES (%s,%s,%s,'retention-invalidation-test') RETURNING id""",
            (session_id,finding["source_timeline_generation"],finding["source_timeline_generation"]),
        ).fetchone()
        feature_materialization_id = conn.execute(
            """INSERT INTO analytics_feature_materializations
               (owner_user_id,analytics_session_id,entity_scope,entity_id,
                observation_window_start,observation_window_end,knowledge_cutoff,
                source_generations,source_schema_versions,computation_version,
                materialization_version,data_quality,publication_status,computed_at,
                published_at,valid_from)
               VALUES (%s,%s,'session',%s,now(),now(),now(),
                       jsonb_build_object('phase3_timeline',%s,'phase5_friction',%s),
                       '{}'::jsonb,'retention-invalidation-test',1,'{}'::jsonb,
                       'published',now(),now(),now()) RETURNING id""",
            (principal["id"],session_id,str(session_id),
             finding["source_timeline_generation"],finding["source_timeline_generation"]),
        ).fetchone()["id"]

    signals = client.get("/analytics/friction/me/signals",
                         headers={"Authorization": f"Bearer {token}"})
    assert signals.status_code == 200, signals.text
    assert len(signals.json()["items"]) == 1
    assert "source_event_id" not in signals.text and "metadata" not in signals.text
    session_view = client.get(
        f"/analytics/friction/me/sessions/{session_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert session_view.status_code == 200
    stranger, other = actor()
    _PRINCIPALS[stranger] = other
    denied = client.get(
        f"/analytics/friction/me/sessions/{session_id}",
        headers={"Authorization": f"Bearer {stranger}"},
    )
    assert denied.status_code == 404

    # A Phase 4 rebuild invalidates old Phase 5 loop context and requeues the
    # independent friction projection at the same Phase 3 generation.
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            """UPDATE analytics_loop_detection_jobs SET status='pending',available_at=now()
               WHERE analytics_session_id=%s""", (session_id,)
        )
        conn.commit()
        assert detect_loops(conn, "phase4-rebuild-worker") is True
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_friction_findings WHERE analytics_session_id=%s",
            (session_id,),
        ).fetchone()["n"] == 0
        queued = conn.execute(
            """SELECT status,source_loop_generation FROM analytics_friction_jobs
               WHERE analytics_session_id=%s""", (session_id,)
        ).fetchone()
        assert queued["status"] == "pending"
        assert queued["source_loop_generation"] == 9
        assert detect_friction(conn, "phase5-rebuild-worker") is True
        rebuilt = conn.execute(
            """SELECT f.classification,f.source_loop_generation,
                      (SELECT count(*) FROM analytics_friction_evidence e
                       WHERE e.friction_id=f.friction_id AND e.evidence_type='loop') AS loop_evidence
               FROM analytics_friction_findings f WHERE f.analytics_session_id=%s""",
            (session_id,),
        ).fetchone()
        assert rebuilt["classification"] == "candidate"
        assert rebuilt["source_loop_generation"] == 9
        assert rebuilt["loop_evidence"] == 1

    from analytics_service.service import purge_expired_events
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            """UPDATE analytics_events SET occurred_at=now()-interval '60 days'
               WHERE user_id=%s AND event_name='click'""",
            (principal["id"],),
        )
        conn.commit()
        assert purge_expired_events(conn, retention_days=30) == 3
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_friction_findings WHERE analytics_session_id=%s",
            (session_id,),
        ).fetchone()["n"] == 0
        invalid = conn.execute(
            """SELECT status,last_error_code FROM analytics_friction_jobs
               WHERE analytics_session_id=%s""",
            (session_id,),
        ).fetchone()
        assert invalid["status"] == "failed"
        assert invalid["last_error_code"] == "source_timeline_invalidated"
        feature_state = conn.execute(
            "SELECT publication_status,freshness_status FROM analytics_feature_materializations WHERE id=%s",
            (feature_materialization_id,),
        ).fetchone()
        assert feature_state == {"publication_status":"invalidated","freshness_status":"invalidated"}
        feature_job_state = conn.execute(
            "SELECT status,last_error_code FROM analytics_feature_jobs WHERE id=%s",
            (feature_job["id"],),
        ).fetchone()
        assert feature_job_state == {"status":"cancelled","last_error_code":"source_timeline_invalidated"}


def test_phase5_worker_claims_distinct_jobs_and_reclaims_expired_lease(client, db):
    from concurrent.futures import ThreadPoolExecutor
    from analytics_service.friction.worker import claim_job, LEASE_SECONDS
    sessions = []
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        for _ in range(2):
            user_id, identity_session = uuid4(), uuid4()
            analytics_session = uuid4()
            conn.execute(
                """INSERT INTO analytics_consents(user_id,essential,product_analytics,consent_version)
                   VALUES (%s,TRUE,TRUE,'v1')""", (user_id,)
            )
            conn.execute(
                """INSERT INTO analytics_sessions
                   (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                    session_policy_version,reconstruction_status,reconstruction_version,event_count)
                   VALUES (%s,%s,%s,now(),now(),'open_unknown','identity-session-v1/no-inactivity-timeout',
                           'trusted','journey-v1',0)""",
                (analytics_session,user_id,identity_session),
            )
            conn.execute(
                """INSERT INTO analytics_reconstruction_checkpoints
                   (user_id,identity_session_id,processed_generation,reconstruction_version)
                   VALUES (%s,%s,1,'journey-v1')""", (user_id,identity_session)
            )
            conn.execute(
                """INSERT INTO analytics_friction_jobs
                   (analytics_session_id,source_timeline_generation,status)
                   VALUES (%s,1,'pending')""", (analytics_session,)
            )
            sessions.append(analytics_session)
        conn.commit()

    def claim(worker):
        with psycopg.connect(_DSN, row_factory=dict_row) as connection:
            return claim_job(connection, worker)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(claim, ["friction-a","friction-b"]))
    assert first and second
    assert first["id"] != second["id"]

    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        assert claim_job(conn, "no-free-job") is None
        lease = conn.execute(
            """SELECT EXTRACT(EPOCH FROM (lease_expires_at-now())) AS seconds
               FROM analytics_friction_jobs WHERE analytics_session_id=%s""",
            (sessions[0],),
        ).fetchone()
        assert lease["seconds"] >= LEASE_SECONDS - 5
        conn.execute(
            """UPDATE analytics_friction_jobs SET lease_expires_at=now()-interval '1 second'
               WHERE analytics_session_id=%s""", (sessions[0],)
        )
        conn.commit()
        reclaimed = claim_job(conn, "lease-owner-restart")
        assert reclaimed is not None
        assert reclaimed["analytics_session_id"] == sessions[0]
        assert reclaimed["attempts"] == 2


def test_loop_worker_materializes_idempotent_session_scoped_results(client, db):
    from datetime import datetime, timedelta, timezone
    from uuid import uuid5, NAMESPACE_URL
    from analytics_service.loop_worker import run_once

    token, principal = actor()
    _PRINCIPALS[token] = principal
    opt_in(client, token)
    user_id = principal["id"]
    identity_session_id = uuid4()
    analytics_session_id = uuid5(
        NAMESPACE_URL,
        f"tloomberg-analytics-session:{user_id}:{identity_session_id}",
    )
    instance_id = uuid4()
    base = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)
    tabs = ["overview", "holders", "overview", "holders", "overview", "holders"]

    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            """INSERT INTO analytics_sessions
               (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                session_policy_version,reconstruction_status,reconstruction_version,event_count)
               VALUES (%s,%s,%s,%s,%s,'open_unknown','identity-session-v1/no-inactivity-timeout',
                       'trusted','journey-v1',7)""",
            (analytics_session_id,user_id,identity_session_id,base,base+timedelta(seconds=60)),
        )
        for index, tab in enumerate(tabs, 1):
            occurred = base + timedelta(seconds=index * 10)
            source_id = uuid4()
            conn.execute(
                """INSERT INTO analytics_events
                   (id,user_id,session_id,event_name,page_path,occurred_at,received_at,
                    client_event_id,client_instance_id,client_sequence,client_occurred_at,
                    event_schema_version,timestamp_validation_status,page_key,tab_key)
                   VALUES (%s,%s,%s,'tab_change','/stock',%s,%s,%s,%s,%s,%s,1,'trusted',
                           'stock_detail',%s)""",
                (source_id,user_id,identity_session_id,occurred,occurred,uuid4(),
                 instance_id,index,occurred,tab),
            )
            conn.execute(
                """INSERT INTO analytics_timeline_entries
                   (analytics_session_id,source_event_id,user_id,identity_session_id,
                    client_instance_id,event_name,page_key,tab_key,effective_event_time,
                    received_at,event_order,client_sequence,timeline_position,chronology_status,
                    sequence_gap_before,description_code,reconstruction_version,entry_status)
                   VALUES (%s,%s,%s,%s,%s,'tab_change','stock_detail',%s,%s,%s,%s,%s,%s,
                           'trusted',FALSE,'tab_change','journey-v1','observed')""",
                (analytics_session_id,source_id,user_id,identity_session_id,instance_id,
                 tab,occurred,occurred,index,index,index),
            )
        # Keep one recent non-navigation source event so retention must
        # invalidate the old projection while the session itself still exists.
        recent = datetime.now(timezone.utc)
        conn.execute(
            """INSERT INTO analytics_events
               (user_id,session_id,event_name,page_path,occurred_at,received_at,
                client_event_id,client_instance_id,client_sequence,client_occurred_at,
                event_schema_version,timestamp_validation_status)
               VALUES (%s,%s,'click','/stock',%s,%s,%s,%s,7,%s,1,'trusted')""",
            (user_id,identity_session_id,recent,recent,uuid4(),instance_id,recent),
        )
        conn.execute(
            """INSERT INTO analytics_reconstruction_checkpoints
               (user_id,identity_session_id,processed_generation,last_event_order,reconstruction_version)
               VALUES (%s,%s,1,6,'journey-v1')""",
            (user_id,identity_session_id),
        )
        conn.execute(
            """INSERT INTO analytics_loop_detection_jobs
               (analytics_session_id,source_generation,status)
               VALUES (%s,1,'pending')""",
            (analytics_session_id,),
        )
        conn.commit()

        assert run_once(conn, "phase4-test-worker", max_entries=100) is True
        first = conn.execute(
            """SELECT loop_id,pattern_hash,classification,occurrence_count
               FROM analytics_loop_detections WHERE analytics_session_id=%s""",
            (analytics_session_id,),
        ).fetchall()
        assert first
        assert any(row["classification"] == "confirmed" and row["occurrence_count"] == 3 for row in first)

        # A completed job is not claimed again; a deliberate replay is coalesced
        # and replaces, rather than duplicates, the deterministic projection.
        conn.execute(
            """UPDATE analytics_loop_detection_jobs
               SET status='pending',available_at=now() WHERE analytics_session_id=%s""",
            (analytics_session_id,),
        )
        conn.commit()
        assert run_once(conn, "phase4-test-worker", max_entries=100) is True
        second = conn.execute(
            """SELECT loop_id,pattern_hash,classification,occurrence_count
               FROM analytics_loop_detections WHERE analytics_session_id=%s""",
            (analytics_session_id,),
        ).fetchall()
        assert [(r["loop_id"],r["pattern_hash"],r["classification"],r["occurrence_count"]) for r in first] == [
            (r["loop_id"],r["pattern_hash"],r["classification"],r["occurrence_count"]) for r in second
        ]

    own = client.get(
        f"/analytics/loops/sessions/{analytics_session_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert own.status_code == 200, own.text
    assert own.json()["processing"]["status"] == "completed"

    other_token, other = actor()
    _PRINCIPALS[other_token] = other
    denied = client.get(
        f"/analytics/loops/sessions/{analytics_session_id}",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert denied.status_code == 404

    # Retention removes the old tab-change events but leaves the recent click.
    # Old loop detections must be invalidated before the timeline rebuild runs.
    from analytics_service.service import purge_expired_events
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            """UPDATE analytics_events SET occurred_at=now()-interval '60 days'
               WHERE user_id=%s AND event_name='tab_change'""",
            (user_id,),
        )
        conn.commit()
        assert purge_expired_events(conn, retention_days=30) == 6
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_loop_detections WHERE analytics_session_id=%s",
            (analytics_session_id,),
        ).fetchone()["n"] == 0
        invalidated = conn.execute(
            """SELECT status,last_error_code FROM analytics_loop_detection_jobs
               WHERE analytics_session_id=%s""",
            (analytics_session_id,),
        ).fetchone()
        assert invalidated["status"] == "failed"
        assert invalidated["last_error_code"] == "source_timeline_invalidated"
        reconstruction = conn.execute(
            """SELECT status FROM analytics_reconstruction_jobs
               WHERE user_id=%s AND identity_session_id=%s""",
            (user_id,identity_session_id),
        ).fetchone()
        assert reconstruction["status"] == "pending"



def test_phase5_process_crash_during_materialization_rolls_back_and_recovers(client, db):
    """Kill the real PostgreSQL backend while _persist is writing evidence.

    The transaction must leave no partial finding/evidence. The expired lease
    must then be claimable by a replacement worker and materialize exactly once.
    """
    import os
    import subprocess
    import sys
    import time
    from analytics_service.timeline import run_once as reconstruct

    token, principal = actor()
    _PRINCIPALS[token] = principal
    opt_in(client, token)
    instance = uuid4()
    for sequence in range(1, 4):
        _phase3_send_v1(
            client, token, instance, sequence, "click",
            page_key="market", target_id="market_search",
            metadata={"source": "user_action"},
        )
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        assert reconstruct(conn, "phase5-crash-reconstruction") is True
        session_id = conn.execute(
            "SELECT id FROM analytics_sessions WHERE user_id=%s", (principal["id"],)
        ).fetchone()["id"]
        conn.execute("""
            CREATE OR REPLACE FUNCTION phase5_test_pause_evidence_insert()
            RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN PERFORM pg_sleep(30); RETURN NEW; END $$;
        """)
        conn.execute("""
            CREATE TRIGGER phase5_test_pause_evidence
            BEFORE INSERT ON analytics_friction_evidence
            FOR EACH ROW EXECUTE FUNCTION phase5_test_pause_evidence_insert()
        """)
        conn.commit()

    dsn = _DSN + ("&" if "?" in _DSN else "?") + "application_name=phase5_crash_worker"
    env = dict(os.environ, ANALYTICS_TEST_DATABASE_URL=dsn)
    child_code = (
        "import os, psycopg; from psycopg.rows import dict_row; "
        "from analytics_service.friction.worker import run_once; "
        "conn=psycopg.connect(os.environ['ANALYTICS_TEST_DATABASE_URL'], row_factory=dict_row); "
        "run_once(conn, 'phase5-crash-worker'); conn.close()"
    )
    child = subprocess.Popen([sys.executable, "-c", child_code], env=env)
    backend_pid = None
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            with psycopg.connect(_DSN, row_factory=dict_row) as conn:
                backend = conn.execute(
                    """SELECT pid FROM pg_stat_activity
                       WHERE application_name='phase5_crash_worker'
                         AND wait_event='PgSleep' AND state='active'
                       LIMIT 1"""
                ).fetchone()
                if backend:
                    backend_pid = backend["pid"]
                    assert conn.execute(
                        "SELECT pg_terminate_backend(%s) AS terminated", (backend_pid,)
                    ).fetchone()["terminated"] is True
                    break
            if child.poll() is not None:
                pytest.fail("worker exited before entering the materialization transaction")
            time.sleep(0.1)
        assert backend_pid is not None, "worker never reached the injected in-transaction pause"
        child.wait(timeout=15)
        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            assert conn.execute(
                "SELECT count(*) AS n FROM analytics_friction_findings WHERE analytics_session_id=%s",
                (session_id,),
            ).fetchone()["n"] == 0
            assert conn.execute(
                "SELECT count(*) AS n FROM analytics_friction_evidence e "
                "JOIN analytics_friction_findings f USING (friction_id) "
                "WHERE f.analytics_session_id=%s", (session_id,),
            ).fetchone()["n"] == 0
            job = conn.execute(
                "SELECT status,attempts FROM analytics_friction_jobs WHERE analytics_session_id=%s",
                (session_id,),
            ).fetchone()
            assert job["status"] == "running" and job["attempts"] == 1
            conn.execute("DROP TRIGGER phase5_test_pause_evidence ON analytics_friction_evidence")
            conn.execute("DROP FUNCTION phase5_test_pause_evidence_insert()")
            conn.execute(
                """UPDATE analytics_friction_jobs
                   SET lease_expires_at=now()-interval '1 second',available_at=now()
                   WHERE analytics_session_id=%s""", (session_id,),
            )
            conn.commit()
            from analytics_service.friction.worker import run_once as recover
            assert recover(conn, "phase5-replacement-worker") is True
            completed = conn.execute(
                "SELECT status,attempts FROM analytics_friction_jobs WHERE analytics_session_id=%s",
                (session_id,),
            ).fetchone()
            assert completed["status"] == "completed" and completed["attempts"] == 2
            finding = conn.execute(
                """SELECT f.friction_id,f.occurrence_count,
                          count(e.id)::integer AS evidence_count
                   FROM analytics_friction_findings f
                   LEFT JOIN analytics_friction_evidence e USING (friction_id)
                   WHERE f.analytics_session_id=%s
                   GROUP BY f.friction_id,f.occurrence_count""", (session_id,),
            ).fetchone()
            assert finding is not None
            assert finding["occurrence_count"] == 3 and finding["evidence_count"] == 3
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            conn.execute("DROP TRIGGER IF EXISTS phase5_test_pause_evidence ON analytics_friction_evidence")
            conn.execute("DROP FUNCTION IF EXISTS phase5_test_pause_evidence_insert()")
            conn.commit()


def test_phase5_postgres_worker_load_100k_events_four_concurrent_workers(client, db):
    """Exercise 100k persisted timeline entries through four real DB workers."""
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic
    from analytics_service.friction.worker import run_once

    sessions = []
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        for bucket in range(4):
            user_id, identity_session_id, analytics_session_id, instance_id = (
                uuid4(), uuid4(), uuid4(), uuid4()
            )
            conn.execute(
                """INSERT INTO analytics_consents(user_id,essential,product_analytics,consent_version)
                   VALUES (%s,TRUE,TRUE,'v1')""", (user_id,),
            )
            conn.execute(
                """INSERT INTO analytics_sessions
                   (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                    session_policy_version,reconstruction_status,reconstruction_version,event_count)
                   VALUES (%s,%s,%s,now(),now(),'open_unknown',
                           'identity-session-v1/no-inactivity-timeout','trusted','journey-v1',25000)""",
                (analytics_session_id,user_id,identity_session_id),
            )
            conn.execute(
                """INSERT INTO analytics_reconstruction_checkpoints
                   (user_id,identity_session_id,processed_generation,reconstruction_version)
                   VALUES (%s,%s,1,'journey-v1')""", (user_id,identity_session_id),
            )
            conn.execute(
                """INSERT INTO analytics_friction_jobs
                   (analytics_session_id,source_timeline_generation,status)
                   VALUES (%s,1,'pending')""", (analytics_session_id,),
            )
            sessions.append((bucket,user_id,identity_session_id,analytics_session_id,instance_id))
        conn.execute(
            """CREATE TEMP TABLE phase5_load_sessions(
                 bucket integer PRIMARY KEY,user_id uuid,identity_session_id uuid,
                 analytics_session_id uuid,client_instance_id uuid) ON COMMIT PRESERVE ROWS"""
        )
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO phase5_load_sessions VALUES (%s,%s,%s,%s,%s)", sessions,
            )
        conn.execute("""
            WITH source AS (
              SELECT g, s.bucket, s.user_id, s.identity_session_id,
                     s.analytics_session_id, s.client_instance_id,
                     now()-interval '1 day'+g*interval '3 seconds' AS event_at
              FROM generate_series(1,100000) AS g
              JOIN phase5_load_sessions s ON s.bucket=((g-1)/25000)
            ), inserted AS (
              INSERT INTO analytics_events
                (id,user_id,session_id,event_name,page_path,occurred_at,received_at,
                 metadata,client_event_id,client_instance_id,client_sequence,
                 client_occurred_at,event_schema_version,timestamp_validation_status,
                 page_key,target_id)
              SELECT gen_random_uuid(),user_id,identity_session_id,'click','/market',
                     event_at,event_at,'{"source":"user_action"}'::jsonb,
                     gen_random_uuid(),client_instance_id,g-bucket*25000,event_at,
                     1,'trusted','market','market_search'
              FROM source
              RETURNING id,user_id,session_id,client_instance_id,client_sequence,
                        occurred_at,event_order
            )
            INSERT INTO analytics_timeline_entries
              (analytics_session_id,source_event_id,user_id,identity_session_id,
               client_instance_id,event_name,page_key,target_id,effective_event_time,
               received_at,event_order,client_sequence,timeline_position,
               chronology_status,sequence_gap_before,description_code,
               reconstruction_version,entry_status)
            SELECT s.analytics_session_id,i.id,i.user_id,i.session_id,
                   i.client_instance_id,'click','market','market_search',
                   i.occurred_at,i.occurred_at,i.event_order,i.client_sequence,
                   i.client_sequence,'trusted',FALSE,'click','journey-v1','observed'
            FROM inserted i JOIN phase5_load_sessions s ON s.user_id=i.user_id
        """)
        conn.commit()

    def process(worker_number):
        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            return run_once(conn, f"phase5-load-worker-{worker_number}", max_entries=30000)

    started = monotonic()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(process, range(4)))
    elapsed = monotonic() - started
    assert results == [True, True, True, True]
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        states = conn.execute(
            "SELECT status,count(*)::integer AS n FROM analytics_friction_jobs "
            "GROUP BY status ORDER BY status"
        ).fetchall()
        assert states == [{"status":"completed","n":4}]
        assert conn.execute("SELECT count(*) AS n FROM analytics_timeline_entries").fetchone()["n"] == 100000
        assert conn.execute("SELECT count(*) AS n FROM analytics_friction_findings").fetchone()["n"] == 0
        plan = conn.execute(
            """EXPLAIN (ANALYZE,BUFFERS)
               SELECT id,client_instance_id,client_sequence,timeline_position
               FROM analytics_timeline_entries
               WHERE analytics_session_id=%s
               ORDER BY client_instance_id,client_sequence,timeline_position
               LIMIT 30001""", (sessions[0][3],),
        ).fetchall()
        plan_text = " ".join(row["QUERY PLAN"] for row in plan)
        assert "Execution Time" in plan_text
    assert elapsed < 120, f"100k PostgreSQL worker load exceeded 120s: {elapsed:.2f}s"

def test_feature_definition_discovery_and_self_scoped_session_lookup(client, db):
    response = client.get("/analytics/features/definitions")
    assert response.status_code == 200
    payload = response.json()
    keys = {item["feature_key"] for item in payload["items"]}
    assert "session_navigation_count" in keys
    assert "session_active_duration_seconds" in keys
    assert "session_confirmed_loop_count" in keys

    token, principal = actor()
    _PRINCIPALS[token] = principal
    foreign_session = uuid4()
    foreign_user = uuid4()
    with psycopg.connect(_DSN) as conn:
        conn.execute(
            """INSERT INTO analytics_sessions
               (id,user_id,identity_session_id,started_at,last_activity_at,
                session_policy_version,reconstruction_status,reconstruction_version,event_count)
               VALUES (%s,%s,%s,now(),now(),'identity-session-v1/no-inactivity-timeout',
                       'trusted','journey-v1',0)""",
            (foreign_session,foreign_user,uuid4()),
        )
    missing = client.get(
        f"/analytics/features/me/sessions/{uuid4()}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert missing.status_code == 404
    idor = client.get(
        f"/analytics/features/me/sessions/{foreign_session}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert idor.status_code == 404


def test_feature_worker_publishes_atomically_and_refreshes_for_phase5_generation(client, db):
    user_id, identity_session_id, session_id = uuid4(), uuid4(), uuid4()
    token = str(uuid4())
    _PRINCIPALS[token] = {
        "id": user_id, "session_id": uuid4(), "permissions": [], "roles": [],
        "user": {"id": user_id, "status": "active"},
        "mfa_enabled": False, "mfa_verified_at": None,
    }
    now = datetime.now(timezone.utc)
    client_instance_id, event_id, client_event_id = uuid4(), uuid4(), uuid4()
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            "INSERT INTO analytics_consents(user_id,product_analytics,consent_version) VALUES (%s,TRUE,'v1')",
            (user_id,),
        )
        conn.execute(
            """INSERT INTO analytics_sessions
               (id,user_id,identity_session_id,started_at,last_activity_at,ended_at,
                session_status,session_policy_version,reconstruction_status,
                reconstruction_version,event_count)
               VALUES (%s,%s,%s,%s,%s,%s,'ended_observed',
                       'identity-session-v1/no-inactivity-timeout','trusted','journey-v1',1)""",
            (session_id,user_id,identity_session_id,now,now,now),
        )
        conn.execute(
            """INSERT INTO analytics_reconstruction_checkpoints
               (user_id,identity_session_id,processed_generation,last_event_order,
                reconstruction_version,processed_at)
               VALUES (%s,%s,1,1,'journey-v1',%s)""",
            (user_id,identity_session_id,now),
        )
        event = conn.execute(
            """INSERT INTO analytics_events
               (id,user_id,session_id,event_name,page_path,occurred_at,received_at,
                client_event_id,client_instance_id,client_sequence,client_occurred_at,
                event_schema_version,timestamp_validation_status,page_key)
               VALUES (%s,%s,%s,'page_view','/market',%s,%s,%s,%s,1,%s,1,'trusted','market')
               RETURNING event_order""",
            (event_id,user_id,identity_session_id,now,now,client_event_id,client_instance_id,now),
        ).fetchone()
        conn.execute(
            """INSERT INTO analytics_timeline_entries
               (analytics_session_id,source_event_id,user_id,identity_session_id,
                client_instance_id,event_name,page_key,effective_event_time,received_at,
                event_order,client_sequence,timeline_position,chronology_status,
                description_code,reconstruction_version,entry_status)
               VALUES (%s,%s,%s,%s,%s,'page_view','market',%s,%s,%s,1,1,
                       'trusted','page_view','journey-v1','observed')""",
            (session_id,event_id,user_id,identity_session_id,client_instance_id,
             now,now,event["event_order"]),
        )

    with psycopg.connect(_DSN, autocommit=True, row_factory=dict_row) as conn:
        date_from, date_to = now - timedelta(days=1), now + timedelta(days=1)
        dry = create_backfill(conn,date_from,date_to,dry_run=True,requested_by=user_id)
        dry_state = run_backfill_batch(conn,dry["id"],batch_size=10)
        assert dry_state["status"] == "completed"
        assert dry_state["processed_sessions"] == 1
        assert conn.execute("SELECT count(*) AS n FROM analytics_feature_jobs").fetchone()["n"] == 0

        cancelled = create_backfill(conn,date_from,date_to,dry_run=True,requested_by=user_id)
        assert cancel_backfill(conn,cancelled["id"])["status"] == "cancelled"

        actual = create_backfill(conn,date_from,date_to,dry_run=False,requested_by=user_id)
        actual_state = run_backfill_batch(conn,actual["id"],batch_size=10)
        assert actual_state["status"] == "completed"
        assert actual_state["processed_sessions"] == 1
        queued = conn.execute(
            "SELECT checkpoint FROM analytics_feature_jobs WHERE analytics_session_id=%s",
            (session_id,),
        ).fetchone()
        assert queued["checkpoint"] == {"backfill_id":str(actual["id"])}

    assert run_once(_DSN, owner="phase6-test-worker") is True
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        jobs = conn.execute(
            "SELECT status,source_friction_generation FROM analytics_feature_jobs WHERE analytics_session_id=%s",
            (session_id,),
        ).fetchall()
        assert jobs == [{"status":"completed","source_friction_generation":0}]
        materialization = conn.execute(
            """SELECT id,source_generations FROM analytics_feature_materializations
               WHERE analytics_session_id=%s AND entity_scope='session'
                 AND publication_status='published'""", (session_id,),
        ).fetchone()
        assert materialization["source_generations"] == {"phase3_timeline":1}
        values = {
            row["feature_key"]: row for row in conn.execute(
                "SELECT feature_key,value,availability_status FROM analytics_feature_values WHERE materialization_id=%s",
                (materialization["id"],),
            ).fetchall()
        }
        assert values["session_unique_page_count"]["value"] == 1
        assert values["session_active_duration_seconds"]["availability_status"] == "unavailable"
        assert values["session_confirmed_loop_count"]["availability_status"] == "unavailable"

    response = client.get(
        f"/analytics/features/me/sessions/{session_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert response.json()["materialization"]["freshness_status"] == "fresh"

    with psycopg.connect(_DSN) as conn:
        conn.execute(
            """INSERT INTO analytics_friction_jobs
               (analytics_session_id,source_timeline_generation,status)
               VALUES (%s,1,'completed')""",
            (session_id,),
        )
    assert run_once(_DSN, owner="phase6-test-worker") is True
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        jobs = conn.execute(
            "SELECT status,source_friction_generation FROM analytics_feature_jobs WHERE analytics_session_id=%s ORDER BY id",
            (session_id,),
        ).fetchall()
        assert jobs == [
            {"status":"completed","source_friction_generation":0},
            {"status":"completed","source_friction_generation":1},
        ]
        current = conn.execute(
            """SELECT id,source_generations FROM analytics_feature_materializations
               WHERE analytics_session_id=%s AND entity_scope='session'
                 AND publication_status='published'""", (session_id,),
        ).fetchone()
        assert current["source_generations"] == {"phase3_timeline":1,"phase5_friction":1}
        friction_value = conn.execute(
            """SELECT v.value,v.availability_status FROM analytics_feature_values v
               WHERE v.materialization_id=%s AND v.feature_key='session_repeated_click_burst_count'""",
            (current["id"],),
        ).fetchone()
        assert friction_value == {"value":0,"availability_status":"available"}


def test_phase0_to_phase6_real_event_to_feature_store_pipeline(client, db):
    """Exercise the real producer-to-projection chain without synthetic source rows.

    Phase 0 consent/event contract -> Phase 1 event-time ingestion ->
    Phase 2 semantic identifiers -> Phase 3 timeline -> Phase 4 loop evidence ->
    Phase 5 friction findings -> Phase 6 feature materialization.
    """
    from analytics_service.timeline import run_once as reconstruct
    from analytics_service.loop_worker import run_once as detect_loops
    from analytics_service.friction.worker import run_once as detect_friction
    from analytics_service.feature_store.worker import run_once as materialize_features

    token, principal = actor()
    _PRINCIPALS[token] = principal
    opt_in(client, token)

    instance = uuid4()
    events = [
        ("tab_change", {
            "page_key": "stock_detail", "tab_key": "overview",
            "target_id": "stock_tab_overview", "interaction_id": str(uuid4()),
            "metadata": {"source": "user_action"}, "page_path": "/stock",
        }),
        ("click", {
            "page_key": "stock_detail", "target_id": "stock_tab_holders",
            "metadata": {"source": "user_action"}, "page_path": "/stock",
        }),
        ("click", {
            "page_key": "stock_detail", "target_id": "stock_tab_holders",
            "metadata": {"source": "user_action"}, "page_path": "/stock",
        }),
        ("click", {
            "page_key": "stock_detail", "target_id": "stock_tab_holders",
            "metadata": {"source": "user_action"}, "page_path": "/stock",
        }),
        ("tab_change", {
            "page_key": "stock_detail", "tab_key": "holders",
            "target_id": "stock_tab_holders", "interaction_id": str(uuid4()),
            "metadata": {"source": "user_action"}, "page_path": "/stock",
        }),
        ("tab_change", {
            "page_key": "stock_detail", "tab_key": "overview",
            "target_id": "stock_tab_overview", "interaction_id": str(uuid4()),
            "metadata": {"source": "user_action"}, "page_path": "/stock",
        }),
        ("tab_change", {
            "page_key": "stock_detail", "tab_key": "holders",
            "target_id": "stock_tab_holders", "interaction_id": str(uuid4()),
            "metadata": {"source": "user_action"}, "page_path": "/stock",
        }),
        ("tab_change", {
            "page_key": "stock_detail", "tab_key": "overview",
            "target_id": "stock_tab_overview", "interaction_id": str(uuid4()),
            "metadata": {"source": "user_action"}, "page_path": "/stock",
        }),
        ("tab_change", {
            "page_key": "stock_detail", "tab_key": "holders",
            "target_id": "stock_tab_holders", "interaction_id": str(uuid4()),
            "metadata": {"source": "user_action"}, "page_path": "/stock",
        }),
    ]
    accepted = []
    for sequence, (event_name, fields) in enumerate(events, 1):
        accepted.append(
            _phase3_send_v1(client, token, instance, sequence, event_name, **fields)
        )

    # Phase 0/1 idempotency: redelivery of an identical client event is not a
    # second source observation and must not inflate any downstream feature.
    duplicate = client.post(
        "/analytics/events",
        headers={"Authorization": f"Bearer {token}"},
        json={"events": [accepted[0]]},
    )
    assert duplicate.status_code == 200, duplicate.text
    assert duplicate.json()["inserted"] == 0
    assert duplicate.json()["duplicates"] == 1

    # Phase 3 consumes the accepted event stream and creates the canonical
    # timeline. No timeline/session rows are inserted by this test.
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        assert reconstruct(conn, "phase0-6-reconstruction") is True
        session = conn.execute(
            """SELECT s.id,s.event_count,s.session_status,s.reconstruction_status,
                      c.processed_generation
               FROM analytics_sessions s
               JOIN analytics_reconstruction_checkpoints c
                 ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
               WHERE s.user_id=%s""",
            (principal["id"],),
        ).fetchone()
        assert session is not None
        session_id = session["id"]
        assert session["event_count"] == len(events)
        generation = int(session["processed_generation"])
        assert generation == len(events)
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_timeline_entries WHERE analytics_session_id=%s",
            (session_id,),
        ).fetchone()["n"] == len(events)

        # Phase 4 consumes only the Phase 3 projection.
        assert detect_loops(conn, "phase0-6-loop-detection") is True
        loop_job = conn.execute(
            """SELECT status,source_generation FROM analytics_loop_detection_jobs
               WHERE analytics_session_id=%s""",
            (session_id,),
        ).fetchone()
        assert loop_job == {"status": "completed", "source_generation": generation}
        loop_count = conn.execute(
            """SELECT count(*) AS n FROM analytics_loop_detections
               WHERE analytics_session_id=%s AND source_generation=%s""",
            (session_id, generation),
        ).fetchone()["n"]
        assert loop_count >= 1

        # Phase 5 consumes the current Phase 3 timeline and Phase 4 context.
        assert detect_friction(conn, "phase0-6-friction") is True
        friction_job = conn.execute(
            """SELECT status,source_timeline_generation,source_loop_generation
               FROM analytics_friction_jobs WHERE analytics_session_id=%s""",
            (session_id,),
        ).fetchone()
        assert friction_job == {
            "status": "completed",
            "source_timeline_generation": generation,
            "source_loop_generation": generation,
        }
        findings = conn.execute(
            """SELECT classification,severity,occurrence_count,source_timeline_generation,
                      source_loop_generation
               FROM analytics_friction_findings WHERE analytics_session_id=%s
               AND signal_code='repeated_click_burst'""",
            (session_id,),
        ).fetchall()
        assert len(findings) == 1
        assert findings[0]["classification"] == "candidate"
        assert findings[0]["severity"] == "low"
        assert findings[0]["occurrence_count"] == 3
        assert findings[0]["source_timeline_generation"] == generation
        assert findings[0]["source_loop_generation"] == generation

    # Phase 6 discovers/enqueues the current source generations itself, then
    # materializes only those durable Phase 3/5 projections.
    assert materialize_features(_DSN, owner="phase0-6-feature-store") is True

    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        feature_job = conn.execute(
            """SELECT status,source_timeline_generation,source_friction_generation,
                      computation_version
               FROM analytics_feature_jobs WHERE analytics_session_id=%s
               ORDER BY id DESC LIMIT 1""",
            (session_id,),
        ).fetchone()
        assert feature_job["status"] == "completed"
        assert feature_job["source_timeline_generation"] == generation
        assert feature_job["source_friction_generation"] == generation

        materialization = conn.execute(
            """SELECT id,source_generations,publication_status,freshness_status
               FROM analytics_feature_materializations
               WHERE analytics_session_id=%s AND entity_scope='session'
               ORDER BY materialization_version DESC LIMIT 1""",
            (session_id,),
        ).fetchone()
        assert materialization is not None
        assert materialization["publication_status"] == "published"
        assert materialization["freshness_status"] == "fresh"
        assert materialization["source_generations"] == {
            "phase3_timeline": generation, "phase5_friction": generation,
        }
        values = {
            row["feature_key"]: row
            for row in conn.execute(
                """SELECT feature_key,value,availability_status,reason_code,quality
                   FROM analytics_feature_values WHERE materialization_id=%s""",
                (materialization["id"],),
            ).fetchall()
        }
        assert values["session_unique_page_count"]["value"] == 1
        assert values["session_unique_tab_count"]["value"] == 2
        assert values["session_repeated_click_burst_count"]["value"] == 1
        assert values["session_friction_occurrence_count"]["value"] == 3
        assert values["session_unique_friction_target_count"]["value"] == 1
        # The global Phase 4 gate remains BLOCKED: loop evidence can inform
        # Phase 5 context, but Phase 6 must not publish loop metrics as verified.
        assert values["session_confirmed_loop_count"]["value"] is None
        assert values["session_confirmed_loop_count"]["availability_status"] == "unavailable"
        assert values["session_active_duration_seconds"]["value"] is None
        assert values["session_active_duration_seconds"]["availability_status"] == "unavailable"

    # The next worker pass consumes the durable user-rollup job created by session publication.
    assert materialize_features(_DSN, owner="phase0-6-user-rollup") is True
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        user_materialization=conn.execute(
            """SELECT id,freshness_status FROM analytics_feature_materializations
               WHERE owner_user_id=%s AND entity_scope='user' AND publication_status='published'
               ORDER BY materialization_version DESC LIMIT 1""",(principal["id"],),
        ).fetchone()
        assert user_materialization is not None
        assert user_materialization["freshness_status"]=="fresh"
        user_values={
            row["feature_key"]:row for row in conn.execute(
                "SELECT feature_key,value,availability_status FROM analytics_feature_values WHERE materialization_id=%s",
                (user_materialization["id"],),
            ).fetchall()
        }
        assert user_values["user_observed_session_count"]["value"]==1
        assert user_values["user_observed_event_count"]["value"]==len(events)
        assert user_values["user_unique_page_count"]["value"]==1
        assert user_values["user_unique_tab_count"]["value"]==2
        assert user_values["user_repeated_click_candidate_count"]["value"]==3

    # The self-scoped read API exposes the published version and its provenance.
    response = client.get(
        f"/analytics/features/me/sessions/{session_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["materialization"]["freshness_status"] == "fresh"
    user_features=client.get("/analytics/features/me",headers={"Authorization":f"Bearer {token}"})
    assert user_features.status_code==200
    assert user_features.json()["entity_scope"]=="user"
    assert user_features.json()["materialization"]["freshness_status"]=="fresh"
    stranger, other = actor()
    _PRINCIPALS[stranger] = other
    denied = client.get(
        f"/analytics/features/me/sessions/{session_id}",
        headers={"Authorization": f"Bearer {stranger}"},
    )
    assert denied.status_code == 404

    # A new Phase 3 generation must stale the longitudinal rollup. The user
    # worker waits until a matching replacement session contribution is published.
    from analytics_service.feature_store.user_rollups import claim_user_job, enqueue_user_rollup, process_user_job
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            """UPDATE analytics_reconstruction_checkpoints SET processed_generation=%s
               WHERE user_id=%s AND identity_session_id=(
                 SELECT identity_session_id FROM analytics_sessions WHERE id=%s)""",
            (generation+1,principal["id"],session_id),
        )
        enqueue_user_rollup(conn,principal["id"])
    stale_response=client.get("/analytics/features/me",headers={"Authorization":f"Bearer {token}"})
    assert stale_response.status_code==200
    assert stale_response.json()["materialization"]["freshness_status"]=="stale"
    assert all(item["value"] is None for item in stale_response.json()["features"])

    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        pending_user_job=claim_user_job(conn,"phase0-6-stale-user-worker")
        assert pending_user_job is not None
        assert process_user_job(conn,pending_user_job,"phase0-6-stale-user-worker") is False
        state=conn.execute(
            "SELECT status,last_error_code FROM analytics_user_feature_jobs WHERE user_id=%s",
            (principal["id"],),
        ).fetchone()
        assert state=={"status":"pending","last_error_code":"session_contributions_pending"}

    # Rebuild the session contribution first, then refresh the user rollup.
    assert materialize_features(_DSN,owner="phase0-6-session-replay") is True
    assert materialize_features(_DSN,owner="phase0-6-user-replay") is True
    with psycopg.connect(_DSN,row_factory=dict_row) as conn:
        contribution=conn.execute(
            """SELECT source_timeline_generation,count(*) OVER() AS n
               FROM analytics_user_feature_contributions WHERE user_id=%s""",(principal["id"],)
        ).fetchone()
        assert contribution["source_timeline_generation"]==generation+1
        assert contribution["n"]==1
        latest=conn.execute(
            """SELECT id,freshness_status FROM analytics_feature_materializations
               WHERE owner_user_id=%s AND entity_scope='user' AND publication_status='published'
               ORDER BY materialization_version DESC LIMIT 1""",(principal["id"],)
        ).fetchone()
        assert latest["freshness_status"]=="fresh"
        latest_values={
            row["feature_key"]:row for row in conn.execute(
                "SELECT feature_key,value,availability_status FROM analytics_feature_values WHERE materialization_id=%s",
                (latest["id"],),
            ).fetchall()
        }
        assert latest_values["user_observed_session_count"]["value"]==1
        assert latest_values["user_observed_event_count"]["value"]==len(events)
        assert latest_values["user_repeated_click_candidate_count"]["availability_status"]=="unavailable"

    # Arbitrary mid-session point-in-time snapshots are computed from Phase 3.
    # A late-arriving click is excluded before its receive time and included after it.
    with psycopg.connect(_DSN,row_factory=dict_row) as conn:
        late_event=conn.execute(
            """SELECT id FROM analytics_timeline_entries
               WHERE analytics_session_id=%s AND event_name='click'
               ORDER BY timeline_position DESC LIMIT 1""",(session_id,),
        ).fetchone()
        assert late_event is not None
        conn.execute(
            "UPDATE analytics_timeline_entries SET received_at=now()+interval '1 hour' WHERE id=%s",
            (late_event["id"],),
        )
    as_of=datetime.now(timezone.utc)+timedelta(hours=2)
    known_before=datetime.now(timezone.utc)+timedelta(minutes=30)
    before=client.get(
        f"/analytics/features/me/sessions/{session_id}",
        headers={"Authorization":f"Bearer {token}"},
        params={"as_of":as_of.isoformat(),"known_at":known_before.isoformat()},
    )
    after=client.get(
        f"/analytics/features/me/sessions/{session_id}",
        headers={"Authorization":f"Bearer {token}"},
        params={"as_of":as_of.isoformat(),"known_at":as_of.isoformat()},
    )
    assert before.status_code==200,before.text
    assert after.status_code==200,after.text
    before_features={x["feature_key"]:x for x in before.json()["features"]}
    after_features={x["feature_key"]:x for x in after.json()["features"]}
    assert before.json()["materialization"]["publication_status"]=="ephemeral"
    assert before_features["session_feature_interaction_count"]["value"]+1 == after_features["session_feature_interaction_count"]["value"]
    assert before_features["session_repeated_click_burst_count"]["availability_status"]=="unavailable"




def test_phase6_session_and_user_job_claims_are_concurrency_safe_and_recover_expired_leases(db):
    from concurrent.futures import ThreadPoolExecutor
    from analytics_service.feature_store.worker import claim_job
    from analytics_service.feature_store.user_rollups import claim_user_job

    user_id, session_id, identity_session_id = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            "INSERT INTO analytics_consents(user_id,product_analytics,consent_version) VALUES (%s,TRUE,'v1')",
            (user_id,),
        )
        conn.execute(
            """INSERT INTO analytics_sessions
               (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                session_policy_version,reconstruction_status,reconstruction_version,event_count)
               VALUES (%s,%s,%s,%s,%s,'ended_observed',
                       'identity-session-v1/no-inactivity-timeout','trusted','journey-v1',1)""",
            (session_id,user_id,identity_session_id,now,now),
        )
        conn.execute(
            """INSERT INTO analytics_reconstruction_checkpoints
               (user_id,identity_session_id,processed_generation,last_event_order,reconstruction_version)
               VALUES (%s,%s,1,1,'journey-v1')""",
            (user_id,identity_session_id),
        )
        conn.execute(
            """INSERT INTO analytics_feature_jobs
               (analytics_session_id,source_timeline_generation,source_friction_generation,computation_version)
               VALUES (%s,1,0,'behavioral-feature-store-v1')""",
            (session_id,),
        )
        conn.execute(
            "INSERT INTO analytics_user_feature_jobs(user_id,requested_generation,status) VALUES (%s,1,'pending')",
            (user_id,),
        )

    def claim_session(owner):
        with psycopg.connect(_DSN, autocommit=True, row_factory=dict_row) as conn:
            return claim_job(conn, owner)

    def claim_user(owner):
        with psycopg.connect(_DSN, autocommit=True, row_factory=dict_row) as conn:
            return claim_user_job(conn, owner)

    with ThreadPoolExecutor(max_workers=2) as pool:
        session_claims = list(pool.map(claim_session, ("session-worker-a", "session-worker-b")))
    claimed_session = [item for item in session_claims if item is not None]
    assert len(claimed_session) == 1
    session_job_id = claimed_session[0]["id"]
    with psycopg.connect(_DSN, autocommit=True, row_factory=dict_row) as conn:
        conn.execute(
            "UPDATE analytics_feature_jobs SET lease_expires_at=now()-interval '1 second' WHERE id=%s",
            (session_job_id,),
        )
        reclaimed_session = claim_job(conn, "session-worker-restart")
        assert reclaimed_session["id"] == session_job_id
        assert reclaimed_session["attempts"] == 2
        assert reclaimed_session["lease_owner"] == "session-worker-restart"

    with ThreadPoolExecutor(max_workers=2) as pool:
        user_claims = list(pool.map(claim_user, ("user-worker-a", "user-worker-b")))
    claimed_user = [item for item in user_claims if item is not None]
    assert len(claimed_user) == 1
    with psycopg.connect(_DSN, autocommit=True, row_factory=dict_row) as conn:
        conn.execute(
            "UPDATE analytics_user_feature_jobs SET lease_expires_at=now()-interval '1 second' WHERE user_id=%s",
            (user_id,),
        )
        reclaimed_user = claim_user_job(conn, "user-worker-restart")
        assert reclaimed_user["user_id"] == user_id
        assert reclaimed_user["attempts"] == 2
        assert reclaimed_user["lease_owner"] == "user-worker-restart"


def test_phase6_session_publication_rejects_a_lost_lease(db):
    from analytics_service.feature_store.worker import FeatureSourceStale, _publish

    user_id, session_id, identity_session_id = uuid4(), uuid4(), uuid4()
    owner = "expired-feature-worker"
    now = datetime.now(timezone.utc)
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            "INSERT INTO analytics_consents(user_id,product_analytics,consent_version) VALUES (%s,TRUE,'v1')",
            (user_id,),
        )
        conn.execute(
            """INSERT INTO analytics_sessions
               (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                session_policy_version,reconstruction_status,reconstruction_version,event_count)
               VALUES (%s,%s,%s,%s,%s,'ended_observed',
                       'identity-session-v1/no-inactivity-timeout','trusted','journey-v1',0)""",
            (session_id,user_id,identity_session_id,now,now),
        )
        conn.execute(
            """INSERT INTO analytics_reconstruction_checkpoints
               (user_id,identity_session_id,processed_generation,last_event_order,reconstruction_version)
               VALUES (%s,%s,1,0,'journey-v1')""",
            (user_id,identity_session_id),
        )
        conn.execute(
            """INSERT INTO analytics_feature_jobs
               (analytics_session_id,source_timeline_generation,source_friction_generation,
                computation_version,status,lease_owner,lease_expires_at)
               VALUES (%s,1,0,'behavioral-feature-store-v1','running',%s,now()-interval '1 second')""",
            (session_id,owner),
        )
        job=conn.execute(
            "SELECT * FROM analytics_feature_jobs WHERE analytics_session_id=%s",(session_id,)
        ).fetchone()
        session=conn.execute(
            "SELECT id,user_id,identity_session_id FROM analytics_sessions WHERE id=%s",(session_id,)
        ).fetchone()
        with pytest.raises(FeatureSourceStale,match="feature_job_lease_lost"):
            _publish(conn,job,owner,session,[],{"phase3_timeline":1})


def test_phase6_user_rollup_publication_rolls_back_and_recovers_after_worker_crash(db):
    from analytics_service.feature_store.user_rollups import claim_user_job, process_user_job

    user_id, session_id, identity_session_id = uuid4(), uuid4(), uuid4()
    owner = "user-rollup-crashed-worker"
    now = datetime.now(timezone.utc)
    with psycopg.connect(_DSN, autocommit=True, row_factory=dict_row) as conn:
        conn.execute(
            "INSERT INTO analytics_consents(user_id,product_analytics,consent_version) VALUES (%s,TRUE,'v1')",
            (user_id,),
        )
        conn.execute(
            """INSERT INTO analytics_sessions
               (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                session_policy_version,reconstruction_status,reconstruction_version,event_count)
               VALUES (%s,%s,%s,%s,%s,'ended_observed',
                       'identity-session-v1/no-inactivity-timeout','trusted','journey-v1',5)""",
            (session_id,user_id,identity_session_id,now,now),
        )
        conn.execute(
            """INSERT INTO analytics_user_feature_contributions
               (analytics_session_id,user_id,session_started_at,session_last_activity_at,
                source_timeline_generation,source_friction_generation,event_count,page_keys,
                tab_keys,panel_keys,feature_view_count,interaction_count,
                repeated_click_candidate_count,friction_available,quality_status)
               VALUES (%s,%s,%s,%s,1,0,5,ARRAY['market']::text[],
                       ARRAY['overview']::text[],ARRAY[]::text[],0,1,0,FALSE,'valid')""",
            (session_id,user_id,now,now),
        )
        conn.execute(
            "INSERT INTO analytics_user_feature_jobs(user_id,requested_generation,status) VALUES (%s,1,'pending')",
            (user_id,),
        )
        job=claim_user_job(conn,owner)
        assert job is not None
        conn.execute(
            """CREATE OR REPLACE FUNCTION analytics_test_fail_user_feature_value()
               RETURNS trigger LANGUAGE plpgsql AS $$
               BEGIN
                 IF NEW.feature_key='user_observed_event_count' THEN
                   RAISE EXCEPTION 'injected_phase6_user_rollup_failure';
                 END IF;
                 RETURN NEW;
               END; $$"""
        )
        conn.execute(
            """CREATE TRIGGER analytics_test_fail_user_feature_value_trigger
               BEFORE INSERT ON analytics_feature_values
               FOR EACH ROW EXECUTE FUNCTION analytics_test_fail_user_feature_value()"""
        )
        with pytest.raises(psycopg.Error,match="injected_phase6_user_rollup_failure"):
            process_user_job(conn,job,owner)
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_feature_materializations WHERE owner_user_id=%s AND entity_scope='user'",
            (user_id,),
        ).fetchone()["n"] == 0
        conn.execute("DROP TRIGGER analytics_test_fail_user_feature_value_trigger ON analytics_feature_values")
        conn.execute("DROP FUNCTION analytics_test_fail_user_feature_value()")
        conn.execute(
            "UPDATE analytics_user_feature_jobs SET lease_expires_at=now()-interval '1 second' WHERE user_id=%s",
            (user_id,),
        )
        with pytest.raises(RuntimeError,match="user_feature_job_lease_lost"):
            process_user_job(conn,job,owner)
        recovered=claim_user_job(conn,"user-rollup-recovery-worker")
        assert recovered is not None
        assert recovered["attempts"] == 2
        assert process_user_job(conn,recovered,"user-rollup-recovery-worker") is True
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_feature_materializations WHERE owner_user_id=%s AND entity_scope='user' AND publication_status='published'",
            (user_id,),
        ).fetchone()["n"] == 1


def test_phase6_backfill_resumes_from_durable_cursor_after_interruption(db):
    from analytics_service.feature_store.backfill import resume_backfill

    user_id=uuid4()
    now=datetime.now(timezone.utc)
    with psycopg.connect(_DSN,row_factory=dict_row) as conn:
        conn.execute(
            "INSERT INTO analytics_consents(user_id,product_analytics,consent_version) VALUES (%s,TRUE,'v1')",
            (user_id,),
        )
        for offset in range(3):
            session_id,identity_session_id=uuid4(),uuid4()
            started=now+timedelta(seconds=offset)
            conn.execute(
                """INSERT INTO analytics_sessions
                   (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                    session_policy_version,reconstruction_status,reconstruction_version,event_count)
                   VALUES (%s,%s,%s,%s,%s,'ended_observed',
                           'identity-session-v1/no-inactivity-timeout','trusted','journey-v1',1)""",
                (session_id,user_id,identity_session_id,started,started),
            )
            conn.execute(
                """INSERT INTO analytics_reconstruction_checkpoints
                   (user_id,identity_session_id,processed_generation,last_event_order,reconstruction_version)
                   VALUES (%s,%s,1,1,'journey-v1')""",
                (user_id,identity_session_id),
            )
        backfill=create_backfill(
            conn,now-timedelta(days=1),now+timedelta(days=1),dry_run=False,requested_by=user_id
        )
        first=run_backfill_batch(conn,backfill["id"],batch_size=1)
        assert first["status"]=="running"
        assert first["processed_sessions"]==1
        resumed=resume_backfill(conn,backfill["id"])
        assert resumed["status"]=="pending"
        second=run_backfill_batch(conn,backfill["id"],batch_size=1)
        assert second["processed_sessions"]==2
        final=run_backfill_batch(conn,backfill["id"],batch_size=1)
        assert final["status"]=="completed"
        assert final["processed_sessions"]==3
        assert conn.execute("SELECT count(*) AS n FROM analytics_feature_jobs").fetchone()["n"]==3


def test_phase6_metrics_endpoint_is_token_protected_and_exports_only_aggregates(client, db, monkeypatch):
    monkeypatch.setenv("ANALYTICS_METRICS_TOKEN","test-only-metrics-secret")
    path="/analytics/internal/metrics"
    assert client.get(path).status_code==404
    assert client.get(path,headers={"Authorization":"Bearer wrong"}).status_code==404
    response=client.get(path,headers={"Authorization":"Bearer test-only-metrics-secret"})
    assert response.status_code==200
    assert "analytics_feature_worker_pending_jobs 0.000000" in response.text
    assert "analytics_user_feature_worker_failed_jobs 0.000000" in response.text
    assert "analytics_feature_materializations_stale 0.000000" in response.text
    assert "user_id" not in response.text
    assert "session_id" not in response.text


def test_phase6_incremental_user_rollup_state_tracks_replacements_and_deletes(db):
    user_id=uuid4()
    now=datetime.now(timezone.utc)
    sessions=[(uuid4(),uuid4()) for _ in range(2)]
    with psycopg.connect(_DSN,row_factory=dict_row) as conn:
        conn.execute(
            "INSERT INTO analytics_consents(user_id,product_analytics,consent_version) VALUES (%s,TRUE,'v1')",
            (user_id,),
        )
        for session_id,identity_session_id in sessions:
            conn.execute(
                """INSERT INTO analytics_sessions
                   (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                    session_policy_version,reconstruction_status,reconstruction_version,event_count)
                   VALUES (%s,%s,%s,%s,%s,'ended_observed',
                           'identity-session-v1/no-inactivity-timeout','trusted','journey-v1',5)""",
                (session_id,user_id,identity_session_id,now,now),
            )
            conn.execute(
                """INSERT INTO analytics_user_feature_contributions
                   (analytics_session_id,user_id,session_started_at,session_last_activity_at,
                    session_start_day,source_timeline_generation,source_friction_generation,event_count,
                    page_keys,tab_keys,panel_keys,feature_view_count,interaction_count,
                    repeated_click_candidate_count,friction_available,quality_status)
                   VALUES (%s,%s,%s,%s,%s,CASE WHEN %s=%s THEN 3 ELSE 5 END,CASE WHEN %s=%s THEN 2 ELSE 4 END,5,ARRAY['market']::text[],
                           ARRAY['overview']::text[],ARRAY['panel-a']::text[],0,1,0,FALSE,'valid')""",
                (session_id,user_id,now,now,now.date(),session_id,sessions[0][0],session_id,sessions[0][0]),
            )
        state=conn.execute(
            "SELECT session_count,event_count,interaction_count FROM analytics_user_feature_rollup_state WHERE user_id=%s",
            (user_id,),
        ).fetchone()
        assert state=={"session_count":2,"event_count":10,"interaction_count":2}
        generations=conn.execute(
            "SELECT max_timeline_generation,max_friction_generation FROM analytics_user_feature_rollup_state WHERE user_id=%s",
            (user_id,),
        ).fetchone()
        assert generations=={"max_timeline_generation":5,"max_friction_generation":4}
        conn.execute(
            """UPDATE analytics_user_feature_contributions
               SET event_count=6,source_timeline_generation=1,source_friction_generation=0,
                   page_keys=ARRAY['market','portfolio']::text[],
                   tab_keys=ARRAY['overview','watchlist']::text[],
                   panel_keys=ARRAY['panel-a','panel-b']::text[]
               WHERE analytics_session_id=%s""",
            (sessions[1][0],),
        )
        generations=conn.execute(
            "SELECT max_timeline_generation,max_friction_generation FROM analytics_user_feature_rollup_state WHERE user_id=%s",
            (user_id,),
        ).fetchone()
        assert generations=={"max_timeline_generation":3,"max_friction_generation":2}
        conn.execute("DELETE FROM analytics_user_feature_contributions WHERE analytics_session_id=%s",(sessions[0][0],))
        state=conn.execute(
            """SELECT session_count,event_count,interaction_count,partial_session_count,
                      friction_covered_session_count
               FROM analytics_user_feature_rollup_state WHERE user_id=%s""",(user_id,),
        ).fetchone()
        assert state=={
            "session_count":1,"event_count":6,"interaction_count":1,
            "partial_session_count":0,"friction_covered_session_count":0,
        }
        generations=conn.execute(
            "SELECT max_timeline_generation,max_friction_generation FROM analytics_user_feature_rollup_state WHERE user_id=%s",
            (user_id,),
        ).fetchone()
        assert generations=={"max_timeline_generation":1,"max_friction_generation":0}
        rows=conn.execute(
            """SELECT dimension,count(*)::bigint AS n
               FROM analytics_user_feature_dimension_members WHERE user_id=%s GROUP BY dimension""",
            (user_id,),
        ).fetchall()
        counts={row["dimension"]:row["n"] for row in rows}
        assert counts=={"page":2,"tab":2,"panel":2,"session_start_day":1}


def test_phase4_process_crash_during_materialization_rolls_back_and_recovers(client, db):
    """Terminate PostgreSQL during loop occurrence persistence and recover by lease."""
    import os
    import subprocess
    import sys
    import time
    from datetime import datetime, timedelta, timezone
    from analytics_service.loop_worker import run_once

    token, principal = actor()
    _PRINCIPALS[token] = principal
    opt_in(client, token)
    user_id = principal["id"]
    identity_session_id = uuid4()
    analytics_session_id = uuid4()
    instance_id = uuid4()
    base = datetime.now(timezone.utc) - timedelta(minutes=5)
    tabs = ["overview", "holders", "overview", "holders", "overview", "holders"]

    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            """INSERT INTO analytics_sessions
               (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                session_policy_version,reconstruction_status,reconstruction_version,event_count)
               VALUES (%s,%s,%s,%s,%s,'open_unknown',
                       'identity-session-v1/no-inactivity-timeout','trusted','journey-v1',6)""",
            (analytics_session_id,user_id,identity_session_id,base,base+timedelta(seconds=60)),
        )
        for index, tab in enumerate(tabs, 1):
            occurred = base + timedelta(seconds=index * 10)
            source_id = uuid4()
            event = conn.execute(
                """INSERT INTO analytics_events
                   (id,user_id,session_id,event_name,page_path,occurred_at,received_at,
                    client_event_id,client_instance_id,client_sequence,client_occurred_at,
                    event_schema_version,timestamp_validation_status,page_key,tab_key)
                   VALUES (%s,%s,%s,'tab_change','/stock',%s,%s,%s,%s,%s,%s,1,'trusted',
                           'stock_detail',%s)
                   RETURNING event_order""",
                (source_id,user_id,identity_session_id,occurred,occurred,uuid4(),
                 instance_id,index,occurred,tab),
            ).fetchone()
            conn.execute(
                """INSERT INTO analytics_timeline_entries
                   (analytics_session_id,source_event_id,user_id,identity_session_id,
                    client_instance_id,event_name,page_key,tab_key,effective_event_time,
                    received_at,event_order,client_sequence,timeline_position,chronology_status,
                    sequence_gap_before,description_code,reconstruction_version,entry_status)
                   VALUES (%s,%s,%s,%s,%s,'tab_change','stock_detail',%s,%s,%s,%s,%s,%s,
                           'trusted',FALSE,'tab_change','journey-v1','observed')""",
                (analytics_session_id,source_id,user_id,identity_session_id,instance_id,
                 tab,occurred,occurred,event["event_order"],index,index),
            )
        conn.execute(
            """INSERT INTO analytics_reconstruction_checkpoints
               (user_id,identity_session_id,processed_generation,last_event_order,reconstruction_version)
               VALUES (%s,%s,1,6,'journey-v1')""",
            (user_id,identity_session_id),
        )
        conn.execute(
            """INSERT INTO analytics_loop_detection_jobs
               (analytics_session_id,source_generation,status)
               VALUES (%s,1,'pending')""",
            (analytics_session_id,),
        )
        conn.execute("""
            CREATE OR REPLACE FUNCTION phase4_test_pause_occurrence_insert()
            RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN PERFORM pg_sleep(30); RETURN NEW; END $$;
        """)
        conn.execute("""
            CREATE TRIGGER phase4_test_pause_occurrence
            BEFORE INSERT ON analytics_loop_occurrence_entries
            FOR EACH ROW EXECUTE FUNCTION phase4_test_pause_occurrence_insert()
        """)
        conn.commit()

    dsn = _DSN + ("&" if "?" in _DSN else "?") + "application_name=phase4_crash_worker"
    env = dict(os.environ, ANALYTICS_TEST_DATABASE_URL=dsn)
    child_code = (
        "import os, psycopg; from psycopg.rows import dict_row; "
        "from analytics_service.loop_worker import run_once; "
        "conn=psycopg.connect(os.environ['ANALYTICS_TEST_DATABASE_URL'], row_factory=dict_row); "
        "run_once(conn, 'phase4-crash-worker'); conn.close()"
    )
    child = subprocess.Popen([sys.executable, "-c", child_code], env=env)
    backend_pid = None
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            with psycopg.connect(_DSN, row_factory=dict_row) as conn:
                backend = conn.execute(
                    """SELECT pid FROM pg_stat_activity
                       WHERE application_name='phase4_crash_worker'
                         AND wait_event='PgSleep' AND state='active'
                       LIMIT 1"""
                ).fetchone()
                if backend:
                    backend_pid = backend["pid"]
                    assert conn.execute(
                        "SELECT pg_terminate_backend(%s) AS terminated", (backend_pid,)
                    ).fetchone()["terminated"] is True
                    break
            if child.poll() is not None:
                pytest.fail("loop worker exited before entering occurrence persistence")
            time.sleep(0.1)
        assert backend_pid is not None, "loop worker never reached the injected transaction pause"
        child.wait(timeout=15)

        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            assert conn.execute(
                "SELECT count(*) AS n FROM analytics_loop_detections WHERE analytics_session_id=%s",
                (analytics_session_id,),
            ).fetchone()["n"] == 0
            assert conn.execute(
                """SELECT count(*) AS n FROM analytics_loop_occurrence_entries e
                   JOIN analytics_loop_occurrences o ON o.id=e.occurrence_id
                   JOIN analytics_loop_detections d ON d.loop_id=o.loop_id
                   WHERE d.analytics_session_id=%s""",
                (analytics_session_id,),
            ).fetchone()["n"] == 0
            job = conn.execute(
                "SELECT status,attempts FROM analytics_loop_detection_jobs WHERE analytics_session_id=%s",
                (analytics_session_id,),
            ).fetchone()
            assert job == {"status":"running","attempts":1}

            conn.execute("DROP TRIGGER phase4_test_pause_occurrence ON analytics_loop_occurrence_entries")
            conn.execute("DROP FUNCTION phase4_test_pause_occurrence_insert()")
            conn.execute(
                """UPDATE analytics_loop_detection_jobs
                   SET lease_expires_at=now()-interval '1 second',available_at=now()
                   WHERE analytics_session_id=%s""",
                (analytics_session_id,),
            )
            conn.commit()

            assert run_once(conn, "phase4-replacement-worker", max_entries=100) is True
            recovered = conn.execute(
                "SELECT status,attempts FROM analytics_loop_detection_jobs WHERE analytics_session_id=%s",
                (analytics_session_id,),
            ).fetchone()
            assert recovered == {"status":"completed","attempts":2}
            detections = conn.execute(
                """SELECT classification,occurrence_count FROM analytics_loop_detections
                   WHERE analytics_session_id=%s""",
                (analytics_session_id,),
            ).fetchall()
            assert any(row["classification"] == "confirmed" and row["occurrence_count"] == 3
                       for row in detections)
            assert conn.execute(
                """SELECT count(*) AS n FROM analytics_loop_occurrence_entries e
                   JOIN analytics_loop_occurrences o ON o.id=e.occurrence_id
                   JOIN analytics_loop_detections d ON d.loop_id=o.loop_id
                   WHERE d.analytics_session_id=%s""",
                (analytics_session_id,),
            ).fetchone()["n"] > 0
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            conn.execute(
                "DROP TRIGGER IF EXISTS phase4_test_pause_occurrence ON analytics_loop_occurrence_entries"
            )
            conn.execute("DROP FUNCTION IF EXISTS phase4_test_pause_occurrence_insert()")
            conn.commit()


def test_phase3_worker_fences_stale_generation_and_reclaims_expired_lease(client, db):
    from concurrent.futures import ThreadPoolExecutor
    from analytics_service.timeline import (
        ReconstructionLeaseLost, claim_job, reconstruct_identity_session, run_once,
    )

    principals = []
    for _ in range(2):
        token, principal = actor()
        _PRINCIPALS[token] = principal
        opt_in(client, token)
        instance, navigation = uuid4(), uuid4()
        _phase3_send_v1(client, token, instance, 1, "navigation", page_key="market", navigation_id=str(navigation))
        _phase3_send_v1(client, token, instance, 2, "page_view", page_key="market", navigation_id=str(navigation))
        principals.append((token, principal))

    def claim(worker_id):
        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            return worker_id, claim_job(conn, worker_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, ("phase3-claim-a", "phase3-claim-b")))
    assert all(job is not None for _, job in claims)
    assert claims[0][1]["id"] != claims[1][1]["id"]

    stale_owner, stale_job = claims[0]
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        conn.execute(
            """UPDATE analytics_reconstruction_jobs
               SET generation=generation+1,status='pending',available_at=now(),
                   lease_owner=NULL,lease_expires_at=NULL
               WHERE id=%s""",
            (stale_job["id"],),
        )
        conn.commit()
        with pytest.raises(ReconstructionLeaseLost, match="reconstruction_job_lease_or_generation_lost"):
            reconstruct_identity_session(
                conn, user_id=stale_job["user_id"],
                identity_session_id=stale_job["identity_session_id"],
                generation=int(stale_job["generation"]), job_id=stale_job["id"],
                lease_owner=stale_owner, expected_generation=int(stale_job["generation"]),
            )
        assert conn.execute(
            "SELECT count(*) AS n FROM analytics_timeline_entries WHERE identity_session_id=%s",
            (stale_job["identity_session_id"],),
        ).fetchone()["n"] == 0

        assert run_once(conn, "phase3-new-generation-worker") is True
        rebuilt = conn.execute(
            "SELECT generation,status,attempts FROM analytics_reconstruction_jobs WHERE id=%s",
            (stale_job["id"],),
        ).fetchone()
        assert rebuilt == {
            "generation": int(stale_job["generation"]) + 1,
            "status": "completed", "attempts": 2,
        }

        expired_owner, expired_job = claims[1]
        conn.execute(
            """UPDATE analytics_reconstruction_jobs
               SET lease_expires_at=now()-interval '1 second'
               WHERE id=%s""",
            (expired_job["id"],),
        )
        conn.commit()
        assert run_once(conn, "phase3-expired-lease-recovery") is True
        recovered = conn.execute(
            "SELECT status,attempts FROM analytics_reconstruction_jobs WHERE id=%s",
            (expired_job["id"],),
        ).fetchone()
        assert recovered == {"status": "completed", "attempts": 2}


def test_phase3_process_crash_during_timeline_rebuild_rolls_back_and_recovers(client, db):
    """Kill the real PostgreSQL backend during projection writes, then reclaim its lease."""
    import os
    import subprocess
    import sys
    import time
    from analytics_service.timeline import run_once

    token, principal = actor()
    _PRINCIPALS[token] = principal
    opt_in(client, token)
    instance, navigation = uuid4(), uuid4()
    _phase3_send_v1(client, token, instance, 1, "navigation", page_key="market", navigation_id=str(navigation))
    _phase3_send_v1(client, token, instance, 2, "page_view", page_key="market", navigation_id=str(navigation))

    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        job = conn.execute(
            "SELECT id FROM analytics_reconstruction_jobs WHERE user_id=%s",
            (principal["id"],),
        ).fetchone()
        assert job is not None
        conn.execute("""
            CREATE OR REPLACE FUNCTION phase3_test_pause_timeline_insert()
            RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN PERFORM pg_sleep(30); RETURN NEW; END $$;
        """)
        conn.execute("""
            CREATE TRIGGER phase3_test_pause_timeline
            BEFORE INSERT ON analytics_timeline_entries
            FOR EACH ROW EXECUTE FUNCTION phase3_test_pause_timeline_insert()
        """)
        conn.commit()

    dsn = _DSN + ("&" if "?" in _DSN else "?") + "application_name=phase3_crash_worker"
    env = dict(os.environ, ANALYTICS_TEST_DATABASE_URL=dsn)
    child_code = (
        "import os, psycopg; from psycopg.rows import dict_row; "
        "from analytics_service.timeline import run_once; "
        "conn=psycopg.connect(os.environ['ANALYTICS_TEST_DATABASE_URL'], row_factory=dict_row); "
        "run_once(conn, 'phase3-crash-worker'); conn.close()"
    )
    child = subprocess.Popen([sys.executable, "-c", child_code], env=env)
    backend_pid = None
    try:
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            with psycopg.connect(_DSN, row_factory=dict_row) as conn:
                backend = conn.execute(
                    """SELECT pid FROM pg_stat_activity
                       WHERE application_name='phase3_crash_worker'
                         AND wait_event='PgSleep' AND state='active'
                       LIMIT 1"""
                ).fetchone()
                if backend:
                    backend_pid = backend["pid"]
                    assert conn.execute(
                        "SELECT pg_terminate_backend(%s) AS terminated", (backend_pid,)
                    ).fetchone()["terminated"] is True
                    break
            if child.poll() is not None:
                pytest.fail("timeline worker exited before entering projection persistence")
            time.sleep(0.1)
        assert backend_pid is not None, "timeline worker never reached the injected transaction pause"
        child.wait(timeout=15)

        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            assert conn.execute(
                "SELECT count(*) AS n FROM analytics_sessions WHERE user_id=%s",
                (principal["id"],),
            ).fetchone()["n"] == 0
            assert conn.execute(
                "SELECT count(*) AS n FROM analytics_timeline_entries WHERE user_id=%s",
                (principal["id"],),
            ).fetchone()["n"] == 0
            job_state = conn.execute(
                "SELECT status,attempts FROM analytics_reconstruction_jobs WHERE id=%s",
                (job["id"],),
            ).fetchone()
            assert job_state == {"status": "running", "attempts": 1}

            conn.execute("DROP TRIGGER phase3_test_pause_timeline ON analytics_timeline_entries")
            conn.execute("DROP FUNCTION phase3_test_pause_timeline_insert()")
            conn.execute(
                """UPDATE analytics_reconstruction_jobs
                   SET lease_expires_at=now()-interval '1 second',available_at=now()
                   WHERE id=%s""",
                (job["id"],),
            )
            conn.commit()
            assert run_once(conn, "phase3-replacement-worker") is True
            recovered = conn.execute(
                "SELECT status,attempts FROM analytics_reconstruction_jobs WHERE id=%s",
                (job["id"],),
            ).fetchone()
            assert recovered == {"status": "completed", "attempts": 2}
            session = conn.execute(
                "SELECT event_count FROM analytics_sessions WHERE user_id=%s",
                (principal["id"],),
            ).fetchone()
            assert session == {"event_count": 2}
            assert conn.execute(
                "SELECT count(*) AS n FROM analytics_timeline_entries WHERE user_id=%s",
                (principal["id"],),
            ).fetchone()["n"] == 2
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        with psycopg.connect(_DSN, row_factory=dict_row) as conn:
            conn.execute(
                "DROP TRIGGER IF EXISTS phase3_test_pause_timeline ON analytics_timeline_entries"
            )
            conn.execute("DROP FUNCTION IF EXISTS phase3_test_pause_timeline_insert()")
            conn.commit()


def test_phase4_worker_claims_distinct_jobs_and_rejects_expired_owner(client, db):
    from concurrent.futures import ThreadPoolExecutor
    from analytics_service.loop_worker import claim_job, run_once, _persist

    sessions = []
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        for _ in range(2):
            user_id, identity_session_id, analytics_session_id = uuid4(), uuid4(), uuid4()
            conn.execute(
                """INSERT INTO analytics_consents(user_id,essential,product_analytics,consent_version)
                   VALUES (%s,TRUE,TRUE,'v1')""",
                (user_id,),
            )
            conn.execute(
                """INSERT INTO analytics_sessions
                   (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                    session_policy_version,reconstruction_status,reconstruction_version,event_count)
                   VALUES (%s,%s,%s,now(),now(),'open_unknown',
                           'identity-session-v1/no-inactivity-timeout','trusted','journey-v1',0)""",
                (analytics_session_id,user_id,identity_session_id),
            )
            conn.execute(
                """INSERT INTO analytics_reconstruction_checkpoints
                   (user_id,identity_session_id,processed_generation,reconstruction_version)
                   VALUES (%s,%s,1,'journey-v1')""",
                (user_id,identity_session_id),
            )
            conn.execute(
                """INSERT INTO analytics_loop_detection_jobs
                   (analytics_session_id,source_generation,status)
                   VALUES (%s,1,'pending')""",
                (analytics_session_id,),
            )
            sessions.append((user_id,identity_session_id,analytics_session_id))
        conn.commit()

    def claim(worker_id):
        with psycopg.connect(_DSN, row_factory=dict_row) as connection:
            return worker_id, claim_job(connection, worker_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(claim, ("phase4-claim-a", "phase4-claim-b")))
    assert all(job is not None for _, job in claims)
    assert claims[0][1]["id"] != claims[1][1]["id"]

    expired_owner, expired_job = claims[0]
    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        assert claim_job(conn, "phase4-no-free-job") is None
        conn.execute(
            """UPDATE analytics_loop_detection_jobs
               SET lease_expires_at=now()-interval '1 second'
               WHERE id=%s""",
            (expired_job["id"],),
        )
        conn.commit()
        old_job = {
            "id": expired_job["id"],
            "source_generation": expired_job["source_generation"],
            "lease_owner": expired_owner,
        }
        session = conn.execute(
            """SELECT s.id,s.user_id,s.identity_session_id,s.reconstruction_version,
                      c.processed_generation,co.product_analytics
               FROM analytics_sessions s
               JOIN analytics_reconstruction_checkpoints c
                 ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
               JOIN analytics_consents co ON co.user_id=s.user_id
               WHERE s.id=%s""",
            (expired_job["analytics_session_id"],),
        ).fetchone()
        assert _persist(conn, old_job, session, [], []) == "stale_generation"

        assert run_once(conn, "phase4-replacement-worker") is True
        recovered = conn.execute(
            "SELECT status,attempts FROM analytics_loop_detection_jobs WHERE id=%s",
            (expired_job["id"],),
        ).fetchone()
        assert recovered == {"status": "completed", "attempts": 2}


def test_phase6_user_features_support_bitemporal_as_of_and_known_at(client, db):
    from datetime import datetime, timedelta, timezone
    from psycopg.types.json import Jsonb
    from analytics_service.feature_store.registry import FEATURE_DEFINITIONS
    from analytics_service.feature_store.user_rollups import (
        USER_ROLLUP_VERSION, _ensure_user_definitions, enqueue_user_rollup,
    )

    token, principal = actor()
    _PRINCIPALS[token] = principal
    opt_in(client, token)
    user_id = principal["id"]
    now = datetime.now(timezone.utc)
    window_end = now - timedelta(days=2)
    window_start = window_end - timedelta(hours=2)
    first_valid_from = now - timedelta(days=1)
    definition = FEATURE_DEFINITIONS["user_observed_session_count"]

    def insert_materialization(conn, version, valid_from, value):
        materialization_id = conn.execute(
            """INSERT INTO analytics_feature_materializations
               (owner_user_id,analytics_session_id,entity_scope,entity_id,
                observation_window_start,observation_window_end,knowledge_cutoff,
                source_generations,source_schema_versions,computation_version,
                materialization_version,data_quality,publication_status,
                computed_at,published_at,valid_from)
               VALUES (%s,NULL,'user',%s,%s,%s,%s,%s,%s,%s,%s,%s,
                       'published',%s,%s,%s)
               RETURNING id""",
            (
                user_id, str(user_id), window_start, window_end, valid_from,
                Jsonb({"user_rollup_generation": version}),
                Jsonb({"phase3_timeline": "journey-v1", "phase5_friction": "ux-friction-v1"}),
                USER_ROLLUP_VERSION, version,
                Jsonb({"status": "valid", "contributed_sessions": 1,
                       "friction_covered_sessions": 0}),
                valid_from, valid_from, valid_from,
            ),
        ).fetchone()["id"]
        conn.execute(
            """INSERT INTO analytics_feature_values
               (materialization_id,feature_key,definition_version,value,value_type,
                availability_status,reason_code,quality,source_generation_refs)
               VALUES (%s,%s,%s,%s,%s,'available',NULL,%s,%s)""",
            (
                materialization_id, "user_observed_session_count",
                definition.definition_version, Jsonb(value), definition.data_type,
                Jsonb({"status": "valid", "eligible_observation_count": 1,
                       "excluded_observation_count": 0, "missing_source_count": 0,
                       "coverage_ratio": 1.0, "coverage_denominator": 1, "notes": []}),
                Jsonb({"user_rollup_generation": version}),
            ),
        )
        return materialization_id

    with psycopg.connect(_DSN, row_factory=dict_row) as conn:
        _ensure_user_definitions(conn)
        first_id = insert_materialization(conn, 1, first_valid_from, 1)
        enqueue_user_rollup(conn, user_id)
        invalidated_at = conn.execute(
            "SELECT valid_to FROM analytics_feature_materializations WHERE id=%s",
            (first_id,),
        ).fetchone()["valid_to"]
        assert invalidated_at is not None
        conn.execute(
            "UPDATE analytics_feature_materializations SET publication_status='superseded' WHERE id=%s",
            (first_id,),
        )
        second_valid_from = invalidated_at + timedelta(seconds=1)
        insert_materialization(conn, 2, second_valid_from, 2)
        conn.execute(
            """UPDATE analytics_user_feature_jobs
               SET status='completed',completed_generation=requested_generation,
                   lease_owner=NULL,lease_expires_at=NULL
               WHERE user_id=%s""",
            (user_id,),
        )
        conn.commit()

    as_of = window_end + timedelta(seconds=1)
    before_invalidation = invalidated_at - timedelta(seconds=1)
    during_rebuild_gap = invalidated_at + timedelta(milliseconds=500)
    after_republication = second_valid_from + timedelta(seconds=1)

    historical_before = client.get(
        "/analytics/features/me",
        params={"as_of": as_of.isoformat(), "known_at": before_invalidation.isoformat()},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert historical_before.status_code == 200
    payload = historical_before.json()
    assert payload["point_in_time"]["semantics"] == "completed_session_rollup"
    assert payload["materialization"]["freshness_status"] == "historical_snapshot"
    assert payload["materialization"]["publication_status"] == "superseded"
    assert payload["features"][0]["value"] == 1

    gap = client.get(
        "/analytics/features/me",
        params={"as_of": as_of.isoformat(), "known_at": during_rebuild_gap.isoformat()},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert gap.status_code == 404
    assert gap.json()["detail"] == "point_in_time_user_materialization_unavailable"

    historical_after = client.get(
        "/analytics/features/me",
        params={"as_of": as_of.isoformat(), "known_at": after_republication.isoformat()},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert historical_after.status_code == 200
    assert historical_after.json()["features"][0]["value"] == 2

    current = client.get("/analytics/features/me", headers={"Authorization": f"Bearer {token}"})
    assert current.status_code == 200
    assert current.json()["features"][0]["value"] == 2

    missing_pair = client.get(
        "/analytics/features/me", params={"as_of": as_of.isoformat()},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert missing_pair.status_code == 422

    inverted_pair = client.get(
        "/analytics/features/me",
        params={"as_of": after_republication.isoformat(),
                "known_at": as_of.isoformat()},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert inverted_pair.status_code == 422
