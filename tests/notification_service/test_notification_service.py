from pathlib import Path
from uuid import uuid4
from fastapi.testclient import TestClient
from fastapi import HTTPException
import pytest
ROOT=Path(__file__).resolve().parents[2]

def test_notification_service_exposes_public_and_private_contracts():
 from notification_service.api import app
 paths=set(app.openapi()["paths"])
 assert {"/health","/ready","/notifications","/notifications/{notification_id}/read","/notifications/preferences"} <= paths
 assert "/internal/notifications" not in paths

def test_notification_schema_has_independent_store_idempotency_queue_and_uncertain_state():
 sql=(ROOT/"notification_service/schema/001_notification_core.sql").read_text()
 uncertain_sql=(ROOT/"notification_service/schema/002_uncertain_delivery_outcomes.sql").read_text()
 assert "CREATE TABLE IF NOT EXISTS notifications" in sql
 assert "CREATE TABLE IF NOT EXISTS notification_deliveries" in sql
 assert "CREATE TABLE IF NOT EXISTS notification_idempotency" in sql
 assert "REFERENCES users" not in sql
 assert "'uncertain'" in uncertain_sql
 assert "uncertain_replay" in uncertain_sql
 assert "notification_deliveries_status_check" in uncertain_sql

def test_notification_queue_uses_skip_locked_and_leases():
 source=(ROOT/"notification_service/service.py").read_text()
 assert "FOR UPDATE SKIP LOCKED" in source
 assert "locked_at<now()-interval '5 minutes'" in source
 assert "lock_token" in source

def test_template_allowlist_and_safe_variable_rendering():
 from notification_service.service import _render,TEMPLATES
 assert _render("welcome",{"name":"Mahdi"})[0]=="Welcome Mahdi to Tloomberg"
 assert "<script>" in _render("welcome",{"name":"<script>"})[0]
 assert "&lt;script&gt;" in _render("welcome",{"name":"<script>"})[2]
 assert "arbitrary" not in TEMPLATES

def test_unknown_template_is_rejected():
 from notification_service.service import enqueue
 class Conn: pass
 with pytest.raises(HTTPException) as e:
  enqueue(Conn(),[uuid4()],"custom_html",{},["email"],"idempotency-123")
 assert e.value.status_code==422

def test_idempotency_key_format_is_bounded():
 from notification_service.service import enqueue
 class Conn: pass
 with pytest.raises(HTTPException) as e:
  enqueue(Conn(),[uuid4()],"welcome",{},["in_app"],"x")
 assert e.value.status_code==422

def test_worker_uses_autocommit_for_polling_loop():
 source=(ROOT/"notification_service/worker.py").read_text()
 assert "autocommit=True" in source

def test_identity_contact_endpoint_returns_only_verified_channels():
 source=(ROOT/"identity_service/api.py").read_text()
 assert '"/internal/notification-contact/{user_id}"' in source
 assert 'row["phone_verified_at"]' in source and 'row["email_verified_at"]' in source
 assert "phone_e164" in source and "email" in source

def test_delivery_provider_requires_pinned_https_for_sms_and_starttls_for_email():
 source=(ROOT/"notification_service/providers.py").read_text()
 assert "_validated_sms_webhook_url(url)" in source
 assert "_PinnedHTTPSConnection(host, pinned_ip" in source
 assert "server_hostname=self.host" in source
 assert "Idempotency-Key" in source
 assert "smtp.starttls(context=ssl.create_default_context())" in source
 assert "Authorization" in source
 assert "NOTIFICATION_SMS_WEBHOOK_IDEMPOTENCY_SUPPORTED" in source

def test_notification_api_requires_private_ingest_token():
 source=(ROOT/"notification_service/api.py").read_text()
 assert "NOTIFICATION_INGEST_TOKEN" in source
 assert "hmac.compare_digest" in source
 assert 'include_in_schema=False' in source

def test_notification_cannot_access_arbitrary_user_inbox():
 source=(ROOT/"notification_service/api.py").read_text()
 assert 'user["id"]' in source
 assert "WHERE id=%s AND user_id=%s AND in_app_visible=TRUE" in source

