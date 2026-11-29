from __future__ import annotations
import os
from uuid import uuid4
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

DSN=os.getenv("IDENTITY_TEST_DATABASE_URL","").strip()
EXPECTED=os.getenv("IDENTITY_TEST_DATABASE_NAME","").strip()
pytestmark=pytest.mark.skipif(not DSN or not EXPECTED,reason="requires a disposable Identity PostgreSQL database")

@pytest.fixture(scope="module",autouse=True)
def verify_identity_db():
    with psycopg.connect(DSN,row_factory=dict_row) as conn:
        name=conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if name!=EXPECTED: pytest.fail("Identity tests refuse a non-disposable or unexpected database")
        missing=conn.execute("""SELECT count(*) AS n FROM unnest(%s::text[]) t(name)
                               WHERE to_regclass('public.'||t.name) IS NULL""",
                             (["users","sessions","roles","permissions","user_roles","legal_acceptances","notification_outbox","notification_outbox_audit"],)).fetchone()["n"]
        if missing: pytest.fail("Identity migrations are incomplete")

@pytest.fixture()
def db(verify_identity_db):
    conn=psycopg.connect(DSN,row_factory=dict_row)
    conn.execute("TRUNCATE TABLE users CASCADE")
    conn.execute("TRUNCATE TABLE phone_verifications,notification_outbox,notification_outbox_audit")
    conn.commit()
    try: yield conn
    finally:
        conn.rollback()
        conn.close()

@pytest.fixture()
def client(monkeypatch):
    from identity_service.api import app,get_conn
    monkeypatch.setenv("IDENTITY_SERVICE_TOKEN","identity-test-service-token-"+"x"*24)
    monkeypatch.setenv("IDENTITY_OTP_HMAC_SECRET","identity-test-otp-secret-"+"o"*24)
    from cryptography.fernet import Fernet
    monkeypatch.setenv("IDENTITY_OUTBOX_FERNET_KEY",Fernet.generate_key().decode("ascii"))
    monkeypatch.setenv("IDENTITY_ADMIN_MFA_FERNET_KEY",Fernet.generate_key().decode("ascii"))
    def override():
        with psycopg.connect(DSN,row_factory=dict_row) as conn: yield conn
    app.dependency_overrides[get_conn]=override
    try:
        with TestClient(app) as c: yield c
    finally:
        app.dependency_overrides.pop(get_conn,None)

def headers(token): return {"Authorization":f"Bearer {token}"}

def create_user(conn,username):
    from saas_core.auth.service import hash_password
    row=conn.execute("""INSERT INTO users(public_id,username,password_hash)
                        VALUES (%s,%s,%s) RETURNING id""",
                     ("usr_"+uuid4().hex[:24],username,hash_password("identity-test-password-2026"))).fetchone()
    conn.execute("INSERT INTO user_roles(user_id,role_id) SELECT %s,id FROM roles WHERE code='user'",(row["id"],))
    token="session-"+uuid4().hex
    from saas_core.auth.service import hash_session_token
    conn.execute("INSERT INTO sessions(user_id,token_hash,expires_at) VALUES (%s,%s,now()+interval '1 day')",
                 (row["id"],hash_session_token(token)))
    conn.commit()
    return row["id"],token

def test_health_and_readiness_are_separate(client):
    assert client.get("/health").json()=={"status":"ok","service":"identity"}
    assert client.get("/ready").status_code==200

def test_introspection_returns_stable_user_roles_and_permissions_but_not_secrets(client,db,monkeypatch):
    user_id,token=create_user(db,"identity_customer")
    service="identity-test-service-token-"+"x"*24
    response=client.post("/internal/introspect",headers={"X-Identity-Service-Token":service},
                         json={"token":token})
    assert response.status_code==200,response.text
    principal=response.json()["principal"]
    assert principal["user"]["id"]==str(user_id)
    assert principal["roles"]==["user"]
    assert "sessions" not in principal and "token_hash" not in principal
    assert "password_hash" not in principal["user"]
    denied=client.post("/internal/introspect",json={"token":token})
    assert denied.status_code==401

