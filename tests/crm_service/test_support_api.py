from __future__ import annotations

import os
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

DSN = os.getenv("CRM_TEST_DATABASE_URL", "").strip()
EXPECTED = os.getenv("CRM_EXPECTED_DATABASE_NAME", "").strip()
pytestmark = pytest.mark.skipif(
    not DSN or not EXPECTED,
    reason="requires an explicitly named disposable CRM PostgreSQL database",
)


@pytest.fixture(scope="module", autouse=True)
def verify_crm_database():
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != EXPECTED:
            pytest.fail("Refusing Support tests against an unexpected CRM database")
        required = (
            "crm_customers", "crm_support_tickets", "crm_support_messages",
            "crm_support_faq_articles", "crm_audit_log",
        )
        missing = conn.execute(
            "SELECT count(*) AS n FROM unnest(%s::text[]) n(name) "
            "WHERE to_regclass('public.'||name) IS NULL",
            (list(required),),
        ).fetchone()["n"]
        if missing:
            pytest.fail("CRM Support schema is incomplete")


@pytest.fixture
def support_context():
    from crm_service.api import app
    from crm_service.db import get_conn
    from crm_service.identity import current_user

    staff_id, customer_id, ordinary_id = uuid4(), uuid4(), uuid4()
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        for user_id, username in (
            (staff_id, "support_staff"),
            (customer_id, "support_customer"),
            (ordinary_id, "support_ordinary"),
        ):
            conn.execute(
                """INSERT INTO crm_customers(user_id,username,display_name,account_status,created_at)
                   VALUES(%s,%s,'Test User','active',now())""",
                (user_id, f"{username}_{user_id.hex[:10]}"),
            )
        conn.commit()

    def connection():
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            yield conn

    actor = {
        "id": staff_id,
        "roles": ["admin"],
        "permissions": ["tickets.manage", "faq.manage"],
        "mfa_enabled": True,
        "mfa_verified_at": datetime.now(timezone.utc).isoformat(),
    }

    previous_conn = app.dependency_overrides.get(get_conn)
    previous_user = app.dependency_overrides.get(current_user)
    app.dependency_overrides[get_conn] = connection
    app.dependency_overrides[current_user] = lambda: actor
    try:
        with TestClient(app) as client:
            yield {
                "app": app,
                "client": client,
                "actor": actor,
                "staff_id": staff_id,
                "customer_id": customer_id,
                "ordinary_id": ordinary_id,
                "use_actor": lambda value: actor.update(value),
            }
    finally:
        if previous_conn is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = previous_conn
        if previous_user is None:
            app.dependency_overrides.pop(current_user, None)
        else:
            app.dependency_overrides[current_user] = previous_user


def test_crm_service_exposes_support_and_faq_routes(support_context):
    paths = set(support_context["app"].openapi()["paths"])
    assert {
        "/support/faq",
        "/support/tickets",
        "/support/tickets/{ticket_id}",
        "/support/tickets/{ticket_id}/messages",
        "/support/manage/tickets",
        "/support/manage/tickets/{ticket_id}/internal-notes",
        "/support/manage/faq",
    } <= paths


def test_customer_ticket_creation_is_atomic_and_user_scoped(support_context):
    client = support_context["client"]
    customer_id = support_context["customer_id"]
    support_context["use_actor"]({
        "id": customer_id, "roles": ["user"], "permissions": [],
        "mfa_enabled": False, "mfa_verified_at": None,
    })

    opened = client.post(
        "/support/tickets",
        json={
            "subject": "Account access request",
            "message": "I need help reviewing my account access.",
            "category": "account",
        },
    )
    assert opened.status_code == 201, opened.text
    ticket = opened.json()["ticket"]
    assert ticket["user_id"] == str(customer_id)
    assert ticket["first_message"]["ticket_id"] == ticket["id"]

    listed = client.get("/support/tickets")
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()["tickets"]] == [ticket["id"]]

    detail = client.get(f"/support/tickets/{ticket['id']}")
    assert detail.status_code == 200
    assert len(detail.json()["messages"]) == 1

    support_context["use_actor"]({
        "id": support_context["ordinary_id"], "roles": ["user"], "permissions": [],
        "mfa_enabled": False, "mfa_verified_at": None,
    })
    assert client.get(f"/support/tickets/{ticket['id']}").status_code == 404


