"""Real PostgreSQL authorization tests for CRM support ticket isolation."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import dict_row
from fastapi.testclient import TestClient
from fastapi import Request

from crm_service.api import app
from crm_service.db import get_conn
from crm_service.identity import current_user

DSN = os.getenv("CRM_TEST_DATABASE_URL", "").strip()
EXPECTED = os.getenv("CRM_EXPECTED_DATABASE_NAME", "").strip()
pytestmark = pytest.mark.skipif(
    not DSN or not EXPECTED,
    reason="requires explicitly named disposable CRM PostgreSQL database",
)

_PRINCIPALS = {}


@pytest.fixture()
def client():
    # One transaction is shared by the sequential TestClient requests. Route-level
    # transactions become savepoints, so the ticket and internal note remain
    # visible across requests but the entire fixture rolls back at teardown.
    conn = psycopg.connect(DSN, row_factory=dict_row)
    assert conn.execute("SELECT current_database() AS name").fetchone()["name"] == EXPECTED

    def database():
        yield conn

    def identity(request: Request):
        from fastapi import HTTPException
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        if not token or token not in _PRINCIPALS:
            raise HTTPException(401, detail="authentication required")
        return _PRINCIPALS[token]

    old_db = app.dependency_overrides.get(get_conn)
    old_identity = app.dependency_overrides.get(current_user)
    app.dependency_overrides[get_conn] = database
    app.dependency_overrides[current_user] = identity
    try:
        yield TestClient(app)
    finally:
        conn.rollback()
        conn.close()
        if old_db is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = old_db
        if old_identity is None:
            app.dependency_overrides.pop(current_user, None)
        else:
            app.dependency_overrides[current_user] = old_identity
        _PRINCIPALS.clear()


def _principal(*, permissions=(), mfa=False):
    now = datetime.now(timezone.utc).isoformat() if mfa else None
    return {
        "id": uuid4(),
        "permissions": list(permissions),
        "roles": [],
        "mfa_enabled": mfa,
        "mfa_verified_at": now,
    }


def test_support_ticket_and_internal_note_are_isolated_by_user_and_role(client):
    owner_token = "owner-" + uuid4().hex
    other_token = "other-" + uuid4().hex
    staff_token = "staff-" + uuid4().hex
    no_mfa_staff_token = "staff-no-mfa-" + uuid4().hex
    owner = _principal()
    other = _principal()
    staff = _principal(permissions=("tickets.manage",), mfa=True)
    no_mfa_staff = _principal(permissions=("tickets.manage",), mfa=False)
    _PRINCIPALS.update({
        owner_token: owner,
        other_token: other,
        staff_token: staff,
        no_mfa_staff_token: no_mfa_staff,
    })

    created = client.post(
        "/support/tickets",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"subject": "Private support issue", "message": "Owner-only message"},
    )
    assert created.status_code == 201, created.text
    ticket_id = created.json()["ticket"]["id"]

    note = client.post(
        f"/support/manage/tickets/{ticket_id}/internal-notes",
        headers={"Authorization": f"Bearer {staff_token}"},
        json={"message": "Confidential internal investigation note"},
    )
    assert note.status_code == 201, note.text

    owner_detail = client.get(
        f"/support/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert owner_detail.status_code == 200, owner_detail.text
    owner_messages = owner_detail.json()["messages"]
    assert all(not row["is_internal_note"] for row in owner_messages)
    assert "Confidential internal investigation note" not in str(owner_messages)

    other_detail = client.get(
        f"/support/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert other_detail.status_code == 404

    other_list = client.get(
        "/support/tickets",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert other_list.status_code == 200
    assert ticket_id not in {row["id"] for row in other_list.json()["tickets"]}

    staff_detail = client.get(
        f"/support/manage/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {staff_token}"},
    )
    assert staff_detail.status_code == 200, staff_detail.text
    assert any(
        row["is_internal_note"]
        and row["body"] == "Confidential internal investigation note"
        for row in staff_detail.json()["messages"]
    )

    customer_staff_access = client.get(
        f"/support/manage/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert customer_staff_access.status_code == 403

    denied_staff = client.get(
        f"/support/manage/tickets/{ticket_id}",
        headers={"Authorization": f"Bearer {no_mfa_staff_token}"},
    )
    assert denied_staff.status_code == 403

 
def test_crm_customer_search_treats_sql_injection_payload_as_literal(client):
    marker_id = uuid4()
    marker_name = "crm-injection-" + marker_id.hex[:12]
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        conn.execute(
            """INSERT INTO crm_customers
               (user_id,username,display_name,account_status,created_at)
               VALUES (%s,%s,%s,'active',now())""",
            (marker_id, marker_name, "Injection regression fixture"),
        )
        conn.commit()
    token = "crm-read-" + uuid4().hex
    _PRINCIPALS[token] = _principal(permissions=("crm.read",), mfa=True)
    try:
        response = client.get(
            "/crm/customers",
            params={"q": "' OR '1'='1 --"},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 0
        assert marker_name not in str(response.json())
    finally:
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            conn.execute("DELETE FROM crm_customers WHERE user_id=%s", (marker_id,))
            conn.commit()