def test_backup_permission_is_exclusive_to_superadmin_identity_role(client,db):
    service="identity-test-service-token-"+"x"*24
    principals={}
    for role_code, username in (
        ("superadmin","identity_backup_superadmin"),
        ("admin","identity_backup_admin"),
        ("support","identity_backup_support"),
        ("user","identity_backup_user"),
    ):
        user_id,token=create_user(db,username)
        db.execute(
            "DELETE FROM user_roles WHERE user_id=%s",(user_id,)
        )
        db.execute(
            """INSERT INTO user_roles(user_id,role_id)
               SELECT %s,id FROM roles WHERE code=%s""",
            (user_id,role_code),
        )
        db.commit()
        response=client.post(
            "/internal/introspect",
            headers={"X-Identity-Service-Token":service},
            json={"token":token},
        )
        assert response.status_code==200,response.text
        principals[role_code]=response.json()["principal"]

    assert "backups.manage" in principals["superadmin"]["permissions"]
    for role_code in ("admin","support","user"):
        assert "backups.manage" not in principals[role_code]["permissions"]


def test_expired_and_revoked_sessions_fail_closed(client,db):
    user_id,token=create_user(db,"identity_revoked")
    db.execute("UPDATE sessions SET revoked_at=now() WHERE user_id=%s",(user_id,));db.commit()
    response=client.post("/internal/introspect",headers={"X-Identity-Service-Token":"identity-test-service-token-"+"x"*24},
                         json={"token":token})
    assert response.status_code==401

def test_user_cannot_assign_roles_or_change_another_users_status_via_public_api(client):
    assert client.put("/internal/users/"+str(uuid4())+"/roles/admin",json={"grant":True}).status_code==401
    assert client.post("/internal/users/"+str(uuid4())+"/status",json={"status":"suspended","reason":"policy review"}).status_code==401

def test_login_uses_argon2_and_sets_http_only_cookie(client,db):
    from saas_core.auth.service import hash_password
    db.execute("INSERT INTO users(public_id,username,password_hash) VALUES ('usr_identitylogin000000000000','identity_login',%s)",
               (hash_password("identity-login-password-2026"),))
    db.commit()
    response=client.post("/auth/login",json={"username":"identity_login","password":"identity-login-password-2026"})
    assert response.status_code==200,response.text
    assert "tloomberg_session" in response.cookies
    bad=client.post("/auth/login",json={"username":"identity_login","password":"wrong-password"})
    assert bad.status_code==401

def test_signup_fails_closed_without_legal_versions(client,monkeypatch):
    monkeypatch.delenv("IDENTITY_TERMS_VERSION",raising=False)
    monkeypatch.delenv("IDENTITY_PRIVACY_VERSION",raising=False)
    response=client.post("/auth/register",json={"username":"new_identity_user",
        "password":"identity-signup-password-2026","terms_accepted":True,
        "terms_version":"v1","privacy_version":"v1"})
    assert response.status_code==503

def test_session_listing_and_revocation_are_scoped_to_owner(client,db):
    user_id,token=create_user(db,"identity_sessions")
    other_id,other_token=create_user(db,"identity_other")
    service="identity-test-service-token-"+"x"*24
    h={"X-Identity-Service-Token":service,"X-Identity-User-Token":token}
    rows=client.get("/internal/sessions",headers=h)
    assert rows.status_code==200
    assert len(rows.json()["sessions"])==1
    session_id=rows.json()["sessions"][0]["id"]
    assert client.delete("/internal/sessions/"+session_id,headers=h).status_code==409
    other_session=db.execute("SELECT id FROM sessions WHERE user_id=%s",(other_id,)).fetchone()["id"]
    assert client.delete("/internal/sessions/"+str(other_session),headers=h).status_code==404
    assert client.post("/internal/sessions/revoke-others",headers=h).status_code==200



