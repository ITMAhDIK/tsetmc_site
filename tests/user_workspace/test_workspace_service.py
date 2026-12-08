from __future__ import annotations

import os
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

ADMIN_DSN = os.getenv("WORKSPACE_TEST_ADMIN_DATABASE_URL", "").strip()
RUNTIME_DSN = os.getenv("WORKSPACE_TEST_RUNTIME_DATABASE_URL", "").strip()
EXPECTED_DATABASE = os.getenv("WORKSPACE_TEST_DATABASE_NAME", "").strip()

pytestmark = pytest.mark.skipif(
    not ADMIN_DSN or not RUNTIME_DSN or not EXPECTED_DATABASE,
    reason="requires a dedicated disposable User Workspace PostgreSQL database and runtime role",
)


@pytest.fixture(scope="module", autouse=True)
def verify_workspace_database():
    with psycopg.connect(ADMIN_DSN, row_factory=dict_row) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != EXPECTED_DATABASE:
            pytest.fail("Workspace tests refuse an unexpected/non-disposable database")
        required = [
            "workspace_schema_migrations",
            "workspace_watchlists",
            "workspace_watchlist_symbols",
            "workspace_entities",
            "workspace_alert_rules",
            "workspace_alert_events",
            "workspace_entity_snapshots",
            "workspace_preferences",
            "workspace_audit_log",
        ]
        missing = conn.execute(
            """SELECT name FROM unnest(%s::text[]) AS required(name)
               WHERE to_regclass('public.' || name) IS NULL""",
            (required,),
        ).fetchall()
        if missing:
            pytest.fail("Workspace migrations are incomplete: " + ", ".join(x["name"] for x in missing))


@pytest.fixture(autouse=True)
def clean_workspace_rows(verify_workspace_database):
    with psycopg.connect(ADMIN_DSN) as conn:
        conn.execute(
            """TRUNCATE TABLE
                 workspace_alert_events,
                 workspace_alert_rules,
                 workspace_entity_snapshots,
                 workspace_watchlist_symbols,
                 workspace_watchlists,
                 workspace_entities,
                 workspace_preferences,
                 workspace_audit_log
               RESTART IDENTITY CASCADE"""
        )
    yield


@pytest.fixture()
def client(monkeypatch):
    import user_workspace_service.api as workspace_api

    def test_identity(request, credentials=None):
        raw_user_id = request.headers.get("X-Test-User-ID")
        if not raw_user_id:
            raise HTTPException(status_code=401, detail="test identity required")
        try:
            user_id = UUID(raw_user_id)
        except ValueError:
            raise HTTPException(status_code=401, detail="invalid test identity") from None
        return {"id": user_id, "roles": ["user"], "permissions": []}

    monkeypatch.setattr(workspace_api, "current_user", test_identity)
    monkeypatch.setattr(workspace_api, "require_pro", lambda principal: principal)

    def override_get_conn():
        with psycopg.connect(RUNTIME_DSN, row_factory=dict_row) as conn:
            yield conn

    workspace_api.app.dependency_overrides[workspace_api.get_conn] = override_get_conn
    try:
        with TestClient(workspace_api.app) as test_client:
            yield test_client
    finally:
        workspace_api.app.dependency_overrides.pop(workspace_api.get_conn, None)


def auth(user_id: UUID) -> dict[str, str]:
    return {"X-Test-User-ID": str(user_id)}


def new_user_ids() -> tuple[UUID, UUID]:
    return uuid4(), uuid4()


