import json
import socket
from urllib.parse import parse_qs

import pytest

from saas_core.notifications import (
    KavenegarSmsSender,
    SmsDeliveryError,
    format_otp_message,
)


class FakeResponse:
    status = 200

    def __init__(self, payload):
        self._payload = payload

    def read(self, _limit):
        return json.dumps(self._payload).encode("utf-8")


def _accepted_payload(message_id="123456789"):
    return {
        "return": {"status": 200, "message": "OK"},
        "entries": [{"messageid": message_id, "status": 1, "statustext": "queued"}],
    }


def _sender():
    return KavenegarSmsSender(api_key="a" * 32, sender="10004346")


def test_otp_sms_message_contains_only_the_code_and_expiry_notice():
    message = format_otp_message("123456", "login")
    assert "123456" in message
    assert "۵ دقیقه" in message
    assert "+989" not in message


@pytest.mark.parametrize("otp,purpose", [
    ("12345", "login"),
    ("1234567", "login"),
    ("12A456", "login"),
    ("123456", "withdrawal"),
])
def test_otp_sms_message_rejects_invalid_payload(otp, purpose):
    with pytest.raises(ValueError):
        format_otp_message(otp, purpose)


def test_kavenegar_sender_posts_stable_localid_and_encoded_payload(monkeypatch):
    captured = {"requests": []}
    monkeypatch.setattr(
        "saas_core.notifications._resolve_public_kavenegar_ip",
        lambda: "8.8.8.8",
    )

    class FakeConnection:
        def __init__(self, host, pinned_ip, timeout):
            captured["host"] = host
            captured["pinned_ip"] = pinned_ip
        def connect(self):
            captured["connected"] = True
        def request(self, method, path, *, body, headers):
            captured["requests"].append({
                "method": method, "path": path,
                "form": parse_qs(body.decode("utf-8")),
                "headers": headers,
            })
        def getresponse(self):
            return FakeResponse(_accepted_payload())
        def close(self):
            captured["closed"] = True

    monkeypatch.setattr(
        "saas_core.notifications._PinnedKavenegarHTTPSConnection",
        FakeConnection,
    )
    sender = _sender()
    message = format_otp_message("654321", "login")
    assert sender.send("+989000000001", message, local_id=1000000000000000001) == "123456789"
    assert sender.send("+989000000001", message, local_id=1000000000000000001) == "123456789"

    assert captured["host"] == "api.kavenegar.com"
    assert captured["pinned_ip"] == "8.8.8.8"
    assert len(captured["requests"]) == 2
    first, second = captured["requests"]
    assert first["method"] == "POST"
    assert first["path"].startswith("/v1/" + "a" * 32 + "/sms/send.json")
    assert first["form"]["receptor"] == ["09000000001"]
    assert first["form"]["sender"] == ["10004346"]
    assert first["form"]["localid"] == ["1000000000000000001"]
    assert "654321" in first["form"]["message"][0]
    assert first["form"] == second["form"]
    assert captured["closed"] is True


def test_kavenegar_dns_rebinding_answers_are_rejected_before_connect(monkeypatch):
    calls = {"count": 0}
    def fake_getaddrinfo(host, port, *, type):
        calls["count"] += 1
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port)),
        ]

    class MustNotConnect:
        def __init__(self, *_args, **_kwargs):
            raise AssertionError("non-public DNS answer must be rejected before connect")

    monkeypatch.setattr("saas_core.notifications.socket.getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(
        "saas_core.notifications._PinnedKavenegarHTTPSConnection",
        MustNotConnect,
    )
    with pytest.raises(SmsDeliveryError, match="dns_non_public"):
        _sender().send("+989000000001", "message", local_id=123)
    assert calls["count"] == 1


def test_kavenegar_socket_connect_pins_ip_but_tls_uses_original_hostname(monkeypatch):
    import saas_core.notifications as notifications
    observed = {}

    class FakeSocket:
        def close(self):
            observed["closed"] = True

    class FakeTLSContext:
        check_hostname = True
        verify_mode = notifications.ssl.CERT_REQUIRED
        def wrap_socket(self, raw, *, server_hostname):
            observed["raw"] = raw
            observed["server_hostname"] = server_hostname
            observed["hostname_validation"] = (
                self.check_hostname and self.verify_mode == notifications.ssl.CERT_REQUIRED
            )
            return raw

    def fake_create_connection(address, timeout, source_address):
        observed["address"] = address
        return FakeSocket()

    monkeypatch.setattr(notifications.ssl, "create_default_context", lambda: FakeTLSContext())
    monkeypatch.setattr(notifications.socket, "create_connection", fake_create_connection)
    connection = notifications._PinnedKavenegarHTTPSConnection(
        "api.kavenegar.com", "8.8.8.8", 5
    )
    connection.connect()
    assert observed["address"] == ("8.8.8.8", 443)
    assert observed["server_hostname"] == "api.kavenegar.com"
    assert observed["hostname_validation"] is True
    assert connection.sock is observed["raw"]
    connection.close()
    assert observed["closed"] is True