def test_phone_otp_login_queues_encrypted_delivery_and_is_single_use(client,db,monkeypatch):
    from cryptography.fernet import Fernet
    phone="+989121234789"
    user_id=db.execute(
        """INSERT INTO users(public_id,phone_e164,phone_verified_at)
           VALUES (%s,%s,now()) RETURNING id""",
        ("usr_"+uuid4().hex[:24],phone),
    ).fetchone()["id"]
    db.execute(
        """INSERT INTO user_roles(user_id,role_id)
           SELECT %s,id FROM roles WHERE code='user'""",(user_id,)
    )
    db.execute(
        """INSERT INTO auth_identities(user_id,provider,provider_subject)
           VALUES (%s,'phone_otp',%s)""",(user_id,phone)
    )
    db.commit()

    requested=client.post("/auth/phone/request",json={"phone":phone,"purpose":"login"})
    assert requested.status_code==200,requested.text
    challenge=db.execute(
        """SELECT otp_hash FROM phone_verifications
           WHERE phone_e164=%s AND purpose='login' ORDER BY created_at DESC LIMIT 1""",
        (phone,),
    ).fetchone()
    outbox=db.execute(
        """SELECT destination_token,payload FROM notification_outbox
           WHERE channel='sms' AND template_code='phone_otp'
           ORDER BY created_at DESC LIMIT 1"""
    ).fetchone()
    cipher=Fernet(__import__("os").environ["IDENTITY_OUTBOX_FERNET_KEY"].encode("ascii"))
    destination=cipher.decrypt(outbox["destination_token"].encode("ascii")).decode("utf-8")
    encrypted=outbox["payload"]["encrypted_payload"]
    otp_payload=__import__("json").loads(cipher.decrypt(encrypted.encode("ascii")).decode("utf-8"))
    assert destination==phone
    assert otp_payload["purpose"]=="login"
    assert otp_payload["otp"].isdigit() and len(otp_payload["otp"])==6
    assert len(challenge["otp_hash"]) == 64
    assert challenge["otp_hash"] != otp_payload["otp"]

    verified=client.post("/auth/phone/verify",json={
        "phone":phone,"purpose":"login","otp":otp_payload["otp"]
    })
    assert verified.status_code==200,verified.text
    assert verified.json()["authenticated"] is True
    assert "tloomberg_session" in verified.cookies

    replay=client.post("/auth/phone/verify",json={
        "phone":phone,"purpose":"login","otp":otp_payload["otp"]
    })
    assert replay.status_code==401


def test_privileged_identity_mutations_require_recent_session_mfa(client,db):
    actor_id,actor_token=create_user(db,"identity_superadmin_without_mfa")
    target_id,_target_token=create_user(db,"identity_target_for_admin")
    db.execute(
        """INSERT INTO user_roles(user_id,role_id)
           SELECT %s,id FROM roles WHERE code='superadmin'""",(actor_id,)
    )
    db.commit()
    headers={
        "X-Identity-Service-Token":"identity-test-service-token-"+"x"*24,
        "X-Identity-User-Token":actor_token,
    }
    response=client.post(
        f"/internal/users/{target_id}/status",
        headers=headers,
        json={"status":"suspended","reason":"security review"},
    )
    assert response.status_code==403,response.text
    assert db.execute("SELECT status FROM users WHERE id=%s",(target_id,)).fetchone()["status"]=="active"


def test_password_registration_persists_immutable_legal_acceptance_and_starts_session(client,db,monkeypatch):
    monkeypatch.setenv("IDENTITY_TERMS_VERSION","terms-2026-01")
    monkeypatch.setenv("IDENTITY_PRIVACY_VERSION","privacy-2026-01")
    response=client.post("/auth/register",json={
        "username":"identity_new_account",
        "password":"identity-registration-password-2026",
        "display_name":"Identity New Account",
        "terms_accepted":True,
        "terms_version":"terms-2026-01",
        "privacy_version":"privacy-2026-01",
    })
    assert response.status_code==201,response.text
    user_id=response.json()["user"]["id"]
    assert "tloomberg_session" in response.cookies
    user=db.execute("SELECT password_hash FROM users WHERE id=%s",(user_id,)).fetchone()
    assert user and user["password_hash"] != "identity-registration-password-2026"
    acceptance=db.execute(
        """SELECT terms_version,privacy_version FROM legal_acceptances WHERE user_id=%s""",
        (user_id,),
    ).fetchone()
    assert acceptance=={"terms_version":"terms-2026-01","privacy_version":"privacy-2026-01"}
    with pytest.raises(psycopg.errors.RaiseException):
        db.execute("UPDATE legal_acceptances SET terms_version='tampered' WHERE user_id=%s",(user_id,))