def test_watchlists_and_symbols_are_durable_and_isolated_between_users(client):
    owner_id, other_id = new_user_ids()

    created = client.post(
        "/api/v1/workspace/watchlists",
        headers=auth(owner_id),
        json={"name": "فهرست شخصی", "user_id": str(other_id)},
    )
    assert created.status_code == 201, created.text
    list_id = created.json()["watchlist"]["id"]

    added = client.post(
        f"/api/v1/workspace/watchlists/{list_id}/symbols",
        headers=auth(owner_id),
        json={
            "instrument_key": "IRO1TEST0001",
            "symbol": "نماد آزمایشی",
            "note": "یادداشت مختص همین کاربر",
        },
    )
    assert added.status_code == 201, added.text

    # The second user cannot list, read, mutate, or delete the first user's list.
    assert client.get("/api/v1/workspace/watchlists", headers=auth(other_id)).json()["watchlists"] == []
    assert client.get(
        f"/api/v1/workspace/watchlists/{list_id}", headers=auth(other_id)
    ).status_code == 404
    assert client.post(
        f"/api/v1/workspace/watchlists/{list_id}/symbols",
        headers=auth(other_id),
        json={"instrument_key": "IRO1TEST0002", "symbol": "نماد دیگر"},
    ).status_code == 404
    assert client.delete(
        f"/api/v1/workspace/watchlists/{list_id}", headers=auth(other_id)
    ).status_code == 404

    owner_read = client.get(
        f"/api/v1/workspace/watchlists/{list_id}", headers=auth(owner_id)
    )
    assert owner_read.status_code == 200
    assert owner_read.json()["items"][0]["instrument_key"] == "IRO1TEST0001"
    assert owner_read.json()["items"][0]["note"] == "یادداشت مختص همین کاربر"

    # Verify durability using a new PostgreSQL connection, not the request connection.
    with psycopg.connect(ADMIN_DSN, row_factory=dict_row) as conn:
        rows = conn.execute(
            """SELECT user_id, list_id, instrument_key
               FROM workspace_watchlist_symbols
               WHERE instrument_key = %s""",
            ("IRO1TEST0001",),
        ).fetchall()
        assert len(rows) == 1
        assert rows[0]["user_id"] == owner_id
        assert str(rows[0]["list_id"]) == list_id

    # A client-supplied user_id is never trusted for ownership.
    with psycopg.connect(ADMIN_DSN, row_factory=dict_row) as conn:
        stored = conn.execute(
            "SELECT user_id FROM workspace_watchlists WHERE id = %s", (UUID(list_id),)
        ).fetchone()
        assert stored["user_id"] == owner_id


def test_followed_investors_are_private_per_user_and_persisted(client):
    owner_id, other_id = new_user_ids()
    payload = {
        "entity_type": "investor",
        "id_scheme": "holder_id",
        "shareholder_id": "987654321",
        "display_name": "سرمایه‌گذار نمونه",
        "note": "یادداشت شخصی",
    }

    first = client.post("/api/v1/workspace/entities", headers=auth(owner_id), json=payload)
    assert first.status_code == 201, first.text
    owner_entity_id = first.json()["entity"]["id"]

    assert client.get(
        "/api/v1/workspace/entities", headers=auth(other_id)
    ).json()["entities"] == []
    assert client.delete(
        f"/api/v1/workspace/entities/{owner_entity_id}", headers=auth(other_id)
    ).status_code == 404

    # The same public investor may be followed independently by another account.
    second = client.post("/api/v1/workspace/entities", headers=auth(other_id), json=payload)
    assert second.status_code == 201, second.text
    other_entity_id = second.json()["entity"]["id"]
    assert other_entity_id != owner_entity_id

    with psycopg.connect(ADMIN_DSN, row_factory=dict_row) as conn:
        rows = conn.execute(
            """SELECT user_id, id, stable_entity_key, note
               FROM workspace_entities
               WHERE stable_entity_key = %s
               ORDER BY user_id""",
            ("investor:holder_id:987654321",),
        ).fetchall()
        assert len(rows) == 2
        assert {row["user_id"] for row in rows} == {owner_id, other_id}
        assert {str(row["id"]) for row in rows} == {owner_entity_id, other_entity_id}

    assert client.delete(
        f"/api/v1/workspace/entities/{owner_entity_id}", headers=auth(owner_id)
    ).status_code == 200
    assert len(client.get(
        "/api/v1/workspace/entities", headers=auth(other_id)
    ).json()["entities"]) == 1