def test_kavenegar_redirect_is_rejected_and_never_followed(monkeypatch):
    monkeypatch.setattr(
        "saas_core.notifications._resolve_public_kavenegar_ip",
        lambda: "8.8.8.8",
    )
    calls = {"request": 0}

    class RedirectResponse:
        status = 307
        def read(self, _limit):
            return b""
    class FakeConnection:
        def __init__(self, *_args, **_kwargs):
            pass
        def connect(self):
            pass
        def request(self, *_args, **_kwargs):
            calls["request"] += 1
        def getresponse(self):
            return RedirectResponse()
        def close(self):
            pass

    monkeypatch.setattr(
        "saas_core.notifications._PinnedKavenegarHTTPSConnection",
        FakeConnection,
    )
    with pytest.raises(SmsDeliveryError, match="redirect_blocked"):
        _sender().send("+989000000001", "message", local_id=123)
    assert calls["request"] == 1


def test_kavenegar_ambiguous_post_result_is_retryable_with_same_localid(monkeypatch):
    monkeypatch.setattr(
        "saas_core.notifications._resolve_public_kavenegar_ip",
        lambda: "8.8.8.8",
    )

    class LostResponseConnection:
        def __init__(self, *_args, **_kwargs):
            pass
        def connect(self):
            pass
        def request(self, method, path, *, body, headers):
            form = parse_qs(body.decode("utf-8"))
            assert form["localid"] == ["777000111222333"]
            raise OSError("connection dropped after request write")
        def getresponse(self):
            raise AssertionError("response is unavailable")
        def close(self):
            pass

    monkeypatch.setattr(
        "saas_core.notifications._PinnedKavenegarHTTPSConnection",
        LostResponseConnection,
    )
    with pytest.raises(SmsDeliveryError) as caught:
        _sender().send("+989000000001", "message", local_id=777000111222333)
    assert caught.value.outcome_unknown is True
    assert caught.value.retryable is True


def test_kavenegar_provider_rejection_does_not_leak_response_or_api_key(monkeypatch):
    monkeypatch.setattr(
        "saas_core.notifications._resolve_public_kavenegar_ip",
        lambda: "8.8.8.8",
    )

    class RejectingConnection:
        def __init__(self, *_args, **_kwargs):
            pass
        def connect(self):
            pass
        def request(self, *_args, **_kwargs):
            pass
        def getresponse(self):
            return FakeResponse({
                "return": {"status": 401, "message": "private provider details"}
            })
        def close(self):
            pass

    monkeypatch.setattr(
        "saas_core.notifications._PinnedKavenegarHTTPSConnection",
        RejectingConnection,
    )
    secret = "b" * 32
    sender = KavenegarSmsSender(api_key=secret, sender="10004346")
    with pytest.raises(SmsDeliveryError) as caught:
        sender.send("+989000000001", "message", local_id=123)
    assert secret not in str(caught.value)
    assert "private provider details" not in str(caught.value)


def test_kavenegar_status_by_localid_supports_operator_reconciliation(monkeypatch):
    observed = {}
    monkeypatch.setattr(
        "saas_core.notifications._resolve_public_kavenegar_ip",
        lambda: "8.8.8.8",
    )

    class StatusConnection:
        def __init__(self, *_args, **_kwargs):
            pass
        def connect(self):
            pass
        def request(self, method, path, *, body, headers):
            observed["method"] = method
            observed["path"] = path
        def getresponse(self):
            return FakeResponse({
                "return": {"status": 200, "message": "OK"},
                "entries": [{
                    "localid": "321",
                    "messageid": 654,
                    "status": 10,
                    "statustext": "delivered",
                    "receptor": "09000000001",
                }],
            })
        def close(self):
            pass

    monkeypatch.setattr(
        "saas_core.notifications._PinnedKavenegarHTTPSConnection",
        StatusConnection,
    )
    result = _sender().status_by_local_id(321)
    assert observed["method"] == "GET"
    assert observed["path"].endswith("/sms/statuslocalmessageid.json?localid=321")
    assert result == {
        "localid": "321",
        "messageid": "654",
        "status": 10,
        "statustext": "delivered",
    }


def test_kavenegar_requires_valid_api_key_sender_and_local_id():
    with pytest.raises(ValueError):
        KavenegarSmsSender(api_key="", sender="10004346")
    with pytest.raises(ValueError):
        KavenegarSmsSender(api_key="a" * 32, sender="")
    with pytest.raises(SmsDeliveryError, match="invalid_kavenegar_local_id"):
        _sender().send("+989000000001", "message", local_id=0)
    with pytest.raises(SmsDeliveryError, match="invalid_kavenegar_local_id"):
        _sender().send("+989000000001", "message", local_id=True)


def test_saas_and_identity_outbox_migrations_add_localid_and_uncertain_state():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    saas = (root / "saas_core/schema/016_sms_outbox_provider_idempotency.sql").read_text()
    identity = (
        root / "identity_service/schema/003_sms_outbox_provider_idempotency.sql"
    ).read_text()
    for sql in (saas, identity):
        assert "kavenegar_local_id BIGINT" in sql
        assert "'uncertain'" in sql
        assert "lock_token UUID" in sql
        assert "notification_outbox_audit" in sql
        assert "sms.delivery.explicit_replay" in sql


def test_production_kavenegar_worker_uses_one_delivery_per_lease():
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    source = (root / "saas_core/notifications.py").read_text(encoding="utf-8")
    worker = source.split("def run_sms_worker()", 1)[1]
    assert "batch_size=1" in worker