def test_private_user_authorization_returns_minimal_active_role_projection(client,db):
    user_id,token=create_user(db,"identity_support_assignee")
    db.execute("DELETE FROM user_roles WHERE user_id=%s",(user_id,))
    db.execute(
        """INSERT INTO user_roles(user_id,role_id)
           SELECT %s,id FROM roles WHERE code='support'""",
        (user_id,),
    )
    db.commit()
    service="identity-test-service-token-"+"x"*24
    response=client.get(
        f"/internal/users/{user_id}/authorization",
        headers={"X-Identity-Service-Token":service},
    )
    assert response.status_code==200,response.text
    assert response.json()=={"active":True,"roles":["support"]}

    forbidden=client.get(f"/internal/users/{user_id}/authorization")
    assert forbidden.status_code==401

    db.execute("UPDATE users SET status='suspended' WHERE id=%s",(user_id,))
    db.commit()
    suspended=client.get(
        f"/internal/users/{user_id}/authorization",
        headers={"X-Identity-Service-Token":service},
    )
    assert suspended.status_code==200
    assert suspended.json()=={"active":False,"roles":["support"]}


def test_private_commerce_projection_exposes_only_required_user_fields(client,db):
    user_id,token=create_user(db,"identity_commerce_projection")
    service="identity-test-service-token-"+"x"*24
    response=client.get(
        f"/internal/users/{user_id}/commerce-projection",
        headers={"X-Identity-Service-Token":service},
    )
    assert response.status_code==200,response.text
    user=response.json()["user"]
    assert user["id"]==str(user_id)
    assert user["status"]=="active"
    assert "phone_verified_at" in user
    assert "password_hash" not in user
    assert "email" not in user
    assert "roles" not in response.json()
    assert client.get(f"/internal/users/{user_id}/commerce-projection").status_code==401


def test_private_identity_summary_exposes_only_aggregate_user_metrics(client,db):
    create_user(db,"identity_summary_customer")
    service="identity-test-service-token-"+"x"*24
    response=client.get(
        "/internal/users/summary",
        headers={"X-Identity-Service-Token":service},
    )
    assert response.status_code==200,response.text
    summary=response.json()
    assert summary["total_users"]==1
    assert summary["active_users"]==1
    assert summary["new_users_30d"]==1
    assert "users" not in summary

    denied=client.get("/internal/users/summary")
    assert denied.status_code==401