def test_alert_rules_and_events_cannot_cross_tenant_boundaries(client):
    owner_id, other_id = new_user_ids()
    watchlist = client.post(
        "/api/v1/workspace/watchlists",
        headers=auth(owner_id),
        json={"name": "فهرست هشدار"},
    )
    assert watchlist.status_code == 201, watchlist.text
    list_id = watchlist.json()["watchlist"]["id"]

    rule = client.post(
        "/api/v1/workspace/alerts",
        headers=auth(owner_id),
        json={
            "scope": "watchlist",
            "scope_id": list_id,
            "event_type": "daily_move_pct",
            "threshold": {"value": 3, "unit": "percent"},
        },
    )
    assert rule.status_code == 201, rule.text
    rule_id = UUID(rule.json()["rule"]["id"])

    cross_tenant_api_write = client.post(
        "/api/v1/workspace/alerts",
        headers=auth(other_id),
        json={
            "scope": "watchlist",
            "scope_id": list_id,
            "event_type": "daily_move_pct",
            "threshold": {"value": 3, "unit": "percent"},
        },
    )
    assert cross_tenant_api_write.status_code == 404
    assert client.get("/api/v1/workspace/alerts", headers=auth(other_id)).json()["rules"] == []

    # Database constraints are a second line of defense if a future worker bypasses the API.
    with psycopg.connect(ADMIN_DSN) as conn:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(
                """INSERT INTO workspace_alert_rules
                     (user_id, scope, scope_id, event_type)
                   VALUES (%s, 'watchlist', %s, 'daily_move_pct')""",
                (other_id, UUID(list_id)),
            )

    with psycopg.connect(ADMIN_DSN) as conn:
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            conn.execute(
                """INSERT INTO workspace_alert_events
                     (user_id, rule_id, event_key, observed_at)
                   VALUES (%s, %s, %s, now())""",
                (other_id, rule_id, "f" * 64),
            )


def test_entity_history_is_visible_only_to_its_owner(client):
    owner_id, other_id = new_user_ids()
    followed = client.post(
        "/api/v1/workspace/entities",
        headers=auth(owner_id),
        json={
            "entity_type": "investor",
            "id_scheme": "share_id",
            "shareholder_id": "555001",
            "display_name": "سرمایه‌گذار تاریخچه",
        },
    )
    assert followed.status_code == 201, followed.text
    entity_id = UUID(followed.json()["entity"]["id"])

    with psycopg.connect(ADMIN_DSN) as conn:
        conn.execute(
            """INSERT INTO workspace_entity_snapshots
                 (user_id, entity_id, as_of_date, observed_value_rial,
                  valued_position_count, unvalued_position_count)
               VALUES (%s, %s, CURRENT_DATE, 1200000, 1, 0)""",
            (owner_id, entity_id),
        )

    owner_history = client.get(
        f"/api/v1/workspace/entities/{entity_id}/history", headers=auth(owner_id)
    )
    assert owner_history.status_code == 200
    assert len(owner_history.json()["snapshots"]) == 1

    other_history = client.get(
        f"/api/v1/workspace/entities/{entity_id}/history", headers=auth(other_id)
    )
    assert other_history.status_code == 404

def test_postgres_rls_fails_closed_without_context_and_hides_other_users_rows():
    owner_id, other_id = new_user_ids()
    with psycopg.connect(ADMIN_DSN) as conn:
        conn.execute(
            "INSERT INTO workspace_watchlists(user_id,name) VALUES(%s,%s)",
            (owner_id, "فهرست مالک"),
        )

    # No authenticated tenant context means no private rows are visible.
    with psycopg.connect(RUNTIME_DSN, row_factory=dict_row) as conn:
        assert conn.execute("SELECT id FROM workspace_watchlists").fetchall() == []

    # A different authenticated tenant cannot see or write the owner's rows,
    # even when SQL deliberately omits a user_id predicate.
    with psycopg.connect(RUNTIME_DSN, row_factory=dict_row) as conn:
        conn.execute("SELECT set_config('app.user_id', %s, true)", (str(other_id),))
        assert conn.execute("SELECT id FROM workspace_watchlists").fetchall() == []

    with psycopg.connect(RUNTIME_DSN) as conn:
        conn.execute("SELECT set_config('app.user_id', %s, true)", (str(other_id),))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "INSERT INTO workspace_watchlists(user_id,name) VALUES(%s,%s)",
                (owner_id, "درج با هویت جعلی"),
            )

