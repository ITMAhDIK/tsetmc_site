"""PostgreSQL-backed end-to-end checks for Authentication, Account and Commerce.

The suite uses three isolated disposable databases. Identity owns credentials and
sessions, SaaS owns account preferences/projections, and Commerce owns plans,
payments and subscriptions. No production database or real payment provider is used.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

IDENTITY_DSN = os.getenv("IDENTITY_TEST_DATABASE_URL", "").strip()
IDENTITY_EXPECTED = os.getenv("IDENTITY_TEST_DATABASE_NAME", "").strip()
SAAS_DSN = os.getenv("SAAS_TEST_DATABASE_URL", "").strip()
SAAS_EXPECTED = os.getenv("SAAS_TEST_DATABASE_NAME", "").strip()
COMMERCE_DSN = os.getenv("COMMERCE_TEST_DATABASE_URL", "").strip()
COMMERCE_EXPECTED = os.getenv("COMMERCE_TEST_DATABASE_NAME", "").strip()

pytestmark = pytest.mark.skipif(
    not all((IDENTITY_DSN, IDENTITY_EXPECTED, SAAS_DSN, SAAS_EXPECTED,
             COMMERCE_DSN, COMMERCE_EXPECTED)),
    reason="requires separate disposable Identity, SaaS and Commerce PostgreSQL databases",
)

IDENTITY_SERVICE_TOKEN = "phase234-identity-service-token-" + "i" * 32
COMMERCE_SERVICE_TOKEN = "phase234-commerce-service-token-" + "c" * 32


def _connect(dsn: str):
    return psycopg.connect(dsn, row_factory=dict_row)


@pytest.fixture
def identity_db():
    with _connect(IDENTITY_DSN) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != IDENTITY_EXPECTED:
            pytest.fail("Phase 2/3/4 integration refused an unexpected Identity database")
        conn.execute("TRUNCATE TABLE users CASCADE")
        conn.execute("TRUNCATE TABLE phone_verifications,notification_outbox")
        conn.commit()
        yield conn


@pytest.fixture
def saas_db():
    with _connect(SAAS_DSN) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != SAAS_EXPECTED:
            pytest.fail("Phase 2/3/4 integration refused an unexpected SaaS database")
        conn.execute("TRUNCATE TABLE users CASCADE")
        conn.execute("TRUNCATE TABLE phone_verifications")
        conn.commit()
        yield conn


@pytest.fixture
def commerce_db():
    with _connect(COMMERCE_DSN) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != COMMERCE_EXPECTED:
            pytest.fail("Phase 2/3/4 integration refused an unexpected Commerce database")
        conn.execute("TRUNCATE TABLE users CASCADE")
        conn.execute(
            """UPDATE plans
               SET duration_days=CASE code
                   WHEN 'premium_monthly' THEN 30
                   WHEN 'premium_quarterly' THEN 90
                   ELSE duration_days END,
                   price_toman=CASE code
                   WHEN 'premium_monthly' THEN 899000
                   WHEN 'premium_quarterly' THEN 2499000
                   ELSE price_toman END"""
        )
        conn.commit()
        yield conn


@pytest.fixture
def identity_client(monkeypatch):
    from cryptography.fernet import Fernet
    from identity_service.api import app, get_conn

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("IDENTITY_SERVICE_TOKEN", IDENTITY_SERVICE_TOKEN)
    monkeypatch.setenv("IDENTITY_OTP_HMAC_SECRET", "phase234-otp-hmac-secret-" + "o" * 32)
    monkeypatch.setenv("IDENTITY_OUTBOX_FERNET_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setenv("IDENTITY_ADMIN_MFA_FERNET_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setenv("IDENTITY_TERMS_VERSION", "phase234-terms-v1")
    monkeypatch.setenv("IDENTITY_PRIVACY_VERSION", "phase234-privacy-v1")

    def override():
        with _connect(IDENTITY_DSN) as conn:
            yield conn

    previous = app.dependency_overrides.get(get_conn)
    app.dependency_overrides[get_conn] = override
    try:
        with TestClient(app) as client:
            yield client
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = previous


@pytest.fixture
def commerce_client(monkeypatch, identity_client):
    import commerce_service.identity as commerce_identity
    from commerce_service.api import app
    from commerce_service.db import get_conn

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("COMMERCE_SERVICE_TOKEN", COMMERCE_SERVICE_TOKEN)
    monkeypatch.setenv("IDENTITY_SERVICE_TOKEN", IDENTITY_SERVICE_TOKEN)

    def identity_http_introspection(token: str):
        response = identity_client.post(
            "/internal/introspect",
            headers={"X-Identity-Service-Token": IDENTITY_SERVICE_TOKEN},
            json={"token": token},
        )
        if response.status_code == 401:
            raise commerce_identity.IdentityUnauthorized()
        if response.status_code != 200:
            raise commerce_identity.IdentityUnavailable("Identity introspection failed")
        return response.json()["principal"]

    monkeypatch.setattr(commerce_identity, "_request_identity", identity_http_introspection)

    def override():
        with _connect(COMMERCE_DSN) as conn:
            yield conn

    previous = app.dependency_overrides.get(get_conn)
    app.dependency_overrides[get_conn] = override
    try:
        with TestClient(app) as client:
            yield client
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = previous


@pytest.fixture
def saas_client(monkeypatch, identity_client):
    import saas_core.auth.api as saas_auth_api
    import saas_core.account.api as account_api
    from saas_core.auth.identity_client import (
        IdentityRequestError, IdentityUnauthorized, IdentityUnavailable,
    )

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("SAAS_DATABASE_URL", raising=False)

    def identity_introspection(token: str):
        response = identity_client.post(
            "/internal/introspect",
            headers={"X-Identity-Service-Token": IDENTITY_SERVICE_TOKEN},
            json={"token": token},
        )
        if response.status_code == 401:
            raise IdentityUnauthorized("Identity rejected the session")
        if response.status_code != 200:
            raise IdentityUnavailable("Identity introspection failed")
        principal = response.json()["principal"]
        principal["_identity_token"] = token
        return principal

    def identity_user_action(path: str, *, user_token: str, payload=None, method="POST"):
        response = identity_client.request(
            method,
            path,
            headers={
                "X-Identity-Service-Token": IDENTITY_SERVICE_TOKEN,
                "X-Identity-User-Token": user_token,
            },
            json=payload if method not in {"GET", "HEAD", "DELETE"} else None,
        )
        if response.status_code == 401:
            raise IdentityUnauthorized("Identity rejected the session")
        if response.status_code in {403, 404, 409, 422}:
            raise IdentityRequestError(response.status_code)
        if response.status_code >= 500:
            raise IdentityUnavailable("Identity private endpoint failed")
        return response.json()

    monkeypatch.setattr(saas_auth_api, "identity_enabled", lambda: True)
    monkeypatch.setattr(saas_auth_api, "identity_introspect", identity_introspection)
    monkeypatch.setattr(account_api, "identity_enabled", lambda: True)
    monkeypatch.setattr(account_api, "user_action", identity_user_action)

    def override():
        with _connect(SAAS_DSN) as conn:
            yield conn

    app = saas_auth_api.app
    previous = app.dependency_overrides.get(saas_auth_api.get_conn)
    app.dependency_overrides[saas_auth_api.get_conn] = override
    try:
        with TestClient(app) as client:
            yield client
    finally:
        if previous is None:
            app.dependency_overrides.pop(saas_auth_api.get_conn, None)
        else:
            app.dependency_overrides[saas_auth_api.get_conn] = previous


def test_identity_signup_account_api_projection_and_commerce_entitlements_work_together(
    monkeypatch, identity_db, saas_db, commerce_db,
    identity_client, saas_client, commerce_client,
):
    """Exercise real Identity routes, SaaS Account routes and Commerce read models."""
    # Phase 2: create a real Identity account through the public registration
    # route, then authenticate again through the password login route.
    username = "phase234_" + uuid4().hex[:12]
    password = "phase234-integration-password-2026"
    registered = identity_client.post(
        "/auth/register",
        json={
            "username": username,
            "password": password,
            "display_name": "Phase 2 Customer",
            "terms_accepted": True,
            "terms_version": "phase234-terms-v1",
            "privacy_version": "phase234-privacy-v1",
        },
    )
    assert registered.status_code == 201, registered.text
    registration_token = registered.cookies.get("tloomberg_session")
    assert registration_token

    logged_in = identity_client.post(
        "/auth/login",
        json={"username": username, "password": password},
    )
    assert logged_in.status_code == 200, logged_in.text
    session_token = logged_in.cookies.get("tloomberg_session")
    assert session_token and session_token != registration_token

    # Retrieve the authoritative UUID from Identity introspection rather than
    # trusting a client-supplied account identifier.
    introspection = identity_client.post(
        "/internal/introspect",
        headers={"X-Identity-Service-Token": IDENTITY_SERVICE_TOKEN},
        json={"token": session_token},
    )
    assert introspection.status_code == 200, introspection.text
    user_id = UUID(introspection.json()["principal"]["user"]["id"])

    # Add an Identity-owned staff role to detect accidental role deletion when
    # a profile-only internal mutation returns no roles field.
    identity_db.execute(
        """INSERT INTO user_roles(user_id,role_id)
           SELECT %s,id FROM roles WHERE code='admin'
           ON CONFLICT DO NOTHING""",
        (user_id,),
    )
    identity_db.commit()

    # Phase 3: Account endpoints introspect Identity and project the stable
    # Identity UUID into the separate SaaS database.
    profile = saas_client.get(
        "/account/profile", headers={"Authorization": f"Bearer {session_token}"}
    )
    assert profile.status_code == 200, profile.text
    assert profile.json()["profile"]["username"] == username

    preferences = saas_client.get(
        "/account/preferences", headers={"Authorization": f"Bearer {session_token}"}
    )
    assert preferences.status_code == 200, preferences.text
    changed_preferences = saas_client.patch(
        "/account/preferences",
        headers={"Authorization": f"Bearer {session_token}"},
        json={"theme": "dark", "calendar": "jalali", "currency": "toman"},
    )
    assert changed_preferences.status_code == 200, changed_preferences.text
    assert changed_preferences.json()["preferences"]["theme"] == "dark"

    extra_preference = saas_client.patch(
        "/account/preferences",
        headers={"Authorization": f"Bearer {session_token}"},
        json={"theme": "light", "is_admin": True},
    )
    assert extra_preference.status_code == 422
    extra_profile_field = saas_client.patch(
        "/account/profile",
        headers={"Authorization": f"Bearer {session_token}"},
        json={"display_name": "Should not apply", "account_type": "admin"},
    )
    assert extra_profile_field.status_code == 422

    updated_profile = saas_client.patch(
        "/account/profile",
        headers={"Authorization": f"Bearer {session_token}"},
        json={"display_name": "Phase 2 and 3 Integrated"},
    )
    assert updated_profile.status_code == 200, updated_profile.text
    assert updated_profile.json()["profile"]["display_name"] == "Phase 2 and 3 Integrated"

    # Roles and permissions remain solely Identity-owned. SaaS stores only
    # non-secret account/profile projections and must not create a second RBAC
    # authority, even when a profile-only Identity response omits role claims.
    identity_roles = identity_db.execute(
        """SELECT r.code FROM user_roles ur JOIN roles r ON r.id=ur.role_id
           WHERE ur.user_id=%s ORDER BY r.code""",
        (user_id,),
    ).fetchall()
    assert {row["code"] for row in identity_roles} >= {"user", "admin"}

    mirrored_roles = saas_db.execute(
        """SELECT r.code FROM user_roles ur JOIN roles r ON r.id=ur.role_id
           WHERE ur.user_id=%s ORDER BY r.code""",
        (user_id,),
    ).fetchall()
    assert mirrored_roles == []

    sessions = saas_client.get(
        "/account/sessions", headers={"Authorization": f"Bearer {session_token}"}
    )
    assert sessions.status_code == 200, sessions.text
    assert len(sessions.json()["sessions"]) >= 2
    current_session_id = next(
        row["id"] for row in sessions.json()["sessions"] if row["is_current"]
    )
    self_revoke = saas_client.delete(
        f"/account/sessions/{current_session_id}",
        headers={"Authorization": f"Bearer {session_token}"},
    )
    assert self_revoke.status_code == 409

    other_session_id = next(
        row["id"] for row in sessions.json()["sessions"] if not row["is_current"]
    )
    revoked = saas_client.delete(
        f"/account/sessions/{other_session_id}",
        headers={"Authorization": f"Bearer {session_token}"},
    )
    assert revoked.status_code == 200, revoked.text
    remaining = saas_client.get(
        "/account/sessions", headers={"Authorization": f"Bearer {session_token}"}
    )
    assert len(remaining.json()["sessions"]) == 1

    # Phase 4: Commerce owns subscription records. Its authenticated API uses
    # the same opaque Identity token; SaaS reads the history/entitlement through
    # the private Commerce service contract, not its own stale local rows.
    wallet = commerce_client.get(
        "/wallet", headers={"Authorization": f"Bearer {session_token}"}
    )
    assert wallet.status_code == 200, wallet.text
    plan_id = commerce_db.execute(
        "SELECT id FROM plans WHERE code='premium_monthly'"
    ).fetchone()["id"]
    commerce_db.execute(
        """INSERT INTO subscriptions(user_id,plan_id,status,starts_at,ends_at)
           VALUES (%s,%s,'active',now()-interval '1 day',now()+interval '29 days')""",
        (user_id, plan_id),
    )
    commerce_db.commit()

    from saas_core.auth import commerce_client as saas_commerce_client

    monkeypatch.setattr(saas_commerce_client, "commerce_enabled", lambda: True)

    def commerce_subscription_history(requested_user_id):
        assert str(requested_user_id) == str(user_id)
        response = commerce_client.get(
            "/subscriptions",
            headers={"Authorization": f"Bearer {session_token}"},
        )
        assert response.status_code == 200, response.text
        return response.json()["subscriptions"]

    def commerce_entitlements(requested_user_id):
        assert str(requested_user_id) == str(user_id)
        response = commerce_client.get(
            f"/internal/users/{user_id}/entitlements",
            headers={"X-Commerce-Service-Token": COMMERCE_SERVICE_TOKEN},
        )
        assert response.status_code == 200, response.text
        return response.json()["entitlements"]

    monkeypatch.setattr(
        saas_commerce_client, "subscription_history", commerce_subscription_history
    )
    monkeypatch.setattr(saas_commerce_client, "get_entitlements", commerce_entitlements)

    account_subscriptions = saas_client.get(
        "/account/subscriptions", headers={"Authorization": f"Bearer {session_token}"}
    )
    assert account_subscriptions.status_code == 200, account_subscriptions.text
    assert len(account_subscriptions.json()["subscriptions"]) == 1
    account_features = saas_client.get(
        "/account/features", headers={"Authorization": f"Bearer {session_token}"}
    )
    assert account_features.status_code == 200, account_features.text
    assert account_features.json()["features"] == {
        "premium_analytics": True,
        "ownership_graphs": True,
        "investor_history": True,
    }

    # The source-of-truth boundaries remain separate and share only the
    # immutable Identity UUID, never credentials, sessions or wallet rows.
    assert identity_db.execute(
        "SELECT count(*) AS n FROM users WHERE id=%s", (user_id,)
    ).fetchone()["n"] == 1
    assert saas_db.execute(
        "SELECT count(*) AS n FROM users WHERE id=%s", (user_id,)
    ).fetchone()["n"] == 1
    assert commerce_db.execute(
        "SELECT count(*) AS n FROM users WHERE id=%s", (user_id,)
    ).fetchone()["n"] == 1



def test_phase8_superadmin_bff_enforces_identity_rbac_mfa_and_fails_closed(
    monkeypatch, identity_db, saas_db, identity_client, saas_client,
):
    """Exercise Super Admin through the real SaaS and Identity HTTP applications.

    Only the network hop is adapted to TestClient; the Identity routes, database
    authorization, MFA enrollment/verification, SaaS dependencies and BFF routes
    execute normally against separate disposable PostgreSQL databases.
    """
    from urllib.parse import urlencode

    import saas_core.admin.api as admin_api
    from saas_core.auth.mfa import totp_code

    service_headers = {"X-Identity-Service-Token": IDENTITY_SERVICE_TOKEN}

    def register_and_login(prefix: str) -> tuple[str, UUID]:
        username = prefix + "_" + uuid4().hex[:12]
        registered = identity_client.post(
            "/auth/register",
            json={
                "username": username,
                "password": "phase8-integration-password-2026",
                "display_name": prefix,
                "terms_accepted": True,
                "terms_version": "phase234-terms-v1",
                "privacy_version": "phase234-privacy-v1",
            },
        )
        assert registered.status_code == 201, registered.text
        logged_in = identity_client.post(
            "/auth/login",
            json={"username": username, "password": "phase8-integration-password-2026"},
        )
        assert logged_in.status_code == 200, logged_in.text
        token = logged_in.cookies.get("tloomberg_session")
        assert token
        inspected = identity_client.post(
            "/internal/introspect", headers=service_headers, json={"token": token}
        )
        assert inspected.status_code == 200, inspected.text
        return token, UUID(inspected.json()["principal"]["user"]["id"])

    admin_token, admin_id = register_and_login("phase8_admin")
    target_token, target_id = register_and_login("phase8_target")

    # Seed only the permissions required by this integration actor. Identity
    # remains the sole RBAC owner; SaaS receives these claims by introspection.
    superadmin = identity_db.execute(
        "SELECT id FROM roles WHERE code='superadmin'"
    ).fetchone()
    assert superadmin, "Identity migrations must seed the superadmin role"
    required_permissions = (
        "superadmin.console.access", "users.read", "users.manage",
        "roles.manage", "audit.read", "backups.manage",
    )
    for code in required_permissions:
        identity_db.execute(
            """INSERT INTO permissions(code,description)
               VALUES (%s,%s) ON CONFLICT(code) DO NOTHING""",
            (code, "Phase 8 integration permission"),
        )
        identity_db.execute(
            """INSERT INTO role_permissions(role_id,permission_id)
               SELECT %s,id FROM permissions WHERE code=%s
               ON CONFLICT DO NOTHING""",
            (superadmin["id"], code),
        )
    identity_db.execute(
        "INSERT INTO user_roles(user_id,role_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
        (admin_id, superadmin["id"]),
    )
    identity_db.commit()

    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    target_headers = {"Authorization": f"Bearer {target_token}"}

    # A valid login alone is not sufficient for the Super Admin console.
    denied_before_mfa = saas_client.get("/admin/users", headers=admin_headers)
    assert denied_before_mfa.status_code == 403, denied_before_mfa.text

    # Exercise every Super Admin BFF route directly, not only the UI entry
    # point. A valid Identity session and Super Admin role without session MFA
    # must be denied consistently for reads and mutations.
    bff_no_mfa_requests = (
        ("GET", "/admin/dashboard", None),
        ("GET", "/admin/users", None),
        ("GET", f"/admin/users/{target_id}", None),
        ("PATCH", f"/admin/users/{target_id}/status",
         {"status": "suspended", "reason": "BFF MFA gate matrix"}),
        ("GET", "/admin/roles", None),
        ("PUT", f"/admin/users/{target_id}/roles/support", {"grant": True}),
        ("GET", "/admin/audit-logs", None),
        ("GET", "/admin/identity-audit-logs", None),
        ("GET", "/admin/backups", None),
        ("POST", "/admin/backups", {"kind": "daily"}),
    )
    for method, path, payload in bff_no_mfa_requests:
        response = saas_client.request(
            method, path, headers=admin_headers, json=payload,
        )
        assert response.status_code == 403, (method, path, response.text)

    # Direct calls to Identity's private admin API also require the private
    # service credential and an independently authorized acting superadmin.
    missing_service_auth = identity_client.get(
        "/internal/admin/users", headers={"X-Identity-User-Token": target_token}
    )
    assert missing_service_auth.status_code == 401
    non_admin_direct_call = identity_client.get(
        "/internal/admin/users",
        headers={**service_headers, "X-Identity-User-Token": target_token},
    )
    assert non_admin_direct_call.status_code == 403

    # Complete real TOTP enrollment and session-bound verification in Identity.
    setup = identity_client.post("/auth/mfa/setup", headers=admin_headers)
    assert setup.status_code == 200, setup.text
    code = totp_code(setup.json()["secret"])
    confirmed = identity_client.post(
        "/auth/mfa/confirm", headers=admin_headers, json={"code": code}
    )
    assert confirmed.status_code == 200, confirmed.text

    # Route the BFF's private Identity calls through the actual Identity
    # TestClient. No mocked authorization result or fabricated user payload.
    def identity_call(path, *, user_token, method="GET", payload=None):
        response = identity_client.request(
            method,
            path,
            headers={**service_headers, "X-Identity-User-Token": user_token},
            json=payload if method not in {"GET", "HEAD", "DELETE"} else None,
        )
        if response.status_code == 401:
            raise admin_api.IdentityUnauthorized("Identity rejected the request")
        if response.status_code in {400, 403, 404, 409, 422, 429}:
            raise admin_api.IdentityRequestError(response.status_code)
        if response.status_code >= 500:
            raise admin_api.IdentityUnavailable("Identity private API failed")
        assert response.status_code < 400, response.text
        return response.json()

    monkeypatch.setattr(admin_api, "identity_enabled", lambda: True)
    monkeypatch.setattr(
        admin_api, "admin_users",
        lambda *, user_token, query, status, limit, offset: identity_call(
            "/internal/admin/users?" + urlencode({
                key: value for key, value in {
                    "q": query, "status": status, "limit": limit, "offset": offset
                }.items() if value is not None
            }),
            user_token=user_token,
        ),
    )
    monkeypatch.setattr(
        admin_api, "admin_user_detail",
        lambda *, user_token, user_id: identity_call(
            f"/internal/admin/users/{user_id}", user_token=user_token
        ),
    )
    monkeypatch.setattr(
        admin_api, "admin_roles",
        lambda *, user_token: identity_call(
            "/internal/admin/roles", user_token=user_token
        ),
    )
    monkeypatch.setattr(
        admin_api, "user_action",
        lambda path, *, user_token, payload=None, method="POST": identity_call(
            path, user_token=user_token, method=method, payload=payload
        ),
    )

    directory = saas_client.get(
        "/admin/users", params={"q": "phase8_target"}, headers=admin_headers
    )
    assert directory.status_code == 200, directory.text
    assert any(row["id"] == str(target_id) for row in directory.json()["users"])

    detail = saas_client.get(
        f"/admin/users/{target_id}", headers=admin_headers
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["user"]["username"].startswith("phase8_target")

    role_change = saas_client.put(
        f"/admin/users/{target_id}/roles/support",
        headers=admin_headers,
        json={"grant": True},
    )
    assert role_change.status_code == 200, role_change.text
    assert identity_db.execute(
        """SELECT EXISTS(
             SELECT 1 FROM user_roles ur JOIN roles r ON r.id=ur.role_id
             WHERE ur.user_id=%s AND r.code='support'
           ) AS granted""",
        (target_id,),
    ).fetchone()["granted"]

    status_change = saas_client.patch(
        f"/admin/users/{target_id}/status",
        headers=admin_headers,
        json={"status": "suspended", "reason": "Phase 8 integration verification"},
    )
    assert status_change.status_code == 200, status_change.text
    assert identity_db.execute(
        "SELECT status FROM users WHERE id=%s", (target_id,)
    ).fetchone()["status"] == "suspended"

    # An unavailable authoritative owner must produce 503, never a stale
    # projection or a partially composed dashboard.
    monkeypatch.setattr(
        admin_api, "admin_users",
        lambda **_kwargs: (_ for _ in ()).throw(
            admin_api.IdentityUnavailable("simulated Identity outage")
        ),
    )
    unavailable_directory = saas_client.get("/admin/users", headers=admin_headers)
    assert unavailable_directory.status_code == 503

    from saas_core.auth import commerce_client as commerce_auth_client
    monkeypatch.setattr(commerce_auth_client, "commerce_enabled", lambda: True)
    monkeypatch.setattr(
        admin_api, "user_summary",
        lambda: (_ for _ in ()).throw(
            admin_api.IdentityUnavailable("simulated Identity summary outage")
        ),
    )
    monkeypatch.setattr(commerce_auth_client, "admin_financial_summary", lambda: {"paid_orders": 0})
    unavailable_dashboard = saas_client.get("/admin/dashboard", headers=admin_headers)
    assert unavailable_dashboard.status_code == 503