def test_internal_notes_never_leak_to_customer_ticket_views(support_context):
    client = support_context["client"]
    customer_id = support_context["customer_id"]
    staff_id = support_context["staff_id"]
    support_context["use_actor"]({
        "id": customer_id, "roles": ["user"], "permissions": [],
        "mfa_enabled": False, "mfa_verified_at": None,
    })
    opened = client.post(
        "/support/tickets",
        json={"subject": "Billing question", "message": "Please clarify the latest invoice."},
    )
    assert opened.status_code == 201, opened.text
    ticket_id = opened.json()["ticket"]["id"]

    support_context["use_actor"]({
        "id": staff_id, "roles": ["admin"], "permissions": ["tickets.manage"],
        "mfa_enabled": True,
        "mfa_verified_at": datetime.now(timezone.utc).isoformat(),
    })
    note = client.post(
        f"/support/manage/tickets/{ticket_id}/internal-notes",
        json={"message": "Private internal risk assessment."},
    )
    assert note.status_code == 201, note.text
    staff_detail = client.get(f"/support/manage/tickets/{ticket_id}")
    assert staff_detail.status_code == 200
    assert any(message["is_internal_note"] for message in staff_detail.json()["messages"])

    support_context["use_actor"]({
        "id": customer_id, "roles": ["user"], "permissions": [],
        "mfa_enabled": False, "mfa_verified_at": None,
    })
    customer_detail = client.get(f"/support/tickets/{ticket_id}")
    assert customer_detail.status_code == 200
    messages = customer_detail.json()["messages"]
    assert messages
    assert all(message["is_internal_note"] is False for message in messages)
    assert all("Private internal risk" not in message["body"] for message in messages)


def test_support_staff_permissions_and_recent_mfa_are_enforced(support_context):
    client = support_context["client"]
    support_context["use_actor"]({
        "id": support_context["ordinary_id"], "roles": ["user"], "permissions": [],
        "mfa_enabled": False, "mfa_verified_at": None,
    })
    assert client.get("/support/manage/tickets").status_code == 403
    assert client.get("/support/manage/faq").status_code == 403

    support_context["use_actor"]({
        "id": support_context["staff_id"], "roles": ["admin"],
        "permissions": ["tickets.manage", "faq.manage"],
        "mfa_enabled": True,
        "mfa_verified_at": "2000-01-01T00:00:00+00:00",
    })
    assert client.get("/support/manage/tickets").status_code == 403


def test_support_faq_published_visibility_and_admin_audit(support_context):
    client = support_context["client"]
    staff_id = support_context["staff_id"]
    create = client.post(
        "/support/manage/faq",
        json={
            "slug": f"wallet-withdrawal-{uuid4().hex[:12]}",
            "question": "How are withdrawals reviewed?",
            "answer": "A verified bank account is required before a withdrawal can proceed.",
            "published": False,
        },
    )
    assert create.status_code == 201, create.text
    article_id = create.json()["article"]["id"]

    public = client.get("/support/faq")
    assert public.status_code == 200
    assert all(row["id"] != article_id for row in public.json()["articles"])

    published = client.patch(
        f"/support/manage/faq/{article_id}",
        json={"published": True},
    )
    assert published.status_code == 200, published.text
    public = client.get("/support/faq")
    assert any(row["id"] == article_id for row in public.json()["articles"])

    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        audit = conn.execute(
            """SELECT action,target_type,target_id FROM crm_audit_log
               WHERE actor_user_id=%s ORDER BY created_at DESC LIMIT 1""",
            (staff_id,),
        ).fetchone()
    assert audit["action"] == "support.faq.update"
    assert audit["target_type"] == "faq_article"
    assert audit["target_id"] == article_id