def test_superadmin_directory_requires_identity_service_token_superadmin_and_recent_mfa(client,db):
    from saas_core.auth.mfa import totp_code

    actor_id, actor_token = create_user(db, "identity_admin_directory_root")
    target_id, _target_token = create_user(db, "identity_admin_directory_target")
    db.execute("DELETE FROM user_roles WHERE user_id=%s", (actor_id,))
    db.execute(
        "INSERT INTO user_roles(user_id,role_id) SELECT %s,id FROM roles WHERE code='superadmin'",
        (actor_id,),
    )
    db.commit()

    service_token = "identity-test-service-token-" + "x" * 24
    headers = {
        "X-Identity-Service-Token": service_token,
        "X-Identity-User-Token": actor_token,
    }
    assert client.get("/internal/admin/users").status_code == 401
    assert client.get(
        "/internal/admin/users",
        headers={"X-Identity-Service-Token": service_token},
    ).status_code == 401

    # A correct superadmin role is not enough: the browser session must have
    # a recently verified MFA proof before any privileged directory data ships.
    response = client.get("/internal/admin/users", headers=headers)
    assert response.status_code == 403, response.text

    assert client.get("/internal/mfa/status", headers=headers).status_code == 200
    assert client.post("/internal/mfa/setup").status_code == 401
    enrolled = client.post("/internal/mfa/setup", headers=headers)
    assert enrolled.status_code == 200, enrolled.text
    confirmed = client.post(
        "/internal/mfa/confirm",
        headers=headers,
        json={"code": totp_code(enrolled.json()["secret"])},
    )
    assert confirmed.status_code == 200, confirmed.text
    mfa_status = client.get("/internal/mfa/status", headers=headers)
    assert mfa_status.status_code == 200, mfa_status.text
    assert mfa_status.json() == {"enabled": True, "verified_for_session": True}

    # Invalid pagination is rejected at the Identity HTTP contract.
    for query in ("limit=0", "limit=101", "offset=-1", "offset=10001"):
        invalid_page = client.get("/internal/admin/users?" + query, headers=headers)
        assert invalid_page.status_code == 422, (query, invalid_page.text)

    directory = client.get("/internal/admin/users?limit=10&offset=0", headers=headers)
    assert directory.status_code == 200, directory.text
    payload = directory.json()
    assert payload["total"] == 2
    assert {row["id"] for row in payload["users"]} == {str(actor_id), str(target_id)}
    target = next(row for row in payload["users"] if row["id"] == str(target_id))
    assert target["roles"] == ["user"]
    assert "password_hash" not in target and "email" not in target

    detail = client.get(f"/internal/admin/users/{target_id}", headers=headers)
    assert detail.status_code == 200, detail.text
    assert detail.json()["user"]["id"] == str(target_id)
    assert "password_hash" not in detail.json()["user"]

    roles = client.get("/internal/admin/roles", headers=headers)
    assert roles.status_code == 200, roles.text
    catalogue = {row["code"]: row for row in roles.json()["roles"]}
    assert catalogue["admin"]["manageable"] is True
    assert catalogue["support"]["manageable"] is True
    assert catalogue["superadmin"]["manageable"] is False

    # The role editor cannot grant the Super Admin role even to another user.
    prohibited = client.put(
        f"/internal/users/{target_id}/roles/superadmin",
        headers=headers,
        json={"grant": True},
    )
    assert prohibited.status_code == 409, prohibited.text
    assert db.execute(
        """SELECT count(*) AS n FROM user_roles ur
           JOIN roles r ON r.id=ur.role_id
           WHERE ur.user_id=%s AND r.code='superadmin'""",
        (target_id,),
    ).fetchone()["n"] == 0

    # A Super Admin cannot edit their own role set through this endpoint.
    self_change = client.put(
        f"/internal/users/{actor_id}/roles/admin",
        headers=headers,
        json={"grant": True},
    )
    assert self_change.status_code == 409, self_change.text

    changed = client.post(
        f"/internal/users/{target_id}/status",
        headers=headers,
        json={"status": "suspended", "reason": "admin directory integration test"},
    )
    assert changed.status_code == 200, changed.text
    assert db.execute("SELECT status FROM users WHERE id=%s", (target_id,)).fetchone()["status"] == "suspended"

    audit = client.get(
        "/internal/admin/audit-logs?action=identity.user.status",
        headers=headers,
    )
    assert audit.status_code == 200, audit.text
    assert audit.json()["total"] >= 1
    assert any(row["target_id"] == str(target_id) for row in audit.json()["logs"])


def test_superadmin_directory_rejects_non_superadmin_even_with_users_read_and_mfa(client,db):
    from identity_service.api import _mfa_cipher
    from saas_core.auth.service import hash_session_token

    actor_id, actor_token = create_user(db, "identity_admin_directory_regular_admin")
    db.execute("DELETE FROM user_roles WHERE user_id=%s", (actor_id,))
    db.execute(
        "INSERT INTO user_roles(user_id,role_id) SELECT %s,id FROM roles WHERE code='admin'",
        (actor_id,),
    )
    # Model a misconfigured administrator role that was accidentally granted
    # the console permission; the explicit Super Admin role check must still deny it.
    db.execute(
        """INSERT INTO role_permissions(role_id,permission_id)
           SELECT r.id,p.id FROM roles r JOIN permissions p ON p.code='superadmin.console.access'
           WHERE r.code='admin' ON CONFLICT DO NOTHING"""
    )
    encrypted_secret = _mfa_cipher().encrypt(b"JBSWY3DPEHPK3PXP").decode("ascii")
    db.execute(
        """INSERT INTO user_admin_mfa(user_id,encrypted_secret,enabled_at,last_verified_counter)
           VALUES (%s,%s,now(),100)""",
        (actor_id, encrypted_secret),
    )
    db.execute(
        "UPDATE sessions SET mfa_verified_at=now() WHERE token_hash=%s",
        (hash_session_token(actor_token),),
    )
    db.commit()

    service_token = "identity-test-service-token-" + "x" * 24
    headers = {
        "X-Identity-Service-Token": service_token,
        "X-Identity-User-Token": actor_token,
    }
    principal = client.post(
        "/internal/introspect",
        headers={"X-Identity-Service-Token": service_token},
        json={"token": actor_token},
    )
    assert principal.status_code == 200, principal.text
    assert "users.read" in principal.json()["principal"]["permissions"]
    assert "superadmin.console.access" in principal.json()["principal"]["permissions"]
    assert "admin" in principal.json()["principal"]["roles"]
    assert "superadmin" not in principal.json()["principal"]["roles"]
    assert principal.json()["principal"]["mfa_enabled"] is True
    assert principal.json()["principal"]["mfa_verified_at"] is not None

    response = client.get("/internal/admin/users", headers=headers)
    assert response.status_code == 403