def test_production_configuration_requires_dedicated_database_and_identity_token():
 source=(ROOT/"notification_service/db.py").read_text()
 assert "NOTIFICATION_EXPECTED_DATABASE_NAME" in source
 assert "IDENTITY_SERVICE_TOKEN" in source
 assert "sslmode" in source and "verify-full" in source

def test_notification_worker_uses_separate_scoped_contact_token():
 source=(ROOT/"notification_service/identity.py").read_text()
 identity=(ROOT/"identity_service/api.py").read_text()
 assert "NOTIFICATION_IDENTITY_SERVICE_TOKEN" in source
 assert "X-Notification-Service-Token" in source
 assert '"/internal/notification-contact/{user_id}"' in identity
 assert "def _notification_service_auth" in identity

def test_destination_fingerprints_use_hmac_not_plain_sha256():
 source=(ROOT/"notification_service/service.py").read_text()
 assert "hmac.new(secret.encode(),value.encode(),hashlib.sha256)" in source
 assert "_request_hash(canonical)" in source
 assert "NOTIFICATION_DESTINATION_HMAC_SECRET" in (ROOT/"notification_service/worker.py").read_text()


def test_sms_delivery_uses_keyed_destination_fingerprint():
    source=(ROOT/"notification_service/service.py").read_text()
    assert 'send_sms(dest,body,idempotency_key=row["id"])' in source
    assert "dh=_hash(dest)" not in source

 
def test_sms_webhook_url_requires_exact_public_host_allowlist(monkeypatch):
    import socket
    from notification_service.providers import DeliveryError, _validated_sms_webhook_url

    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_ALLOWED_HOSTS", "sms.example.test")
    # Documentation-only TEST-NET IPs are not globally routable; use a
    # globally routable fixture address for the positive validation case.
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
        ],
    )
    assert _validated_sms_webhook_url("https://sms.example.test/send") == "https://sms.example.test/send"

    for url in (
        "http://sms.example.test/send",
        "https://sms.example.test:invalid/send",
        "https://sms.example.test/send?token=leaked",
        "https://user:pass@sms.example.test/send",
        "https://127.0.0.1/send",
        "https://metadata.google.internal/latest",
        "https://not-allowlisted.example/send",
    ):
        with pytest.raises(DeliveryError):
            _validated_sms_webhook_url(url)


def test_sms_webhook_rejects_dns_resolution_to_private_network(monkeypatch):
    import socket
    from notification_service.providers import DeliveryError, _validated_sms_webhook_url

    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_ALLOWED_HOSTS", "sms.example.test")
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.8", 443))
        ],
    )
    with pytest.raises(DeliveryError, match="non_public"):
        _validated_sms_webhook_url("https://sms.example.test/send")

 
def test_internal_notification_ingest_rejects_missing_and_forged_tokens(monkeypatch):
    from fastapi.testclient import TestClient
    from notification_service.api import app
    from notification_service.db import get_conn

    monkeypatch.setenv("NOTIFICATION_INGEST_TOKEN", "correct-ingest-secret-" + "i" * 32)
    previous = app.dependency_overrides.get(get_conn)
    app.dependency_overrides[get_conn] = lambda: object()
    try:
        with TestClient(app) as client:
            payload = {
                "user_ids": [str(uuid4())],
                "template_key": "security_alert",
                "payload": {},
                "channels": ["in_app"],
                "idempotency_key": "forged-token-test-001",
            }
            missing = client.post("/internal/notifications", json=payload)
            forged = client.post(
                "/internal/notifications",
                headers={"X-Notification-Token": "attacker-controlled-token"},
                json=payload,
            )
            assert missing.status_code == 401
            assert forged.status_code == 401
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_conn, None)
        else:
            app.dependency_overrides[get_conn] = previous


