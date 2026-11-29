"""Behavioural regression tests for notification delivery (not source-string checks)."""
from uuid import uuid4

import pytest

import notification_service.service as svc
from notification_service.providers import DeliveryError

SECRET = "x" * 40


class FakeResult:
    def __init__(self, row=None):
        self._row = row

    def fetchone(self):
        return self._row


class FakeConn:
    """Records statements; the first SELECT returns the leased delivery row."""

    def __init__(self, channel):
        self.statements = []
        self.row = {
            "id": uuid4(), "notification_id": uuid4(), "channel": channel,
            "attempts": 0, "max_attempts": 5, "lock_token": "tok",
            "user_id": uuid4(), "template_key": "welcome", "payload": {"name": "Ali"},
        }

    def execute(self, sql, params=()):
        self.statements.append((sql, params))
        return FakeResult(self.row if sql.lstrip().upper().startswith("SELECT") else None)

    @property
    def final_update(self):
        return self.statements[-1]


def _job(conn):
    return {"id": conn.row["id"], "lock_token": conn.row["lock_token"]}


@pytest.fixture
def providers(monkeypatch):
    calls = {"sms": 0, "email": 0}
    monkeypatch.setenv("NOTIFICATION_DESTINATION_HMAC_SECRET", SECRET)
    monkeypatch.setattr(svc, "verified_contact", lambda _uid: {
        "email": "a@example.com", "email_verified": True,
        "phone_e164": "+989120000000", "phone_verified": True,
    })

    def send_sms(_dest, _body):
        calls["sms"] += 1
        return "sms-1"

    def send_email(_dest, _title, _body, _html=None):
        calls["email"] += 1
        return None

    monkeypatch.setattr(svc, "send_sms", send_sms)
    monkeypatch.setattr(svc, "send_email", send_email)
    return calls


@pytest.mark.parametrize("channel,counter", [("sms", "sms"), ("email", "email")])
def test_delivery_is_sent_exactly_once_with_hmac_fingerprint(providers, channel, counter):
    conn = FakeConn(channel)
    svc.deliver_one(conn, _job(conn))
    assert providers[counter] == 1
    sql, params = conn.final_update
    assert "status='sent'" in sql
    fingerprint = params[0]
    assert isinstance(fingerprint, str) and len(fingerprint) == 64
    assert fingerprint == svc._destination_hash(
        "+989120000000" if channel == "sms" else "a@example.com")


@pytest.mark.parametrize("channel", ["sms", "email"])
def test_nothing_is_sent_when_fingerprint_key_is_missing(providers, monkeypatch, channel):
    monkeypatch.delenv("NOTIFICATION_DESTINATION_HMAC_SECRET")
    conn = FakeConn(channel)
    svc.deliver_one(conn, _job(conn))
    assert providers == {"sms": 0, "email": 0}  # never message a user we cannot record
    sql, params = conn.final_update
    assert params[0] == "dead"  # non-retryable configuration error
    assert "destination_hash_key_unavailable" in params


def _raises(exc):
    def _provider(*_args, **_kwargs):
        raise exc
    return _provider


def _status_params(conn):
    sql, params = conn.final_update
    return sql, params


def test_retryable_provider_error_is_requeued_with_backoff(providers, monkeypatch):
    monkeypatch.setattr(svc, "send_sms", _raises(DeliveryError("sms_provider_unreachable")))
    conn = FakeConn("sms")
    svc.deliver_one(conn, _job(conn))
    _, params = _status_params(conn)
    status, attempts, delay, code = params[:4]
    assert (status, attempts, code) == ("retry", 1, "sms_provider_unreachable")
    assert 30 <= delay <= 3600


def test_non_retryable_provider_error_goes_dead_immediately(providers, monkeypatch):
    monkeypatch.setattr(svc, "send_email", _raises(DeliveryError("email_recipient_rejected", False)))
    conn = FakeConn("email")
    svc.deliver_one(conn, _job(conn))
    status, attempts, _delay, code = _status_params(conn)[1][:4]
    assert (status, attempts, code) == ("dead", 1, "email_recipient_rejected")


def test_retryable_error_on_last_attempt_goes_dead(providers, monkeypatch):
    monkeypatch.setattr(svc, "send_sms", _raises(DeliveryError("sms_provider_unreachable")))
    conn = FakeConn("sms")
    conn.row["attempts"] = conn.row["max_attempts"] - 1
    svc.deliver_one(conn, _job(conn))
    assert _status_params(conn)[1][0] == "dead"


def test_unexpected_provider_exception_is_masked_and_requeued(providers, monkeypatch):
    def boom(*_):
        raise RuntimeError("secret provider detail must not be stored")

    monkeypatch.setattr(svc, "send_sms", boom)
    conn = FakeConn("sms")
    svc.deliver_one(conn, _job(conn))
    sql, params = _status_params(conn)
    assert params[0] == "retry" and "provider_internal_error" in sql
    assert "secret provider detail" not in repr(params)


def test_unverified_phone_is_never_messaged(providers, monkeypatch):
    monkeypatch.setattr(svc, "verified_contact", lambda _uid: {"phone_e164": "+989120000000", "phone_verified": False})
    conn = FakeConn("sms")
    svc.deliver_one(conn, _job(conn))
    assert providers["sms"] == 0
    status, _attempts, _delay, code = _status_params(conn)[1][:4]
    assert (status, code) == ("dead", "verified_phone_unavailable")