def test_superadmin_direct_api_security_matrix_covers_rbac_mfa_and_session_binding(client,db):
    """Every Identity-owned Super Admin API must independently enforce service auth,
    a live actor session, the Super Admin role, the endpoint permission and recent
    MFA bound to that exact session.
    """
    from saas_core.auth.mfa import totp_code
    from saas_core.auth.service import hash_session_token

    service_token = "identity-test-service-token-" + "x" * 24
    service_headers = {"X-Identity-Service-Token": service_token}

    root_id, root_token = create_user(db, "identity_matrix_root")
    target_id, _ = create_user(db, "identity_matrix_target")
    nonroot_id, nonroot_token = create_user(db, "identity_matrix_admin")
    required = ("superadmin.console.access", "users.read", "users.manage",
                "roles.manage", "audit.read")

    # Build an intentionally over-privileged ordinary admin. The explicit
    # superadmin role check must still prevent direct API access.
    db.execute("DELETE FROM user_roles WHERE user_id IN (%s,%s)", (root_id, nonroot_id))
    db.execute(
        "INSERT INTO user_roles(user_id,role_id) SELECT %s,id FROM roles WHERE code='superadmin'",
        (root_id,),
    )
    db.execute(
        "INSERT INTO user_roles(user_id,role_id) SELECT %s,id FROM roles WHERE code='admin'",
        (nonroot_id,),
    )
    for permission in required:
        db.execute(
            """INSERT INTO role_permissions(role_id,permission_id)
               SELECT r.id,p.id FROM roles r CROSS JOIN permissions p
               WHERE r.code='admin' AND p.code=%s ON CONFLICT DO NOTHING""",
            (permission,),
        )
    # Even a fully permissioned non-superadmin with an enabled MFA device and
    # a fresh MFA timestamp must not cross the role boundary.
    encrypted = __import__("identity_service.api", fromlist=["_mfa_cipher"])._mfa_cipher().encrypt(
        b"JBSWY3DPEHPK3PXP"
    ).decode("ascii")
    db.execute(
        """INSERT INTO user_admin_mfa(user_id,encrypted_secret,enabled_at,last_verified_counter)
           VALUES (%s,%s,now(),100)""",
        (nonroot_id, encrypted),
    )
    db.execute(
        "UPDATE sessions SET mfa_verified_at=now() WHERE token_hash=%s",
        (hash_session_token(nonroot_token),),
    )
    db.commit()

    base = [
        ("GET", "/internal/admin/users", None),
        ("GET", f"/internal/admin/users/{target_id}", None),
        ("GET", "/internal/admin/roles", None),
        ("GET", "/internal/admin/audit-logs", None),
        ("POST", f"/internal/users/{target_id}/status",
         {"status": "suspended", "reason": "security matrix test"}),
        ("PUT", f"/internal/users/{target_id}/roles/support", {"grant": True}),
    ]

    def call(method, path, token=None, *, service=True, payload=None):
        headers = dict(service_headers) if service else {}
        if token:
            headers["X-Identity-User-Token"] = token
        return client.request(method, path, headers=headers, json=payload)

    # A private endpoint is never public, even when a valid user session is
    # supplied without the independent service credential.
    for method, path, payload in base:
        assert call(method, path, root_token, service=False, payload=payload).status_code == 401
        assert call(method, path, None, service=True, payload=payload).status_code == 401

    # An ordinary admin with every relevant permission and fresh MFA still
    # cannot call any Super Admin endpoint directly.
    for method, path, payload in base:
        denied = call(method, path, nonroot_token, payload=payload)
        assert denied.status_code == 403, (method, path, denied.text)

    # Correct role and service authentication are still insufficient before
    # the current browser session completes TOTP verification.
    for method, path, payload in base:
        denied = call(method, path, root_token, payload=payload)
        assert denied.status_code == 403, (method, path, denied.text)

    # Enroll and verify MFA through the actual private Identity HTTP endpoints.
    root_headers = {
        **service_headers,
        "X-Identity-User-Token": root_token,
    }
    setup = client.post("/internal/mfa/setup", headers=root_headers)
    assert setup.status_code == 200, setup.text
    confirmed = client.post(
        "/internal/mfa/confirm",
        headers=root_headers,
        json={"code": totp_code(setup.json()["secret"])},
    )
    assert confirmed.status_code == 200, confirmed.text

    # A second session for the same Super Admin must not inherit the first
    # session's MFA proof.
    second_token = "session-" + uuid4().hex
    db.execute(
        "INSERT INTO sessions(user_id,token_hash,expires_at) VALUES (%s,%s,now()+interval '1 day')",
        (root_id, hash_session_token(second_token)),
    )
    db.commit()
    sibling = call("GET", "/internal/admin/users", second_token)
    assert sibling.status_code == 403, sibling.text

    # Once this exact session has verified MFA, direct API calls are authorized
    # only for the explicit permission assigned to the Super Admin role.
    for method, path, payload in base[:4]:
        allowed = call(method, path, root_token)
        assert allowed.status_code == 200, (method, path, allowed.text)

    role_change = call(
        "PUT", f"/internal/users/{target_id}/roles/support", root_token,
        payload={"grant": True},
    )
    assert role_change.status_code == 200, role_change.text
    assert db.execute(
        """SELECT EXISTS(SELECT 1 FROM user_roles ur JOIN roles r ON r.id=ur.role_id
           WHERE ur.user_id=%s AND r.code='support') AS granted""",
        (target_id,),
    ).fetchone()["granted"] is True

    status_change = call(
        "POST", f"/internal/users/{target_id}/status", root_token,
        payload={"status": "suspended", "reason": "security matrix test"},
    )
    assert status_change.status_code == 200, status_change.text
    assert db.execute(
        "SELECT status FROM users WHERE id=%s", (target_id,)
    ).fetchone()["status"] == "suspended"

    # Logout revokes the authoritative Identity session. Possession of the
    # old bearer token plus the service token must no longer authorize requests.
    logged_out = client.post("/auth/logout", headers={"Authorization": f"Bearer {root_token}"})
    assert logged_out.status_code == 200, logged_out.text
    revoked = call("GET", "/internal/admin/users", root_token)
    assert revoked.status_code == 401, revoked.text