def test_pinned_https_connection_uses_resolved_ip_and_original_tls_hostname(monkeypatch):
    import notification_service.providers as providers

    observed = {}
    class FakeSocket:
        def close(self):
            observed["closed"] = True

    class FakeTLSContext:
        check_hostname = True
        verify_mode = providers.ssl.CERT_REQUIRED
        def wrap_socket(self, raw, *, server_hostname):
            observed["raw_socket"] = raw
            observed["server_hostname"] = server_hostname
            observed["tls_hostname_validation"] = self.check_hostname and self.verify_mode == providers.ssl.CERT_REQUIRED
            return raw

    def fake_create_connection(address, timeout, source_address):
        observed["address"] = address
        observed["timeout"] = timeout
        return FakeSocket()

    monkeypatch.setattr(providers.ssl, "create_default_context", lambda: FakeTLSContext())
    monkeypatch.setattr(providers.socket, "create_connection", fake_create_connection)
    connection = providers._PinnedHTTPSConnection("sms.example.test", "8.8.8.8", timeout=7)
    connection.connect()

    assert observed["address"] == ("8.8.8.8", 443)
    assert observed["server_hostname"] == "sms.example.test"
    assert observed["tls_hostname_validation"] is True
    assert observed["raw_socket"] is connection.sock
    connection.close()
    assert observed["closed"] is True


def test_sms_re_resolves_and_rejects_dns_rebinding_before_connect(monkeypatch):
    import socket
    import notification_service.providers as providers
    from notification_service.providers import DeliveryError, send_sms

    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_URL", "https://sms.example.test/send")
    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_TOKEN", "provider-token")
    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_ALLOWED_HOSTS", "sms.example.test")
    calls = {"count": 0}

    def rebinding_getaddrinfo(*args, **kwargs):
        calls["count"] += 1
        ip = "8.8.8.8" if calls["count"] == 1 else "10.0.0.7"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))]

    class MustNotConnect:
        def __init__(self, *args, **kwargs):
            raise AssertionError("must reject rebound DNS before creating a connection")

    monkeypatch.setattr(providers.socket, "getaddrinfo", rebinding_getaddrinfo)
    monkeypatch.setattr(providers, "_PinnedHTTPSConnection", MustNotConnect)
    with pytest.raises(DeliveryError, match="non_public"):
        send_sms("+989121234567", "test", idempotency_key="delivery-123")
    assert calls["count"] == 2


@pytest.mark.parametrize(("supported", "expected_retryable"), [("false", False), ("true", True)])
def test_sms_ambiguous_transport_error_retries_only_with_declared_provider_idempotency(
    monkeypatch, supported, expected_retryable
):
    import notification_service.providers as providers
    from notification_service.providers import DeliveryError, send_sms

    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_URL", "https://sms.example.test/send")
    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_TOKEN", "provider-token")
    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_ALLOWED_HOSTS", "sms.example.test")
    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_IDEMPOTENCY_SUPPORTED", supported)
    monkeypatch.setattr(providers, "_validated_sms_webhook_url", lambda url: url)
    monkeypatch.setattr(providers, "_resolve_public_sms_ip", lambda host: "8.8.8.8")

    class AmbiguousConnection:
        def __init__(self, host, pinned_ip, *, timeout):
            assert host == "sms.example.test"
            assert pinned_ip == "8.8.8.8"
        def connect(self):
            return None
        def request(self, method, path, *, body, headers):
            assert headers["Idempotency-Key"] == "delivery-123"
            raise OSError("connection lost after request write")
        def close(self):
            return None

    monkeypatch.setattr(providers, "_PinnedHTTPSConnection", AmbiguousConnection)
    with pytest.raises(DeliveryError) as captured:
        send_sms("+989121234567", "test", idempotency_key="delivery-123")
    assert captured.value.outcome_unknown is True
    assert captured.value.retryable is expected_retryable


