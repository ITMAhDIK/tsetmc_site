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

def test_notification_schema_has_independent_store_idempotency_and_queue():
 sql=(ROOT/"notification_service/schema/001_notification_core.sql").read_text()
 assert "CREATE TABLE IF NOT EXISTS notifications" in sql
 assert "CREATE TABLE IF NOT EXISTS notification_deliveries" in sql
 assert "CREATE TABLE IF NOT EXISTS notification_idempotency" in sql
 assert "FOR UPDATE" not in sql
 assert "REFERENCES users" not in sql
 assert "FOR UPDATE" not in sql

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

def test_delivery_provider_requires_https_for_sms_and_starttls_for_email():
 source=(ROOT/"notification_service/providers.py").read_text()
 assert "_validated_sms_webhook_url(url)" in source
 assert "Idempotency-Key" in source
 assert "NoRedirect" in source
 assert "smtp.starttls()" in source
 assert "Authorization" in source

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