def _insert_encrypted_otp_outbox_row(conn, cipher):
    import json

    from uuid import uuid4
    destination = cipher.encrypt(b"+989000000001").decode("ascii")
    encrypted_payload = cipher.encrypt(
        json.dumps({"otp": "246802", "purpose": "login"}).encode("utf-8")
    ).decode("ascii")
    row = conn.execute(
        """INSERT INTO notification_outbox(
               channel,template_code,destination_token,payload,idempotency_key
           ) VALUES ('sms','phone_otp',%s,%s::jsonb,%s)
           RETURNING id,kavenegar_local_id""",
        (
            destination,
            json.dumps({"encrypted_payload": encrypted_payload}),
            "identity-otp-" + uuid4().hex,
        ),
    ).fetchone()
    conn.commit()
    return row


def test_identity_kavenegar_outbox_reuses_provider_localid_after_ambiguous_response(db):
    import json
    from cryptography.fernet import Fernet
    from saas_core.notifications import SmsDeliveryError, dispatch_sms_batch

    cipher = Fernet.generate_key()
    fernet = Fernet(cipher)
    row = _insert_encrypted_otp_outbox_row(db, fernet)
    calls = []

    class RetrySafeKavenegar:
        def send(self, receptor, message, *, local_id):
            calls.append((receptor, message, local_id))
            if len(calls) == 1:
                raise SmsDeliveryError(
                    "sms_provider_response_unknown",
                    retryable=True,
                    outcome_unknown=True,
                )
            return "kavenegar-message-123"

    sender = RetrySafeKavenegar()
    first = dispatch_sms_batch(
        db,
        sender=sender,
        encryption_key=cipher.decode("ascii"),
        batch_size=1,
        max_attempts=3,
    )
    first_state = db.execute(
        "SELECT status,last_error,attempts,lock_token,kavenegar_local_id FROM notification_outbox WHERE id=%s",
        (row["id"],),
    ).fetchone()
    assert first["deferred"] == 1, {"result": first, "state": first_state, "calls": calls}
    assert first["uncertain"] == 0
    assert calls[0][2] == row["kavenegar_local_id"]

    state = db.execute(
        "SELECT status,kavenegar_local_id,attempts FROM notification_outbox WHERE id=%s",
        (row["id"],),
    ).fetchone()
    assert state["status"] == "pending"
    assert state["kavenegar_local_id"] == row["kavenegar_local_id"]
    assert state["attempts"] == 1

    db.execute(
        "UPDATE notification_outbox SET next_attempt_at=now()-interval '1 second' WHERE id=%s",
        (row["id"],),
    )
    db.commit()
    second = dispatch_sms_batch(
        db,
        sender=sender,
        encryption_key=cipher.decode("ascii"),
        batch_size=1,
        max_attempts=3,
    )
    assert second["delivered"] == 1
    assert len(calls) == 2
    assert calls[0][2] == calls[1][2] == row["kavenegar_local_id"]

    saved = db.execute(
        "SELECT status,provider_message_id,kavenegar_local_id FROM notification_outbox WHERE id=%s",
        (row["id"],),
    ).fetchone()
    assert saved["status"] == "sent"
    assert saved["provider_message_id"] == "kavenegar-message-123"
    assert saved["kavenegar_local_id"] == row["kavenegar_local_id"]