def test_send_email_message_id_is_deterministic_for_delivery_id(monkeypatch):
    import notification_service.providers as providers
    from notification_service.providers import send_email

    monkeypatch.setenv("NOTIFICATION_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("NOTIFICATION_SMTP_PORT", "587")
    monkeypatch.setenv("NOTIFICATION_EMAIL_FROM", "noreply@example.test")
    seen = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            pass
        def starttls(self, *, context):
            assert context.check_hostname is True
        def send_message(self, message):
            seen.append((message["Message-ID"], message["X-Tloomberg-Delivery-ID"]))
            return {}
        def quit(self):
            return (221, b"bye")
        def close(self):
            return None

    monkeypatch.setattr(providers.smtplib, "SMTP", FakeSMTP)
    send_email("user@example.test", "Subject", "Body", delivery_id="delivery-abc")
    send_email("user@example.test", "Subject", "Body", delivery_id="delivery-abc")
    assert seen[0] == seen[1]
    assert seen[0][1] == "delivery-abc"


def test_send_email_marks_connection_loss_during_data_as_ambiguous(monkeypatch):
    import smtplib
    import notification_service.providers as providers
    from notification_service.providers import DeliveryError, send_email

    monkeypatch.setenv("NOTIFICATION_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("NOTIFICATION_SMTP_PORT", "587")
    monkeypatch.setenv("NOTIFICATION_EMAIL_FROM", "noreply@example.test")

    class DisconnectingSMTP:
        def __init__(self, host, port, timeout):
            pass
        def starttls(self, *, context):
            pass
        def send_message(self, message):
            raise smtplib.SMTPServerDisconnected("disconnected after DATA")
        def quit(self):
            return None
        def close(self):
            return None

    monkeypatch.setattr(providers.smtplib, "SMTP", DisconnectingSMTP)
    with pytest.raises(DeliveryError) as captured:
        send_email("user@example.test", "Subject", "Body", delivery_id="delivery-abc")
    assert captured.value.outcome_unknown is True
    assert captured.value.retryable is False


def test_send_sms_uses_pinned_host_and_stable_delivery_id(monkeypatch):
    import json
    import notification_service.providers as providers
    from notification_service.providers import send_sms

    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_URL", "https://sms.example.test/v1/send")
    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_TOKEN", "provider-token")
    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_ALLOWED_HOSTS", "sms.example.test")
    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_IDEMPOTENCY_SUPPORTED", "false")
    monkeypatch.setattr(providers, "_resolve_public_sms_ip", lambda host: "8.8.8.8")
    observed = {}

    class Response:
        status = 200
        def read(self, size):
            return json.dumps({"message_id": "provider-123"}).encode()

    class FakeConnection:
        def __init__(self, host, pinned_ip, *, timeout):
            observed["host"] = host
            observed["pinned_ip"] = pinned_ip
            observed["timeout"] = timeout
        def connect(self):
            observed["connected"] = True
        def request(self, method, path, *, body, headers):
            observed["method"] = method
            observed["path"] = path
            observed["headers"] = headers
            observed["body"] = json.loads(body)
        def getresponse(self):
            return Response()
        def close(self):
            observed["closed"] = True

    monkeypatch.setattr(providers, "_PinnedHTTPSConnection", FakeConnection)
    result = send_sms("+989121234567", "notification text", idempotency_key="delivery-123")

    assert result == "provider-123"
    assert observed["host"] == "sms.example.test"
    assert observed["pinned_ip"] == "8.8.8.8"
    assert observed["method"] == "POST"
    assert observed["path"] == "/v1/send"
    # http.client synthesizes the Host header from the connection's original hostname.
    assert "Host" not in observed["headers"]
    assert observed["headers"]["Authorization"] == "Bearer provider-token"
    assert observed["headers"]["Idempotency-Key"] == "delivery-123"
    assert observed["body"] == {"to": "+989121234567", "text": "notification text"}
    assert observed["closed"] is True


def test_send_sms_does_not_follow_provider_redirect(monkeypatch):
    import notification_service.providers as providers
    from notification_service.providers import DeliveryError, send_sms

    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_URL", "https://sms.example.test/send")
    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_TOKEN", "provider-token")
    monkeypatch.setenv("NOTIFICATION_SMS_WEBHOOK_ALLOWED_HOSTS", "sms.example.test")
    monkeypatch.setattr(providers, "_validated_sms_webhook_url", lambda url: url)
    monkeypatch.setattr(providers, "_resolve_public_sms_ip", lambda host: "8.8.8.8")

    class RedirectResponse:
        status = 307
        def read(self, size):
            return b""
    class FakeConnection:
        def __init__(self, *args, **kwargs):
            pass
        def connect(self):
            pass
        def request(self, *args, **kwargs):
            pass
        def getresponse(self):
            return RedirectResponse()
        def close(self):
            pass

    monkeypatch.setattr(providers, "_PinnedHTTPSConnection", FakeConnection)
    with pytest.raises(DeliveryError, match="redirect_blocked"):
        send_sms("+989121234567", "test", idempotency_key="delivery-123")