def test_support_daily_ticket_quota_is_enforced_in_crm_database(support_context):
    client = support_context["client"]
    customer_id = support_context["customer_id"]
    support_context["use_actor"]({
        "id": customer_id, "roles": ["user"], "permissions": [],
        "mfa_enabled": False, "mfa_verified_at": None,
    })
    for index in range(10):
        response = client.post(
            "/support/tickets",
            json={
                "subject": f"Daily request {index:02d}",
                "message": "Please review this daily support request.",
            },
        )
        assert response.status_code == 201, response.text
    limited = client.post(
        "/support/tickets",
        json={"subject": "Eleventh request", "message": "This request must be rate limited."},
    )
    assert limited.status_code == 429


def test_support_assignment_uses_identity_role_check(support_context, monkeypatch):
    from crm_service import support_api

    client = support_context["client"]
    support_context["use_actor"]({
        "id": support_context["staff_id"], "roles": ["admin"],
        "permissions": ["tickets.manage"], "mfa_enabled": True,
        "mfa_verified_at": datetime.now(timezone.utc).isoformat(),
    })
    opened = client.post(
        "/support/tickets",
        json={"subject": "Assignment test", "message": "Please assign this ticket."},
    )
    assert opened.status_code == 201, opened.text
    ticket_id = opened.json()["ticket"]["id"]

    monkeypatch.setattr(support_api, "user_has_staff_role", lambda _user_id: False)
    denied = client.post(
        f"/support/manage/tickets/{ticket_id}/assign",
        json={"assigned_to": str(uuid4())},
    )
    assert denied.status_code == 422


def test_crm_projects_identity_user_on_authenticated_request(support_context, monkeypatch):
    import json
    from crm_service import identity as crm_identity
    from crm_service.identity import current_user

    app = support_context["app"]
    client = support_context["client"]
    # The CRM adapter validates its private Identity origin/token before
    # making the HTTP introspection request, even when urlopen is stubbed.
    monkeypatch.setenv("IDENTITY_SERVICE_URL", "http://identity.test")
    monkeypatch.setenv("IDENTITY_SERVICE_TOKEN", "identity-test-service-token-" + "x" * 24)
    get_conn = __import__("crm_service.db", fromlist=["get_conn"]).get_conn
    previous_user = app.dependency_overrides.pop(current_user, None)
    projected_id = uuid4()
    timestamp = datetime.now(timezone.utc).isoformat()
    principal = {
        "principal": {
            "user": {
                "id": str(projected_id),
                "username": "identity_projection_user",
                "display_name": "Identity Projected Customer",
                "status": "active",
                "phone_e164": None,
                "phone_verified_at": None,
                "email_verified_at": None,
                "created_at": timestamp,
            },
            "roles": ["admin"],
            "permissions": ["crm.read"],
            "mfa_enabled": True,
            "mfa_verified_at": timestamp,
        }
    }

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False
        def read(self, _limit):
            return json.dumps(principal).encode("utf-8")

    monkeypatch.setattr(crm_identity, "urlopen", lambda _request, timeout: Response())
    try:
        response = client.get(
            f"/crm/customers/{projected_id}",
            headers={"Authorization": "Bearer identity-session-token"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["customer"]["username"] == "identity_projection_user"
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            projection = conn.execute(
                """SELECT username,display_name,account_status,phone_verified,email_verified
                   FROM crm_customers WHERE user_id=%s""",
                (projected_id,),
            ).fetchone()
        assert projection == {
            "username": "identity_projection_user",
            "display_name": "Identity Projected Customer",
            "account_status": "active",
            "phone_verified": False,
            "email_verified": False,
        }
    finally:
        if previous_user is not None:
            app.dependency_overrides[current_user] = previous_user
        else:
            app.dependency_overrides.pop(current_user, None)