def test_identity_kavenegar_expired_lease_is_quarantined_and_replay_is_audited(db):
    import json
    from cryptography.fernet import Fernet
    from saas_core.notifications import dispatch_sms_batch

    cipher = Fernet.generate_key()
    row = _insert_encrypted_otp_outbox_row(db, Fernet(cipher))
    db.execute(
        """UPDATE notification_outbox
           SET locked_at=now()-interval '3 minutes',lock_token=%s
           WHERE id=%s""",
        (uuid4(), row["id"]),
    )
    db.commit()

    class MustNotSend:
        def send(self, *_args, **_kwargs):
            raise AssertionError("expired leases must not be automatically delivered again")

    result = dispatch_sms_batch(
        db,
        sender=MustNotSend(),
        encryption_key=cipher.decode("ascii"),
        batch_size=1,
    )
    assert result["claimed"] == 0
    state = db.execute(
        "SELECT status,last_error,lock_token FROM notification_outbox WHERE id=%s",
        (row["id"],),
    ).fetchone()
    assert state["status"] == "uncertain"
    assert state["last_error"] == "sms_delivery_lease_expired"
    assert state["lock_token"] is None
    event = db.execute(
        """SELECT action FROM notification_outbox_audit
           WHERE outbox_id=%s AND action='sms.delivery.uncertain'""",
        (row["id"],),
    ).fetchone()
    assert event is not None

    # A human operator explicitly requeues only after checking the stable
    # provider localid. The trigger records this replay as an audit event.
    db.execute(
        """UPDATE notification_outbox
           SET status='pending',next_attempt_at=now(),locked_at=NULL,lock_token=NULL
           WHERE id=%s AND status='uncertain'""",
        (row["id"],),
    )
    db.commit()

    class ReconciledKavenegar:
        def send(self, receptor, message, *, local_id):
            assert local_id == row["kavenegar_local_id"]
            return "existing-kavenegar-message"

    replay = dispatch_sms_batch(
        db,
        sender=ReconciledKavenegar(),
        encryption_key=cipher.decode("ascii"),
        batch_size=1,
    )
    replay_state = db.execute(
        "SELECT status,last_error,attempts,lock_token,kavenegar_local_id,provider_message_id FROM notification_outbox WHERE id=%s",
        (row["id"],),
    ).fetchone()
    assert replay["delivered"] == 1, {"result": replay, "state": replay_state}
    audit = db.execute(
        """SELECT action,metadata->>'kavenegar_local_id' AS local_id
           FROM notification_outbox_audit
           WHERE outbox_id=%s AND action='sms.delivery.explicit_replay'""",
        (row["id"],),
    ).fetchone()
    assert audit is not None
    assert audit["local_id"] == str(row["kavenegar_local_id"])
