"""Live Phase 7 acceptance path using the real Identity and Analytics services.

The test uses only explicitly named disposable PostgreSQL databases. Identity
introspection is performed over HTTP; Analytics consent, ingestion and
dashboard requests pass through the real FastAPI app and its PostgreSQL pool.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import socket
import struct
import threading
import time
from datetime import datetime, timezone
from http.cookies import SimpleCookie
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

import psycopg
import pytest
import uvicorn
from psycopg.rows import dict_row

IDENTITY_DSN = os.getenv("IDENTITY_TEST_DATABASE_URL", "").strip()
IDENTITY_EXPECTED = os.getenv("IDENTITY_TEST_DATABASE_NAME", "").strip()
ANALYTICS_DSN = os.getenv("ANALYTICS_TEST_DATABASE_URL", "").strip()
ANALYTICS_EXPECTED = os.getenv("ANALYTICS_TEST_DATABASE_NAME", "").strip()

pytestmark = pytest.mark.skipif(
    os.getenv("PHASE7_LIVE_E2E") != "1"
    or not all((IDENTITY_DSN, IDENTITY_EXPECTED, ANALYTICS_DSN, ANALYTICS_EXPECTED)),
    reason="run only in the dedicated live Identity/Analytics acceptance step",
)


def _totp(secret: str, counter: int) -> str:
    key = base64.b32decode(secret.upper() + "=" * ((8 - len(secret) % 8) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{value % 1_000_000:06d}"


def _identity_user(conn, role: str, label: str) -> tuple[object, str, str]:
    from saas_core.auth.service import hash_password

    username = "p7_" + label + "_" + uuid4().hex[:10]
    password = "Phase7-live-stack-test-password"
    user_id = conn.execute(
        """INSERT INTO users(public_id,username,display_name,password_hash)
           VALUES (%s,%s,%s,%s) RETURNING id""",
        (
            "usr_" + uuid4().hex[:24],
            username,
            "Phase 7 live acceptance",
            hash_password(password),
        ),
    ).fetchone()["id"]
    conn.execute(
        """INSERT INTO user_roles(user_id,role_id)
           SELECT %s,id FROM roles WHERE code=%s""",
        (user_id, role),
    )
    return user_id, username, password


def _start_http_service(app):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(128)
    port = listener.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, log_level="critical", access_log=False, lifespan="on")
    )
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True
    )
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if not thread.is_alive():
            raise RuntimeError("Identity HTTP service exited during startup")
        try:
            _http_json(base_url + "/ready")
            return base_url, server, thread
        except Exception:
            time.sleep(0.1)
    server.should_exit = True
    thread.join(timeout=5)
    raise RuntimeError("Identity HTTP service did not become ready")


def _http_json(url: str, *, method: str = "GET", token: str | None = None,
               service_token: str | None = None, payload: dict | None = None,
               capture_headers: bool = False):
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload, separators=(",", ":")).encode()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if service_token:
        headers["X-Identity-Service-Token"] = service_token
    request = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=5) as response:
            raw = response.read(64 * 1024)
            result = (response.status, json.loads(raw) if raw else {})
            return (*result, response.headers) if capture_headers else result
    except HTTPError as exc:
        raw = exc.read(64 * 1024)
        result = (exc.code, json.loads(raw) if raw else {})
        return (*result, exc.headers) if capture_headers else result
    except (URLError, TimeoutError) as exc:
        raise AssertionError(f"HTTP request failed for {url}: {exc}") from exc


def _login_identity_user(identity_url: str, username: str, password: str) -> str:
    status, payload, headers = _http_json(
        identity_url + "/auth/login",
        method="POST",
        payload={"username": username, "password": password},
        capture_headers=True,
    )
    assert status == 200 and payload.get("authenticated") is True, payload
    cookie = SimpleCookie()
    cookie.load(headers.get("Set-Cookie", ""))
    assert "tloomberg_session" in cookie, "Identity login did not issue its session cookie"
    return cookie["tloomberg_session"].value


class _LiveResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload, ensure_ascii=False)

    def json(self):
        return self._payload


class _LiveAnalyticsClient:
    """Small urllib client so the live acceptance test has no extra HTTP dependency."""
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def _request(self, method: str, path: str, *, headers=None, json_body=None):
        authorization = (headers or {}).get("Authorization", "")
        token = authorization.removeprefix("Bearer ").strip() or None
        status, payload = _http_json(
            self.base_url + path, method=method, token=token, payload=json_body
        )
        return _LiveResponse(status, payload)

    def get(self, path: str, *, headers=None):
        return self._request("GET", path, headers=headers)

    def put(self, path: str, *, headers=None, json=None):
        return self._request("PUT", path, headers=headers, json_body=json)

    def post(self, path: str, *, headers=None, json=None):
        return self._request("POST", path, headers=headers, json_body=json)


def _process_analytics_jobs():
    from analytics_service.timeline import run_once as reconstruct_once
    from analytics_service.feature_store.worker import run_once as feature_once

    worker_id = "phase7-live-e2e-" + uuid4().hex[:10]
    with psycopg.connect(ANALYTICS_DSN, row_factory=dict_row) as conn:
        for _ in range(100):
            if not reconstruct_once(conn, worker_id=worker_id):
                break
        else:
            pytest.fail("timeline reconstruction did not drain its disposable test queue")

    for _ in range(200):
        if not feature_once(ANALYTICS_DSN, owner=worker_id):
            break
    else:
        pytest.fail("Feature Store worker did not drain its disposable test queue")


def _send_consent_and_event(client, token: str):
    consent = client.put(
        "/analytics/consent",
        headers={"Authorization": f"Bearer {token}"},
        json={"product_analytics": True},
    )
    assert consent.status_code == 200, consent.text

    now = datetime.now(timezone.utc)
    client_instance_id = str(uuid4())
    navigation_id = str(uuid4())
    occurred_at = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    events = [
        {
            "client_event_id": str(uuid4()),
            "event_schema_version": 1,
            "client_instance_id": client_instance_id,
            "client_sequence": 1,
            "client_occurred_at": occurred_at,
            "event_name": "page_view",
            "page_path": "/market",
            "page_key": "market",
            "navigation_id": navigation_id,
        },
        {
            "client_event_id": str(uuid4()),
            "event_schema_version": 1,
            "client_instance_id": client_instance_id,
            "client_sequence": 2,
            "client_occurred_at": occurred_at,
            "event_name": "feature_view",
            "page_path": "/market",
            "page_key": "market",
        },
    ]
    response = client.post(
        "/analytics/events",
        headers={"Authorization": f"Bearer {token}"},
        json={"events": events},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result.get("inserted") == 2, result


def test_phase7_live_identity_consent_ingestion_workers_and_dashboard(monkeypatch):
    """Prove the live Identity -> consent/event -> workers -> dashboard chain."""
    service_token = "phase7-identity-service-token-" + uuid4().hex
    notification_token = "phase7-notification-service-token-" + uuid4().hex
    from cryptography.fernet import Fernet

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("IDENTITY_DATABASE_URL", IDENTITY_DSN)
    monkeypatch.setenv("IDENTITY_EXPECTED_DATABASE_NAME", IDENTITY_EXPECTED)
    monkeypatch.setenv("IDENTITY_SERVICE_TOKEN", service_token)
    monkeypatch.setenv("NOTIFICATION_IDENTITY_SERVICE_TOKEN", notification_token)
    monkeypatch.setenv("IDENTITY_OTP_HMAC_SECRET", "phase7-otp-secret-" + uuid4().hex)
    monkeypatch.setenv("IDENTITY_OUTBOX_FERNET_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setenv("IDENTITY_ADMIN_MFA_FERNET_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setenv("ANALYTICS_DATABASE_URL", ANALYTICS_DSN)
    monkeypatch.setenv("ANALYTICS_EXPECTED_DATABASE_NAME", ANALYTICS_EXPECTED)
    monkeypatch.setenv("ANALYTICS_DB_POOL_MIN", "1")
    monkeypatch.setenv("ANALYTICS_DB_POOL_MAX", "4")
    monkeypatch.setenv("ANALYTICS_DB_POOL_TIMEOUT_SECONDS", "3")
    monkeypatch.setenv("IDENTITY_SERVICE_URL", "http://127.0.0.1:1")

    identity_ids: list[object] = []
    analytics_user_ids: list[object] = []
    admin_id = None
    admin_token = None
    identity_server = None
    identity_thread = None
    identity_url = None
    analytics_server = None
    analytics_thread = None
    analytics_url = None

    with psycopg.connect(IDENTITY_DSN, row_factory=dict_row) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        assert actual == IDENTITY_EXPECTED
        admin_id, admin_username, admin_password = _identity_user(conn, "superadmin", "admin")
        identity_ids.append(admin_id)
        users = []
        for index in range(5):
            user_id, username, password = _identity_user(conn, "user", f"visitor{index}")
            identity_ids.append(user_id)
            analytics_user_ids.append(user_id)
            users.append((user_id, username, password))
        conn.commit()

    try:
        import identity_service.api as identity_api
        import analytics_service.api as analytics_api

        identity_url, identity_server, identity_thread = _start_http_service(identity_api.app)
        monkeypatch.setenv("IDENTITY_SERVICE_URL", identity_url)
        admin_token = _login_identity_user(identity_url, admin_username, admin_password)
        users = [
            (user_id, _login_identity_user(identity_url, username, password))
            for user_id, username, password in users
        ]
        analytics_url, analytics_server, analytics_thread = _start_http_service(analytics_api.app)

        # The admin is authenticated by a real Identity session and completes
        # the actual TOTP enrollment and session verification endpoints.
        status, setup = _http_json(
            identity_url + "/auth/mfa/setup",
            method="POST",
            token=admin_token,
        )
        assert status == 200, setup
        secret = setup["secret"]
        current_counter = int(time.time() // 30)
        confirm_code = _totp(secret, current_counter)
        status, confirmed = _http_json(
            identity_url + "/auth/mfa/confirm",
            method="POST",
            token=admin_token,
            payload={"code": confirm_code},
        )
        assert status == 200 and confirmed["enabled"] is True, confirmed

        while True:
            verify_counter = int(time.time() // 30)
            verify_code = _totp(secret, verify_counter)
            if verify_counter > current_counter and verify_code != confirm_code:
                break
            time.sleep(0.1)
        status, verified = _http_json(
            identity_url + "/auth/mfa/verify",
            method="POST",
            token=admin_token,
            payload={"code": verify_code},
        )
        assert status == 200 and verified["verified"] is True, verified

        status, principal = _http_json(
            identity_url + "/internal/introspect",
            method="POST",
            service_token=service_token,
            payload={"token": admin_token},
        )
        assert status == 200, principal
        assert "superadmin" in principal["principal"]["roles"]
        assert "analytics.read" in principal["principal"]["permissions"]
        assert principal["principal"]["mfa_enabled"] is True
        assert principal["principal"]["mfa_verified_at"] is not None

        with _LiveAnalyticsClient(analytics_url) as client:
            assert client.get("/ready").status_code == 200

            # First four distinct owners: all dashboard panels must render a
            # suppressed cohort, even though the raw materializations exist.
            for _user_id, token in users[:4]:
                _send_consent_and_event(client, token)
            _process_analytics_jobs()

            section_paths = (
                "overview", "engagement", "features", "navigation",
                "friction", "data-quality", "metadata",
            )
            small_cohort_responses = {}
            admin_headers = {"Authorization": f"Bearer {admin_token}"}
            for section in section_paths:
                response = client.get(
                    f"/analytics/admin/dashboard/{section}?period=30d",
                    headers=admin_headers,
                )
                assert response.status_code == 200, response.text
                payload = response.json()
                small_cohort_responses[section] = payload
                assert payload["metadata"]["availability_status"] == "suppressed"
                assert payload["metadata"]["data_as_of"] is None
                assert payload["metadata"]["latest_materialization_published_at"] is None
                assert "owner_user_id" not in response.text
                assert "analytics_session_id" not in response.text
                assert "source_event_id" not in response.text

            assert (
                small_cohort_responses["overview"]["metrics"]["observed_sessions"]["availability_status"]
                == "suppressed"
            )
            market = next(
                item for item in small_cohort_responses["features"]["pages"]
                if item["semantic_id"] == "market"
            )
            assert market["availability_status"] == "suppressed"
            assert market["value"] is None

            # The fifth independent owner crosses k=5; the same reporting
            # window becomes eligible without changing any upstream limitation.
            _send_consent_and_event(client, users[4][1])
            _process_analytics_jobs()
            overview = client.get(
                "/analytics/admin/dashboard/overview?period=30d",
                headers=admin_headers,
            )
            assert overview.status_code == 200, overview.text
            observed = overview.json()["metrics"]["observed_sessions"]
            assert observed["availability_status"] == "available", observed
            assert observed["value"] == 5, observed
            assert observed["distinct_users"] == 5

            # Render the real admin page in Chromium and proxy its API calls to
            # the two live HTTP services; no dashboard API response is mocked.
            import subprocess
            browser_env = os.environ.copy()
            browser_env.update({
                "PHASE7_LIVE_IDENTITY_URL": identity_url,
                "PHASE7_LIVE_ANALYTICS_URL": analytics_url,
                "PHASE7_LIVE_ADMIN_TOKEN": admin_token,
            })
            browser = subprocess.run(
                ["node", "tests/browser/phase7_admin_dashboard_live.spec.cjs"],
                env=browser_env, capture_output=True, text=True, timeout=90,
            )
            assert browser.returncode == 0, browser.stdout + "\\n" + browser.stderr

            # A different overlapping period is denied, preventing a second
            # view of the same population from being differenced against 30d.
            overlap = client.get(
                "/analytics/admin/dashboard/overview?period=7d",
                headers=admin_headers,
            )
            assert overlap.status_code == 409, overlap.text

            # The actual Identity session is now made stale for privileged
            # analytics. Identity still recognizes the session, but Phase 7's
            # stricter 15-minute MFA window must deny the dashboard.
            from saas_core.auth.service import hash_session_token
            with psycopg.connect(IDENTITY_DSN) as conn:
                conn.execute(
                    """UPDATE sessions SET mfa_verified_at=now()-interval '20 minutes'
                       WHERE token_hash=%s""",
                    (hash_session_token(admin_token),),
                )
            expired_mfa = client.get(
                "/analytics/admin/dashboard/overview?period=30d",
                headers=admin_headers,
            )
            assert expired_mfa.status_code == 403, expired_mfa.text
            with psycopg.connect(ANALYTICS_DSN, row_factory=dict_row) as conn:
                denial = conn.execute(
                    """SELECT action,target_type,target_id FROM analytics_audit_logs
                       WHERE actor_user_id=%s AND target_type='admin_analytics_authorization'
                       ORDER BY created_at DESC LIMIT 1""",
                    (admin_id,),
                ).fetchone()
                assert denial == {
                    "action": "analytics.dashboard.authorization_denied",
                    "target_type": "admin_analytics_authorization",
                    "target_id": "recent_mfa_required",
                }

            # Confirm Identity revocation is authoritative, not a local
            # Analytics cache or caller-supplied role.
            with psycopg.connect(IDENTITY_DSN) as conn:
                conn.execute(
                    "UPDATE sessions SET revoked_at=now() WHERE token_hash=%s",
                    (hash_session_token(admin_token),),
                )
            revoked = client.get(
                "/analytics/admin/dashboard/overview?period=30d",
                headers=admin_headers,
            )
            assert revoked.status_code == 401, revoked.text

    finally:
        if identity_server is not None:
            identity_server.should_exit = True
        if identity_thread is not None:
            identity_thread.join(timeout=10)
        if analytics_server is not None:
            analytics_server.should_exit = True
        if analytics_thread is not None:
            analytics_thread.join(timeout=10)

        # Clean only the two explicitly verified disposable databases.
        if ANALYTICS_EXPECTED == "tloomberg_analytics_test":
            with psycopg.connect(ANALYTICS_DSN, row_factory=dict_row) as conn:
                if analytics_user_ids:
                    conn.execute(
                        "DELETE FROM analytics_feature_materializations WHERE owner_user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
                    conn.execute(
                        "DELETE FROM analytics_sessions WHERE user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
                    conn.execute(
                        "DELETE FROM analytics_events WHERE user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
                    conn.execute(
                        "DELETE FROM analytics_reconstruction_jobs WHERE user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
                    conn.execute(
                        "DELETE FROM analytics_reconstruction_checkpoints WHERE user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
                    conn.execute(
                        "DELETE FROM analytics_user_feature_jobs WHERE user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
                    conn.execute(
                        "DELETE FROM analytics_user_feature_contributions WHERE user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
                    conn.execute(
                        "DELETE FROM analytics_user_feature_rollup_state WHERE user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
                    conn.execute(
                        "DELETE FROM analytics_user_feature_dimension_members WHERE user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
                    conn.execute(
                        "DELETE FROM analytics_ingestion_limits WHERE user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
                    conn.execute(
                        "DELETE FROM analytics_consents WHERE user_id = ANY(%s)",
                        (analytics_user_ids,),
                    )
        if IDENTITY_EXPECTED == "tloomberg_identity_test" and identity_ids:
            with psycopg.connect(IDENTITY_DSN) as conn:
                conn.execute("DELETE FROM user_roles WHERE user_id = ANY(%s)", (identity_ids,))
                conn.execute("DELETE FROM user_admin_mfa WHERE user_id = ANY(%s)", (identity_ids,))
                conn.execute("DELETE FROM sessions WHERE user_id = ANY(%s)", (identity_ids,))
                conn.execute("DELETE FROM auth_identities WHERE user_id = ANY(%s)", (identity_ids,))
                conn.execute("DELETE FROM legal_acceptances WHERE user_id = ANY(%s)", (identity_ids,))
                conn.execute("DELETE FROM users WHERE id = ANY(%s)", (identity_ids,))
