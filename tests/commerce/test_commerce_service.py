from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.rows import dict_row

import commerce_service.identity as identity

DSN = os.getenv("COMMERCE_TEST_DATABASE_URL", "").strip()
EXPECTED = os.getenv("COMMERCE_TEST_DATABASE_NAME", "").strip()
pytestmark = pytest.mark.skipif(
    not DSN or not EXPECTED,
    reason="requires a disposable Commerce PostgreSQL database",
)
USER_ID = uuid4()
USER_TOKEN = "opaque-commerce-test-session"


@pytest.fixture(scope="module", autouse=True)
def verify_commerce_database():
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        name = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if name != EXPECTED:
            pytest.fail("Commerce tests refuse an unexpected or non-disposable database")
        missing = conn.execute(
            """SELECT count(*) AS n FROM unnest(%s::text[]) t(name)
               WHERE to_regclass('public.'||t.name) IS NULL""",
            (["users", "plans", "payment_orders", "payment_attempts", "payment_refunds",
              "gateway_events", "subscriptions", "wallet_ledger_entries",
              "withdrawal_requests", "referrals", "wallet_order_payments",
              "payment_reconciliation_notes", "commerce_admin_audit_logs"],),
        ).fetchone()["n"]
        if missing:
            pytest.fail("Commerce migrations are incomplete")


@pytest.fixture()
def db(verify_commerce_database):
    with psycopg.connect(DSN, row_factory=dict_row) as conn:
        conn.execute(
            """TRUNCATE TABLE users CASCADE"""
        )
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
        conn.rollback()


@pytest.fixture()
def client(monkeypatch):
    from commerce_service.api import app
    from commerce_service.db import get_conn

    principal = {
        "user": {
            "id": str(USER_ID),
            "status": "active",
            "phone_e164": "+989121234567",
            "phone_verified_at": datetime.now(timezone.utc).isoformat(),
        },
        "roles": ["user"],
        "permissions": [],
        "mfa_enabled": False,
    }
    monkeypatch.setattr(identity, "_request_identity", lambda token: principal)
    monkeypatch.setenv("COMMERCE_SERVICE_TOKEN", "commerce-test-service-token-" + "c" * 32)

    def override():
        with psycopg.connect(DSN, row_factory=dict_row) as conn:
            yield conn

    app.dependency_overrides[get_conn] = override
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_conn, None)


def auth_headers():
    return {"Authorization": f"Bearer {USER_TOKEN}"}


def test_health_and_plan_catalog(client):
    assert client.get("/health").json() == {"status": "ok", "service": "commerce"}
    response = client.get("/plans")
    assert response.status_code == 200
    prices = {plan["code"]: plan["price_toman"] for plan in response.json()["plans"]}
    assert prices == {"premium_monthly": 899000, "premium_quarterly": 2499000}


def test_order_uses_server_plan_price_and_is_idempotent(client, db):
    payload = {"plan_code": "premium_monthly", "amount_toman": 1}
    headers = {**auth_headers(), "Idempotency-Key": "commerce-order-key-001"}
    first = client.post("/payments/orders", headers=headers, json=payload)
    assert first.status_code == 201, first.text
    order = first.json()["order"]
    assert order["amount_toman"] == 899000
    assert order["status"] == "created"
    repeated = client.post("/payments/orders", headers=headers, json={"plan_code": "premium_monthly"})
    assert repeated.status_code == 201
    assert repeated.json()["order"]["id"] == order["id"]
    conflict = client.post("/payments/orders", headers=headers, json={"plan_code": "premium_quarterly"})
    assert conflict.status_code == 409


def test_purchase_requires_identity_verified_phone(client, monkeypatch):
    unverified = {
        "user": {"id": str(USER_ID), "status": "active",
                 "phone_e164": "+989121234567", "phone_verified_at": None},
        "roles": ["user"], "permissions": [],
    }
    monkeypatch.setattr(identity, "_request_identity", lambda token: unverified)
    response = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "commerce-unverified-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert response.status_code == 403


def test_identity_outage_fails_closed(client, monkeypatch):
    def unavailable(_token):
        raise identity.IdentityUnavailable("offline")
    monkeypatch.setattr(identity, "_request_identity", unavailable)
    response = client.get("/wallet", headers=auth_headers())
    assert response.status_code == 503


def test_cookie_write_requires_same_origin_csrf_proof(client):
    client.cookies.set("tloomberg_session", USER_TOKEN)
    response = client.post(
        "/payments/orders",
        headers={"Idempotency-Key": "commerce-csrf-test-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert response.status_code == 403


def test_wallet_balances_and_ledger_are_user_scoped(client, db):
    created = client.get("/wallet", headers=auth_headers())
    assert created.status_code == 200
    from commerce_service.wallet.wallet_repository import post_ledger_entry
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=500000, idempotency_key="commerce-ledger-cash-001",
    )
    post_ledger_entry(
        db, user_id=USER_ID, bucket="gift", entry_type="referral_reward",
        amount_toman=100000, idempotency_key="commerce-ledger-gift-001",
    )
    db.commit()
    response = client.get("/wallet", headers=auth_headers())
    assert response.status_code == 200
    assert response.json()["cash_toman"] == 500000
    assert response.json()["gift_toman"] == 100000
    assert response.json()["withdrawable_toman"] == 500000
    assert len(client.get("/wallet/ledger", headers=auth_headers()).json()["entries"]) == 2


def test_withdrawal_is_fail_closed_without_verified_bank_account(client, db):
    client.get("/wallet", headers=auth_headers())
    from commerce_service.wallet.wallet_repository import post_ledger_entry
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=5000, idempotency_key="commerce-withdrawal-test-cash-001",
    )
    db.commit()
    response = client.post(
        "/wallet/withdrawals",
        headers={**auth_headers(), "Idempotency-Key": "commerce-withdrawal-001"},
        json={"amount_toman": 1000, "bank_account_id": str(uuid4())},
    )
    assert response.status_code == 403


def test_internal_entitlements_require_service_token_and_return_active_plan(client, db):
    client.get("/wallet", headers=auth_headers())
    now = datetime.now(timezone.utc)
    plan_id = db.execute("SELECT id FROM plans WHERE code='premium_monthly'").fetchone()["id"]
    db.execute(
        """INSERT INTO subscriptions(user_id,plan_id,status,starts_at,ends_at)
           VALUES (%s,%s,'active',%s,%s)""",
        (USER_ID, plan_id, now - timedelta(days=1), now + timedelta(days=29)),
    )
    db.commit()
    path = f"/internal/users/{USER_ID}/entitlements"
    denied = client.get(path)
    assert denied.status_code == 401
    allowed = client.get(
        path,
        headers={"X-Commerce-Service-Token": "commerce-test-service-token-" + "c" * 32},
    )
    assert allowed.status_code == 200
    assert all(allowed.json()["entitlements"].values())


def test_subscription_history_is_read_from_commerce(client, db):
    client.get("/wallet", headers=auth_headers())
    response = client.get("/subscriptions", headers=auth_headers())
    assert response.status_code == 200
    assert response.json()["subscriptions"] == []


def test_wallet_ledger_is_database_enforced_append_only(client, db):
    client.get("/wallet", headers=auth_headers())
    from commerce_service.wallet.wallet_repository import post_ledger_entry
    row = post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=5000, idempotency_key="commerce-immutable-ledger-001",
    )
    db.commit()
    with pytest.raises(psycopg.errors.RaiseException):
        db.execute("UPDATE wallet_ledger_entries SET amount_toman=7000 WHERE id=%s", (row["id"],))



def test_wallet_pays_subscription_gift_first_and_is_idempotent(client, db):
    client.get("/wallet", headers=auth_headers())
    from commerce_service.wallet.wallet_repository import post_ledger_entry
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=850000, idempotency_key="wallet-pay-seed-cash-001",
    )
    post_ledger_entry(
        db, user_id=USER_ID, bucket="gift", entry_type="referral_reward",
        amount_toman=100000, idempotency_key="wallet-pay-seed-gift-001",
    )
    db.commit()

    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "wallet-pay-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["order"]["id"]
    # Catalogue edits after order creation must not mutate the purchased term.
    db.execute("UPDATE plans SET duration_days=120 WHERE code='premium_monthly'")
    db.commit()

    headers = {**auth_headers(), "Idempotency-Key": "wallet-pay-once-001"}
    paid = client.post(f"/payments/orders/{order_id}/wallet-pay", headers=headers)
    assert paid.status_code == 200, paid.text
    payment = paid.json()["payment"]
    assert payment["status"] == "paid"
    assert payment["amount_toman"] == 899000
    assert payment["gift_debit_toman"] == 100000
    assert payment["cash_debit_toman"] == 799000
    assert payment["already_processed"] is False

    replay = client.post(f"/payments/orders/{order_id}/wallet-pay", headers=headers)
    assert replay.status_code == 200
    assert replay.json()["payment"]["already_processed"] is True
    changed_key = client.post(
        f"/payments/orders/{order_id}/wallet-pay",
        headers={**auth_headers(), "Idempotency-Key": "wallet-pay-second-key"},
    )
    assert changed_key.status_code == 409

    wallet = client.get("/wallet", headers=auth_headers()).json()
    assert wallet["gift_toman"] == 0
    assert wallet["cash_toman"] == 51000
    subscription = db.execute(
        "SELECT status FROM subscriptions WHERE payment_order_id=%s", (order_id,)
    ).fetchone()
    assert subscription["status"] == "active"
    duration_days = db.execute(
        """SELECT EXTRACT(EPOCH FROM (ends_at-starts_at))/86400 AS days
           FROM subscriptions WHERE payment_order_id=%s""", (order_id,)
    ).fetchone()["days"]
    assert duration_days == 30
    with pytest.raises(psycopg.errors.RaiseException):
        db.execute(
            "UPDATE wallet_order_payments SET amount_toman=1 WHERE order_id=%s",
            (order_id,),
        )


def test_wallet_payment_cannot_spend_cash_reserved_for_withdrawal(client, db):
    client.get("/wallet", headers=auth_headers())
    from commerce_service.wallet.wallet_repository import post_ledger_entry
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=899000, idempotency_key="wallet-reserve-seed-cash-001",
    )
    db.execute(
        """INSERT INTO withdrawal_requests
           (user_id,amount_toman,status,bank_account_token,idempotency_key)
           VALUES (%s,200000,'requested','vault-reference:test','wallet-reserve-001')""",
        (USER_ID,),
    )
    db.commit()
    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "wallet-reserve-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    order_id = created.json()["order"]["id"]
    response = client.post(
        f"/payments/orders/{order_id}/wallet-pay",
        headers={**auth_headers(), "Idempotency-Key": "wallet-reserve-pay-001"},
    )
    assert response.status_code == 409
    assert client.get("/wallet", headers=auth_headers()).json()["cash_toman"] == 899000
    assert db.execute(
        "SELECT status FROM payment_orders WHERE id=%s", (order_id,)
    ).fetchone()["status"] == "created"


def test_wallet_payment_rejects_order_with_inflight_gateway_attempt(client, db):
    client.get("/wallet", headers=auth_headers())
    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "wallet-race-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    order_id = created.json()["order"]["id"]
    from commerce_service.payments.repository import create_payment_attempt, mark_attempt_failed
    attempt = create_payment_attempt(db, order_id=UUID(order_id), provider="snappay")
    mark_attempt_failed(
        db, attempt_id=attempt["id"], failure_code="TimeoutError",
        failure_message="provider outcome is unknown",
    )
    db.commit()
    response = client.post(
        f"/payments/orders/{order_id}/wallet-pay",
        headers={**auth_headers(), "Idempotency-Key": "wallet-race-pay-001"},
    )
    assert response.status_code == 409


def test_gateway_checkout_settlement_and_exact_callback_replay_are_idempotent(
    client, db, monkeypatch,
):
    from commerce_service.payments import api as payment_api
    from commerce_service.payments.domain import PaymentStart, VerifiedPayment

    class FakeGateway:
        configured = True

        def __init__(self):
            self.request = None

        def initiate(self, request):
            self.request = request
            return PaymentStart(
                provider_order_id="fake-provider-order-001",
                redirect_url="https://checkout.example.test/session/001",
                request_ref="fake-request-001",
            )

        def verify(self, *, provider_order_id, callback_data):
            import hashlib
            import hmac
            import json
            from commerce_service.payments.domain import PaymentRejected

            signature = callback_data.get("signature", "")
            unsigned = {key: value for key, value in callback_data.items() if key != "signature"}
            canonical = json.dumps(
                unsigned, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
            expected = hmac.new(b"commerce-test-provider-secret", canonical, hashlib.sha256).hexdigest()
            if not isinstance(signature, str) or not hmac.compare_digest(signature, expected):
                raise PaymentRejected("invalid provider callback signature")
            return VerifiedPayment(
                provider_event_id=callback_data["event_id"],
                provider_order_id=provider_order_id,
                amount_toman=callback_data["amount_toman"],
                success=True,
                reference="fake-provider-reference",
            )

    gateway = FakeGateway()
    monkeypatch.setattr(payment_api, "get_gateway", lambda _provider: gateway)
    monkeypatch.setenv(
        "COMMERCE_PAYMENT_CALLBACK_URL",
        "https://saas.example.test/api/v1/payments/providers/snappay/return",
    )

    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "commerce-gateway-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["order"]["id"]

    checkout = client.post(
        f"/payments/orders/{order_id}/checkout",
        headers=auth_headers(),
        json={"provider": "snappay"},
    )
    assert checkout.status_code == 200, checkout.text
    assert checkout.json()["checkout_url"] == "https://checkout.example.test/session/001"
    assert gateway.request is not None
    assert gateway.request.amount_toman == 899000

    import hashlib
    import hmac
    import json
    from commerce_service.payments.domain import PaymentRejected

    unsigned_payload = {
        "provider_order_id": "fake-provider-order-001",
        "event_id": "fake-provider-event-001",
        "amount_toman": 899000,
    }
    # An attacker can guess the public order reference and amount, but cannot
    # manufacture the provider-authenticated callback.
    forged = client.post(
        "/payments/providers/snappay/return", json=unsigned_payload,
    )
    assert forged.status_code == 400
    assert db.execute(
        "SELECT status FROM payment_orders WHERE id=%s", (order_id,)
    ).fetchone()["status"] == "pending"
    assert db.execute(
        "SELECT count(*) AS n FROM subscriptions WHERE payment_order_id=%s",
        (order_id,),
    ).fetchone()["n"] == 0

    signature = hmac.new(
        b"commerce-test-provider-secret",
        json.dumps(unsigned_payload, sort_keys=True, separators=(",", ":")).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    payload = {**unsigned_payload, "signature": signature}
    callback = client.post("/payments/providers/snappay/return", json=payload)
    assert callback.status_code == 200, callback.text
    assert callback.json()["received"] is True
    assert callback.json()["already_processed"] is False

    order = db.execute(
        "SELECT status FROM payment_orders WHERE id=%s", (order_id,)
    ).fetchone()
    attempt = db.execute(
        "SELECT status FROM payment_attempts WHERE order_id=%s", (order_id,)
    ).fetchone()
    subscription_count = db.execute(
        "SELECT count(*) AS n FROM subscriptions WHERE payment_order_id=%s",
        (order_id,),
    ).fetchone()["n"]
    assert order["status"] == "paid"
    assert attempt["status"] == "verified"
    assert subscription_count == 1

    replay = client.post("/payments/providers/snappay/return", json=payload)
    assert replay.status_code == 200, replay.text
    assert replay.json()["already_processed"] is True
    assert db.execute(
        "SELECT count(*) AS n FROM subscriptions WHERE payment_order_id=%s",
        (order_id,),
    ).fetchone()["n"] == 1

    tampered_replay = {**payload, "extra": "changed after settlement"}
    rejected = client.post(
        "/payments/providers/snappay/return", json=tampered_replay
    )
    assert rejected.status_code == 400
    assert db.execute(
        "SELECT count(*) AS n FROM subscriptions WHERE payment_order_id=%s",
        (order_id,),
    ).fetchone()["n"] == 1


def test_wallet_fallback_is_allowed_after_adapter_is_known_unconfigured(
    client, db, monkeypatch,
):
    from commerce_service.wallet.wallet_repository import post_ledger_entry

    monkeypatch.setenv(
        "COMMERCE_PAYMENT_CALLBACK_URL",
        "https://saas.example.test/api/v1/payments/providers/snappay/return",
    )
    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "commerce-unconfigured-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["order"]["id"]

    checkout = client.post(
        f"/payments/orders/{order_id}/checkout",
        headers=auth_headers(),
        json={"provider": "snappay"},
    )
    assert checkout.status_code == 503
    # The adapter declares itself unconfigured, so checkout must stop before
    # creating a DB attempt: there is no possible remote payment to reconcile.
    attempt = db.execute(
        "SELECT id FROM payment_attempts WHERE order_id=%s", (order_id,)
    ).fetchone()
    assert attempt is None

    post_ledger_entry(
        db, user_id=USER_ID, bucket="gift", entry_type="referral_reward",
        amount_toman=100000, idempotency_key="commerce-unconfigured-gift-001",
    )
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=799000, idempotency_key="commerce-unconfigured-cash-001",
    )
    db.commit()

    wallet_payment = client.post(
        f"/payments/orders/{order_id}/wallet-pay",
        headers={**auth_headers(), "Idempotency-Key": "commerce-unconfigured-wallet-001"},
    )
    assert wallet_payment.status_code == 200, wallet_payment.text
    assert wallet_payment.json()["payment"]["status"] == "paid"
    assert wallet_payment.json()["payment"]["gift_debit_toman"] == 100000
    assert wallet_payment.json()["payment"]["cash_debit_toman"] == 799000


def test_checkout_unknown_provider_outcome_is_persisted_and_blocks_wallet_fallback(
    client, db, monkeypatch,
):
    from commerce_service.payments import api as payment_api
    from commerce_service.wallet.wallet_repository import post_ledger_entry

    class TimeoutGateway:
        configured = True

        def __init__(self):
            self.idempotency_keys = []

        def initiate(self, request):
            # Model a timeout after the provider may have accepted the request.
            self.idempotency_keys.append(request.idempotency_key)
            raise TimeoutError("provider response was lost")

        def verify(self, *, provider_order_id, callback_data):
            raise AssertionError("verification is not part of this timeout test")

    gateway = TimeoutGateway()
    monkeypatch.setattr(payment_api, "get_gateway", lambda _provider: gateway)
    monkeypatch.setenv(
        "COMMERCE_PAYMENT_CALLBACK_URL",
        "https://saas.example.test/api/v1/payments/providers/snappay/return",
    )
    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "commerce-timeout-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["order"]["id"]

    checkout = client.post(
        f"/payments/orders/{order_id}/checkout",
        headers=auth_headers(),
        json={"provider": "snappay"},
    )
    assert checkout.status_code == 502

    attempt = db.execute(
        """SELECT status,failure_code FROM payment_attempts
           WHERE order_id=%s""",
        (order_id,),
    ).fetchone()
    assert attempt == {"status": "failed", "failure_code": "TimeoutError"}

    # A retry cannot silently switch providers while the first provider's
    # outcome is unknown; it must reuse the same provider-scoped attempt key.
    switched_provider = client.post(
        f"/payments/orders/{order_id}/checkout",
        headers=auth_headers(),
        json={"provider": "digipay"},
    )
    assert switched_provider.status_code == 409
    assert len(gateway.idempotency_keys) == 1

    # Repeating the same provider retries the same attempt with the same key.
    retry_checkout = client.post(
        f"/payments/orders/{order_id}/checkout",
        headers=auth_headers(),
        json={"provider": "snappay"},
    )
    assert retry_checkout.status_code == 502
    assert len(gateway.idempotency_keys) == 2
    assert gateway.idempotency_keys[0] == gateway.idempotency_keys[1]
    assert db.execute(
        "SELECT count(*) AS n FROM payment_attempts WHERE order_id=%s",
        (order_id,),
    ).fetchone()["n"] == 1

    post_ledger_entry(
        db, user_id=USER_ID, bucket="gift", entry_type="referral_reward",
        amount_toman=899000, idempotency_key="commerce-timeout-wallet-gift-001",
    )
    db.commit()
    fallback = client.post(
        f"/payments/orders/{order_id}/wallet-pay",
        headers={**auth_headers(), "Idempotency-Key": "commerce-timeout-wallet-001"},
    )
    assert fallback.status_code == 409


def _make_superadmin(monkeypatch):
    from datetime import datetime, timezone
    principal = {
        "user": {
            "id": str(USER_ID),
            "status": "active",
            "phone_e164": "+989121234567",
            "phone_verified_at": datetime.now(timezone.utc).isoformat(),
        },
        "roles": ["superadmin"],
        "permissions": [
            "superadmin.console.access", "users.read", "subscriptions.manage",
            "payments.read", "wallet.read", "wallet.adjust", "withdrawals.review", "audit.read",
        ],
        "mfa_enabled": True,
        "mfa_verified_at": datetime.now(timezone.utc).isoformat(),
    }
    monkeypatch.setattr(identity, "_request_identity", lambda _token: principal)
    return principal


def test_commerce_owns_superadmin_financial_routes_and_requires_privileged_mfa(client, db, monkeypatch):
    _make_superadmin(monkeypatch)

    from commerce_service.api import app
    routes = set(app.openapi()["paths"])
    assert {
        "/admin/plans", "/admin/plans/{plan_id}",
        "/admin/subscriptions", "/admin/payments/orders",
        "/admin/users/{user_id}/wallet",
        "/admin/users/{user_id}/wallet/adjustments",
        "/admin/withdrawals", "/admin/withdrawals/{withdrawal_id}/review",
        "/admin/referrals", "/admin/commerce-audit-logs",
    } <= routes
    assert "/admin/dashboard" not in routes

    from commerce_service import identity as identity_module
    denied_principal = {
        "user": {"id": str(USER_ID), "status": "active",
                 "phone_e164": "+989121234567",
                 "phone_verified_at": datetime.now(timezone.utc).isoformat()},
        # Deliberately over-grant root permissions and a fresh MFA proof to an
        # ordinary admin. Commerce must still enforce the explicit role.
        "roles": ["admin"],
        "permissions": ["superadmin.console.access", "subscriptions.manage"],
        "mfa_enabled": True,
        "mfa_verified_at": datetime.now(timezone.utc).isoformat(),
    }
    monkeypatch.setattr(identity_module, "_request_identity", lambda _token: denied_principal)
    denied = client.get("/admin/plans", headers=auth_headers())
    assert denied.status_code == 403


def test_commerce_admin_wallet_adjustment_is_idempotent_audited_and_respects_reservations(
    client, db, monkeypatch,
):
    _make_superadmin(monkeypatch)
    target = uuid4()
    from commerce_service import identity as identity_module
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(
        identity_module,
        "get_identity_user_projection",
        lambda user_id: {
            "id": user_id, "status": "active", "phone_e164": "+989121234500",
            "phone_verified_at": now, "created_at": now, "updated_at": now,
        },
    )
    projected = client.get(f"/admin/users/{target}/wallet", headers=auth_headers())
    assert projected.status_code == 200, projected.text
    from commerce_service.wallet.wallet_repository import post_ledger_entry
    post_ledger_entry(
        db, user_id=target, bucket="cash", entry_type="topup",
        amount_toman=150000, idempotency_key="admin-wallet-seed-cash-001",
    )
    db.execute(
        """INSERT INTO withdrawal_requests(user_id,amount_toman,status,bank_account_token,idempotency_key)
           VALUES(%s,70000,'requested','vault-reference:test','admin-wallet-reserve-001')""",
        (target,),
    )
    db.commit()

    url = f"/admin/users/{target}/wallet/adjustments"
    headers = {**auth_headers(), "Idempotency-Key": "commerce-admin-wallet-adjust-001"}
    payload = {"bucket": "cash", "amount_toman": -40000, "reason": "approved cash correction"}
    first = client.post(url, headers=headers, json=payload)
    assert first.status_code == 201, first.text
    replay = client.post(url, headers=headers, json=payload)
    assert replay.status_code == 201, replay.text
    assert replay.json()["already_processed"] is True

    reserved_cash_debit = client.post(
        url,
        headers={**auth_headers(), "Idempotency-Key": "commerce-admin-wallet-adjust-002"},
        json={"bucket": "cash", "amount_toman": -50001, "reason": "cannot use reserved cash"},
    )
    assert reserved_cash_debit.status_code == 409

    summary = client.get(f"/admin/users/{target}/wallet", headers=auth_headers())
    assert summary.status_code == 200
    assert summary.json()["balances"]["cash_toman"] == 110000
    audit = db.execute(
        """SELECT action,target_id FROM commerce_admin_audit_logs
           WHERE actor_user_id=%s ORDER BY created_at DESC LIMIT 1""",
        (USER_ID,),
    ).fetchone()
    assert audit["action"] == "commerce.wallet.adjust"
    assert audit["target_id"] == str(target)


def test_commerce_admin_plan_and_withdrawal_workflows_write_only_commerce(client, db, monkeypatch):
    _make_superadmin(monkeypatch)
    plan = db.execute("SELECT id FROM plans WHERE code='premium_monthly'").fetchone()
    changed = client.patch(
        f"/admin/plans/{plan['id']}", headers=auth_headers(),
        json={"price_toman": 950000},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["plan"]["price_toman"] == 950000

    target = uuid4()
    db.execute("INSERT INTO users(id,status) VALUES(%s,'active')", (target,))
    db.execute("INSERT INTO wallet_accounts(user_id) VALUES(%s)", (target,))
    from commerce_service.wallet.wallet_repository import post_ledger_entry
    post_ledger_entry(
        db, user_id=target, bucket="cash", entry_type="topup",
        amount_toman=25000, idempotency_key="commerce-admin-review-seed-001",
    )
    withdrawal = db.execute(
        """INSERT INTO withdrawal_requests
           (user_id,amount_toman,status,bank_account_token,idempotency_key)
           VALUES(%s,25000,'requested','vault-reference:test','commerce-admin-review-001')
           RETURNING id""",
        (target,),
    ).fetchone()["id"]
    db.commit()
    reviewed = client.post(
        f"/admin/withdrawals/{withdrawal}/review",
        headers=auth_headers(),
        json={"decision": "approved", "note": "bank ownership review completed"},
    )
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["withdrawal"]["status"] == "approved"
    assert db.execute(
        "SELECT status FROM withdrawal_requests WHERE id=%s", (withdrawal,)
    ).fetchone()["status"] == "approved"


def test_internal_commerce_summary_requires_service_token_and_returns_financial_metrics(
    client, db,
):
    missing = client.get("/internal/admin/summary")
    assert missing.status_code == 401
    valid = client.get(
        "/internal/admin/summary",
        headers={"X-Commerce-Service-Token": "commerce-test-service-token-" + "c" * 32},
    )
    assert valid.status_code == 200, valid.text
    summary = valid.json()["summary"]
    assert {
        "active_subscriptions",
        "pending_payment_orders",
        "paid_orders_30d",
        "gross_paid_toman_30d",
        "pending_withdrawals",
        "pending_referrals",
    } <= set(summary)
    assert all(type(value) is int and value >= 0 for value in summary.values())


def test_commerce_audit_log_endpoint_returns_financial_audit_records(client, db, monkeypatch):
    _make_superadmin(monkeypatch)
    target = uuid4()
    now = datetime.now(timezone.utc)
    from commerce_service import identity as identity_module
    monkeypatch.setattr(
        identity_module, "get_identity_user_projection",
        lambda user_id: {
            "id": user_id, "status": "active", "phone_e164": None,
            "phone_verified_at": None, "created_at": now, "updated_at": now,
        },
    )
    response = client.post(
        f"/admin/users/{target}/wallet/adjustments",
        headers={**auth_headers(), "Idempotency-Key": "commerce-audit-wallet-change-01"},
        json={"bucket": "gift", "amount_toman": 5000, "reason": "approved gift correction"},
    )
    assert response.status_code == 201, response.text
    logs = client.get("/admin/commerce-audit-logs", headers=auth_headers())
    assert logs.status_code == 200, logs.text
    assert any(
        row["action"] == "commerce.wallet.adjust" and row["target_id"] == str(target)
        for row in logs.json()["logs"]
    )


def test_every_commerce_superadmin_route_denies_nonroot_and_unverified_sessions(client, monkeypatch):
    """Exercise Commerce-owned admin APIs directly, bypassing the SaaS BFF."""
    from commerce_service import identity as identity_module

    now = datetime.now(timezone.utc).isoformat()
    target = uuid4()
    plan = uuid4()
    subscription = uuid4()
    order = uuid4()
    withdrawal = uuid4()
    full_permissions = [
        "superadmin.console.access", "users.read", "subscriptions.manage",
        "payments.read", "wallet.read", "wallet.adjust", "withdrawals.review",
        "audit.read",
    ]
    requests = (
        ("GET", "/admin/plans", None, {}),
        ("PATCH", f"/admin/plans/{plan}", {"title": "Updated plan"}, {}),
        ("GET", "/admin/subscriptions", None, {}),
        ("POST", f"/admin/subscriptions/{subscription}/cancel",
         {"reason": "security matrix"}, {}),
        ("GET", "/admin/payments/orders", None, {}),
        ("POST", f"/admin/payments/orders/{order}/reconciliation-notes",
         {"note": "security matrix"}, {"Idempotency-Key": "admin-matrix-note-001"}),
        ("GET", f"/admin/payments/orders/{order}/reconciliation-notes", None, {}),
        ("GET", f"/admin/users/{target}/wallet", None, {}),
        ("POST", f"/admin/users/{target}/wallet/adjustments",
         {"bucket": "cash", "amount_toman": 1000, "reason": "security matrix"},
         {"Idempotency-Key": "admin-matrix-wallet-001"}),
        ("GET", "/admin/withdrawals", None, {}),
        ("POST", f"/admin/withdrawals/{withdrawal}/review",
         {"decision": "approved", "note": "security matrix"}, {}),
        ("GET", "/admin/referrals", None, {}),
        ("GET", "/admin/commerce-audit-logs", None, {}),
    )

    # Even the full permission set and a valid recent MFA timestamp cannot
    # substitute for the explicit Super Admin role.
    nonroot = {
        "user": {"id": str(USER_ID), "status": "active"},
        "roles": ["admin"],
        "permissions": full_permissions,
        "mfa_enabled": True,
        "mfa_verified_at": now,
    }
    monkeypatch.setattr(identity_module, "_request_identity", lambda _token: nonroot)
    for method, path, payload, extra_headers in requests:
        response = client.request(
            method, path, headers={**auth_headers(), **extra_headers}, json=payload,
        )
        assert response.status_code == 403, (method, path, response.text)

    # A true Super Admin must still complete MFA in the current session before
    # any direct Commerce admin endpoint can be used.
    unverified_root = {
        **nonroot,
        "roles": ["superadmin"],
        "mfa_enabled": False,
        "mfa_verified_at": None,
    }
    monkeypatch.setattr(identity_module, "_request_identity", lambda _token: unverified_root)
    for method, path, payload, extra_headers in requests:
        response = client.request(
            method, path, headers={**auth_headers(), **extra_headers}, json=payload,
        )
        assert response.status_code == 403, (method, path, response.text)


def test_database_wallet_guard_rejects_direct_sql_overdraft_and_reserved_cash_spend(client, db):
    """The database must reject overdrafts even when code bypasses repositories."""
    from commerce_service.wallet.wallet_repository import post_ledger_entry

    client.get("/wallet", headers=auth_headers())
    with pytest.raises(psycopg.errors.RaiseException, match="maintained only by ledger"):
        db.execute(
            "UPDATE wallet_accounts SET cash_balance_toman=999999 WHERE user_id=%s",
            (USER_ID,),
        )
    db.rollback()

    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=500000, idempotency_key="db-guard-seed-cash-001",
    )
    post_ledger_entry(
        db, user_id=USER_ID, bucket="gift", entry_type="referral_reward",
        amount_toman=100000, idempotency_key="db-guard-seed-gift-001",
    )
    db.execute(
        """INSERT INTO withdrawal_requests
           (user_id,amount_toman,status,bank_account_token,idempotency_key)
           VALUES (%s,200000,'requested','vault-reference:test','db-guard-reserve-001')""",
        (USER_ID,),
    )
    db.commit()

    with pytest.raises(psycopg.errors.RaiseException, match="reserved or unavailable"):
        db.execute(
            """INSERT INTO wallet_ledger_entries
               (user_id,bucket,entry_type,amount_toman,idempotency_key)
               VALUES (%s,'cash','admin_debit',-300001,'db-guard-cash-overdraft-001')""",
            (USER_ID,),
        )
    db.rollback()

    with pytest.raises(psycopg.errors.RaiseException, match="insufficient gift"):
        db.execute(
            """INSERT INTO wallet_ledger_entries
               (user_id,bucket,entry_type,amount_toman,idempotency_key)
               VALUES (%s,'gift','purchase_debit',-100001,'db-guard-gift-overdraft-001')""",
            (USER_ID,),
        )
    db.rollback()

    # Exactly the unreserved cash remains spendable; the reservation is intact.
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="admin_debit",
        amount_toman=-300000, idempotency_key="db-guard-cash-exactly-available-001",
    )
    db.commit()
    wallet = client.get("/wallet", headers=auth_headers()).json()
    assert wallet["cash_toman"] == 200000
    assert wallet["reserved_cash_toman"] == 200000
    assert wallet["withdrawable_toman"] == 0
    counters = db.execute(
        "SELECT cash_balance_toman,reserved_cash_toman FROM wallet_accounts WHERE user_id=%s",
        (USER_ID,),
    ).fetchone()
    assert counters == {"cash_balance_toman": 200000, "reserved_cash_toman": 200000}


def test_concurrent_wallet_payments_cannot_double_spend_one_balance(client, db):
    from concurrent.futures import ThreadPoolExecutor
    from commerce_service.payments.repository import pay_order_with_wallet
    from commerce_service.wallet.wallet_repository import post_ledger_entry

    client.get("/wallet", headers=auth_headers())
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=899000, idempotency_key="wallet-concurrency-seed-001",
    )
    db.commit()

    order_ids = []
    for key in ("wallet-concurrency-order-a", "wallet-concurrency-order-b"):
        created = client.post(
            "/payments/orders",
            headers={**auth_headers(), "Idempotency-Key": key},
            json={"plan_code": "premium_monthly"},
        )
        assert created.status_code == 201, created.text
        order_ids.append(UUID(created.json()["order"]["id"]))

    def pay(order_id, idem):
        try:
            with psycopg.connect(DSN, row_factory=dict_row) as connection:
                result = pay_order_with_wallet(
                    connection, order_id=order_id, user_id=USER_ID,
                    idempotency_key=idem,
                )
                return ("paid", result)
        except ValueError as exc:
            return ("rejected", str(exc))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda item: pay(*item),
            [
                (order_ids[0], "wallet-concurrency-pay-a"),
                (order_ids[1], "wallet-concurrency-pay-b"),
            ],
        ))

    assert sum(status == "paid" for status, _ in results) == 1, results
    assert sum(status == "rejected" for status, _ in results) == 1, results
    assert db.execute(
        "SELECT count(*) AS n FROM wallet_order_payments WHERE order_id = ANY(%s)",
        (order_ids,),
    ).fetchone()["n"] == 1
    assert db.execute(
        "SELECT count(*) AS n FROM subscriptions WHERE payment_order_id = ANY(%s)",
        (order_ids,),
    ).fetchone()["n"] == 1
    balances = client.get("/wallet", headers=auth_headers()).json()
    assert balances["cash_toman"] == 0
    assert balances["gift_toman"] == 0
    counters = db.execute(
        """SELECT cash_balance_toman,gift_balance_toman,reserved_cash_toman
           FROM wallet_accounts WHERE user_id=%s""",
        (USER_ID,),
    ).fetchone()
    assert counters == {
        "cash_balance_toman": 0,
        "gift_balance_toman": 0,
        "reserved_cash_toman": 0,
    }
    statuses = db.execute(
        "SELECT status,count(*) AS n FROM payment_orders WHERE id=ANY(%s) GROUP BY status",
        (order_ids,),
    ).fetchall()
    assert {row["status"]: row["n"] for row in statuses} == {"created": 1, "paid": 1}


def test_concurrent_withdrawal_reservations_cannot_reserve_the_same_cash_twice(client, db):
    from concurrent.futures import ThreadPoolExecutor
    from commerce_service.wallet.wallet_repository import post_ledger_entry, request_withdrawal

    client.get("/wallet", headers=auth_headers())
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=100000, idempotency_key="withdrawal-concurrency-seed-001",
    )
    bank_id = uuid4()
    db.execute(
        """INSERT INTO wallet_bank_accounts
           (id,user_id,account_fingerprint,encrypted_account_token,verification_status,verified_at)
           VALUES (%s,%s,%s,'vault-reference:concurrency','verified',now())""",
        (bank_id, USER_ID, "a" * 64),
    )
    db.commit()

    def request(key):
        try:
            with psycopg.connect(DSN, row_factory=dict_row) as connection:
                row = request_withdrawal(
                    connection, user_id=USER_ID, amount_toman=60000,
                    bank_account_id=bank_id, idempotency_key=key,
                )
                return ("created", row)
        except ValueError as exc:
            return ("rejected", str(exc))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(request, [
            "withdrawal-concurrency-a", "withdrawal-concurrency-b",
        ]))
    assert sum(status == "created" for status, _ in results) == 1, results
    assert sum(status == "rejected" for status, _ in results) == 1, results
    wallet = client.get("/wallet", headers=auth_headers()).json()
    assert wallet["cash_toman"] == 100000
    assert wallet["reserved_cash_toman"] == 60000
    assert wallet["withdrawable_toman"] == 40000
    counters = db.execute(
        "SELECT cash_balance_toman,reserved_cash_toman FROM wallet_accounts WHERE user_id=%s",
        (USER_ID,),
    ).fetchone()
    assert counters == {"cash_balance_toman": 100000, "reserved_cash_toman": 60000}
    assert db.execute(
        "SELECT count(*) AS n FROM withdrawal_requests WHERE user_id=%s AND status='requested'",
        (USER_ID,),
    ).fetchone()["n"] == 1


def test_refunds_are_idempotent_provider_verified_and_reconciled_without_wallet_credit(
    client, db, monkeypatch,
):
    import hashlib
    import hmac
    import json
    from commerce_service.payments import api as payment_api
    from commerce_service.payments import gateways as gateway_module
    from commerce_service.payments.domain import PaymentStart, VerifiedPayment, VerifiedRefund

    class FakeGateway:
        configured = True

        def __init__(self):
            self.refund_calls = {}
            self.refund_states = {}

        def initiate(self, request):
            return PaymentStart(
                provider_order_id="provider-order-refund-001",
                redirect_url="https://checkout.example.test/refund-session",
            )

        def verify(self, *, provider_order_id, callback_data):
            unsigned = {k: v for k, v in callback_data.items() if k != "signature"}
            canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode()
            expected = hmac.new(b"refund-test-secret", canonical, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(callback_data.get("signature", ""), expected):
                from commerce_service.payments.domain import PaymentRejected
                raise PaymentRejected("forged callback")
            return VerifiedPayment(
                provider_event_id=callback_data["event_id"],
                provider_order_id=provider_order_id,
                amount_toman=callback_data["amount_toman"],
                success=True,
            )

        def refund(self, *, provider_order_id, amount_toman, idempotency_key):
            if idempotency_key not in self.refund_calls:
                provider_id = f"provider-refund-{len(self.refund_calls) + 1}"
                self.refund_calls[idempotency_key] = provider_id
                self.refund_states[provider_id] = "pending"
            return self.refund_calls[idempotency_key]

        def verify_refund(self, *, provider_order_id, provider_refund_id):
            return VerifiedRefund(
                provider_event_id=f"refund-event-{provider_refund_id}",
                provider_refund_id=provider_refund_id,
                amount_toman=300000 if provider_refund_id == "provider-refund-1" else 599000,
                status=self.refund_states[provider_refund_id],
            )

    gateway = FakeGateway()
    real_get_gateway = gateway_module.get_gateway
    monkeypatch.setattr(payment_api, "get_gateway", lambda _provider: gateway)
    # The real adapter is deliberately unconfigured. A refund request must
    # persist as requested and fail closed; later adapter activation can resume
    # the same idempotency key without creating a second refund.
    monkeypatch.setattr(gateway_module, "get_gateway", real_get_gateway)
    monkeypatch.setenv(
        "COMMERCE_PAYMENT_CALLBACK_URL",
        "https://saas.example.test/api/v1/payments/providers/snappay/return",
    )

    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "refund-test-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["order"]["id"]
    checkout = client.post(
        f"/payments/orders/{order_id}/checkout",
        headers=auth_headers(),
        json={"provider": "snappay"},
    )
    assert checkout.status_code == 200, checkout.text

    callback_data = {
        "provider_order_id": "provider-order-refund-001",
        "event_id": "provider-payment-event-refund-001",
        "amount_toman": 899000,
    }
    callback_data["signature"] = hmac.new(
        b"refund-test-secret",
        json.dumps(callback_data, sort_keys=True, separators=(",", ":")).encode(),
        hashlib.sha256,
    ).hexdigest()
    settled = client.post(
        "/payments/providers/snappay/return", json=callback_data,
    )
    assert settled.status_code == 200, settled.text
    ledger_before = db.execute(
        "SELECT count(*) AS n FROM wallet_ledger_entries WHERE user_id=%s",
        (USER_ID,),
    ).fetchone()["n"]

    _make_superadmin(monkeypatch)
    headers = {**auth_headers(), "Idempotency-Key": "refund-request-300k-001"}
    request_body = {"amount_toman": 300000, "reason": "Customer refund request"}
    unconfigured = client.post(
        f"/admin/payments/orders/{order_id}/refunds",
        headers=headers, json=request_body,
    )
    assert unconfigured.status_code == 503
    queued = db.execute(
        "SELECT id,status,provider_refund_id FROM payment_refunds WHERE idempotency_key=%s",
        ("refund-request-300k-001",),
    ).fetchone()
    assert queued["status"] == "requested"
    assert queued["provider_refund_id"] is None
    assert db.execute(
        """SELECT count(*) AS n FROM commerce_admin_audit_logs
           WHERE action='commerce.payment.refund.request' AND target_id=%s""",
        (str(queued["id"]),),
    ).fetchone()["n"] == 1

    monkeypatch.setattr(gateway_module, "get_gateway", lambda _provider: gateway)
    submitted = client.post(
        f"/admin/payments/orders/{order_id}/refunds",
        headers=headers, json=request_body,
    )
    assert submitted.status_code == 202, submitted.text
    refund_id = submitted.json()["refund"]["id"]
    assert submitted.json()["refund"]["status"] == "pending"
    assert submitted.json()["refund"]["provider_refund_id"] == "provider-refund-1"
    assert len(gateway.refund_calls) == 1

    replay = client.post(
        f"/admin/payments/orders/{order_id}/refunds",
        headers=headers, json=request_body,
    )
    assert replay.status_code == 202
    assert replay.json()["already_processed"] is True
    assert len(gateway.refund_calls) == 1

    conflict = client.post(
        f"/admin/payments/orders/{order_id}/refunds",
        headers=headers, json={"amount_toman": 200000, "reason": "Different amount"},
    )
    assert conflict.status_code == 409

    over_refund = client.post(
        f"/admin/payments/orders/{order_id}/refunds",
        headers={**auth_headers(), "Idempotency-Key": "refund-request-over-001"},
        json={"amount_toman": 700000, "reason": "Exceeds remaining amount"},
    )
    assert over_refund.status_code == 409

    # A client cannot mark a refund successful by posting a forged status.
    forged_reconcile = client.post(
        f"/admin/payments/refunds/{refund_id}/reconcile",
        headers=auth_headers(),
        json={"status": "succeeded", "provider_refund_id": "attacker-controlled"},
    )
    assert forged_reconcile.status_code == 409
    assert db.execute(
        "SELECT status FROM payment_refunds WHERE id=%s", (refund_id,)
    ).fetchone()["status"] == "pending"

    gateway.refund_states["provider-refund-1"] = "succeeded"
    partial = client.post(
        f"/admin/payments/refunds/{refund_id}/reconcile", headers=auth_headers(),
    )
    assert partial.status_code == 200, partial.text
    assert partial.json()["status"] == "succeeded"
    assert partial.json()["fully_refunded"] is False
    assert db.execute(
        "SELECT status FROM payment_orders WHERE id=%s", (order_id,)
    ).fetchone()["status"] == "paid"

    second = client.post(
        f"/admin/payments/orders/{order_id}/refunds",
        headers={**auth_headers(), "Idempotency-Key": "refund-request-remainder-001"},
        json={"amount_toman": 599000, "reason": "Refund remaining balance"},
    )
    assert second.status_code == 202, second.text
    second_id = second.json()["refund"]["id"]
    gateway.refund_states["provider-refund-2"] = "succeeded"
    completed = client.post(
        f"/admin/payments/refunds/{second_id}/reconcile", headers=auth_headers(),
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["fully_refunded"] is True
    assert db.execute(
        "SELECT status FROM payment_orders WHERE id=%s", (order_id,)
    ).fetchone()["status"] == "refunded"
    assert db.execute(
        "SELECT status FROM subscriptions WHERE payment_order_id=%s", (order_id,)
    ).fetchone()["status"] == "refunded"

    # Provider refunds go back to the original payment method; they must not
    # silently create a second wallet credit.
    assert db.execute(
        "SELECT count(*) AS n FROM wallet_ledger_entries WHERE user_id=%s",
        (USER_ID,),
    ).fetchone()["n"] == ledger_before
    history = client.get(
        f"/admin/payments/orders/{order_id}/refunds", headers=auth_headers(),
    )
    assert history.status_code == 200
    assert len(history.json()["refunds"]) == 2


@pytest.mark.parametrize("provider_success", [True, False])
@pytest.mark.parametrize("interruption", ["timeout", "process_crash"])
def test_superadmin_reconciliation_resolves_unknown_gateway_outcome_only_from_provider(
    client, db, monkeypatch, provider_success, interruption,
):
    from commerce_service.payments import api as payment_api
    from commerce_service.payments import gateways as gateway_module
    from commerce_service.payments.domain import VerifiedPayment
    from commerce_service.wallet.wallet_repository import post_ledger_entry

    class AmbiguousGateway:
        configured = True

        def __init__(self):
            self.attempt_key = None

        def initiate(self, request):
            self.attempt_key = request.idempotency_key
            # The provider may have accepted this request; its response was lost.
            raise TimeoutError("gateway response was lost after provider acceptance")

        def reconcile_payment(self, *, provider_order_id, idempotency_key):
            assert idempotency_key == self.attempt_key
            assert provider_order_id is None
            return VerifiedPayment(
                provider_event_id="provider-reconcile-event-001",
                provider_order_id="provider-order-reconcile-001",
                amount_toman=899000,
                success=provider_success,
                reference="provider-server-query",
            )

    gateway = AmbiguousGateway()
    monkeypatch.setattr(payment_api, "get_gateway", lambda _provider: gateway)
    monkeypatch.setattr(gateway_module, "get_gateway", lambda _provider: gateway)
    monkeypatch.setenv(
        "COMMERCE_PAYMENT_CALLBACK_URL",
        "https://saas.example.test/api/v1/payments/providers/snappay/return",
    )
    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "reconcile-unknown-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert created.status_code == 201, created.text
    order_id = created.json()["order"]["id"]

    if interruption == "timeout":
        checkout = client.post(
            f"/payments/orders/{order_id}/checkout",
            headers=auth_headers(),
            json={"provider": "snappay"},
        )
        assert checkout.status_code == 502
        attempt = db.execute(
            "SELECT id,status,failure_code,provider_order_id FROM payment_attempts WHERE order_id=%s",
            (order_id,),
        ).fetchone()
        assert attempt["status"] == "failed"
        assert attempt["failure_code"] == "TimeoutError"
        assert attempt["provider_order_id"] is None
    else:
        # Simulate the worker dying after the attempt was committed but before
        # the gateway call/response was persisted.
        from commerce_service.payments.repository import create_payment_attempt
        attempt = create_payment_attempt(
            db, order_id=UUID(order_id), provider="snappay",
        )
        db.commit()
        gateway.attempt_key = f"commerce-payment-attempt:{attempt['id']}"
        attempt = db.execute(
            "SELECT id,status,failure_code,provider_order_id FROM payment_attempts WHERE id=%s",
            (attempt["id"],),
        ).fetchone()
        assert attempt["status"] == "initiated"
        assert attempt["provider_order_id"] is None

    _make_superadmin(monkeypatch)
    reconciled = client.post(
        f"/admin/payments/orders/{order_id}/reconcile",
        headers=auth_headers(),
    )
    assert reconciled.status_code == 200, reconciled.text

    if provider_success:
        assert reconciled.json()["order_id"] == order_id
        assert db.execute(
            "SELECT status FROM payment_orders WHERE id=%s", (order_id,)
        ).fetchone()["status"] == "paid"
        assert db.execute(
            "SELECT status FROM payment_attempts WHERE order_id=%s", (order_id,)
        ).fetchone()["status"] == "verified"
        assert db.execute(
            "SELECT count(*) AS n FROM subscriptions WHERE payment_order_id=%s",
            (order_id,),
        ).fetchone()["n"] == 1
    else:
        assert reconciled.json()["status"] == "failed"
        assert db.execute(
            "SELECT status FROM payment_orders WHERE id=%s", (order_id,)
        ).fetchone()["status"] == "created"
        assert db.execute(
            "SELECT failure_code FROM payment_attempts WHERE order_id=%s", (order_id,)
        ).fetchone()["failure_code"] == "ProviderConfirmedFailure"
        assert db.execute(
            "SELECT count(*) AS n FROM subscriptions WHERE payment_order_id=%s",
            (order_id,),
        ).fetchone()["n"] == 0
        post_ledger_entry(
            db, user_id=USER_ID, bucket="cash", entry_type="topup",
            amount_toman=899000, idempotency_key="reconcile-failure-wallet-seed-001",
        )
        db.commit()
        paid_from_wallet = client.post(
            f"/payments/orders/{order_id}/wallet-pay",
            headers={**auth_headers(), "Idempotency-Key": "reconcile-failure-wallet-pay-001"},
        )
        assert paid_from_wallet.status_code == 200, paid_from_wallet.text


def test_withdrawal_settlement_is_bound_to_one_withdrawal_even_if_idempotency_key_is_reused(
    client, db,
):
    from commerce_service.wallet.wallet_repository import (
        post_ledger_entry, request_withdrawal, settle_withdrawal,
    )

    client.get("/wallet", headers=auth_headers())
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=500000, idempotency_key="withdrawal-settlement-seed-001",
    )
    bank_id = uuid4()
    db.execute(
        """INSERT INTO wallet_bank_accounts
           (id,user_id,account_fingerprint,encrypted_account_token,verification_status,verified_at)
           VALUES (%s,%s,%s,'vault-reference:settlement','verified',now())""",
        (bank_id, USER_ID, "b" * 64),
    )
    first = request_withdrawal(
        db, user_id=USER_ID, amount_toman=100000, bank_account_id=bank_id,
        idempotency_key="withdrawal-settlement-request-a",
    )
    second = request_withdrawal(
        db, user_id=USER_ID, amount_toman=100000, bank_account_id=bank_id,
        idempotency_key="withdrawal-settlement-request-b",
    )
    db.execute(
        "UPDATE withdrawal_requests SET status='approved' WHERE id=ANY(%s)",
        ([first["id"], second["id"]],),
    )
    db.commit()

    settled = settle_withdrawal(
        db, withdrawal_id=first["id"], reviewer_id=USER_ID,
        idempotency_key="withdrawal-settlement-shared-key",
    )
    assert settled["status"] == "paid"
    assert settled["already_processed"] is False

    exact_replay = settle_withdrawal(
        db, withdrawal_id=first["id"], reviewer_id=USER_ID,
        idempotency_key="withdrawal-settlement-shared-key",
    )
    assert exact_replay == {
        "withdrawal_id": first["id"],
        "status": "paid",
        "already_processed": True,
    }

    # A key already used for another withdrawal cannot make this withdrawal
    # appear paid or attach the first withdrawal's debit to the second.
    with pytest.raises(ValueError, match="different ledger data"):
        settle_withdrawal(
            db, withdrawal_id=second["id"], reviewer_id=USER_ID,
            idempotency_key="withdrawal-settlement-shared-key",
        )
    assert db.execute(
        "SELECT status FROM withdrawal_requests WHERE id=%s", (second["id"],)
    ).fetchone()["status"] == "approved"

    settled_second = settle_withdrawal(
        db, withdrawal_id=second["id"], reviewer_id=USER_ID,
        idempotency_key="withdrawal-settlement-second-key",
    )
    assert settled_second["status"] == "paid"
    assert settled_second["already_processed"] is False
    assert db.execute(
        """SELECT count(*) AS n FROM wallet_ledger_entries
           WHERE entry_type='withdrawal_debit' AND reference_type='withdrawal'""",
    ).fetchone()["n"] == 2
    assert db.execute(
        "SELECT sum(amount_toman) AS balance FROM wallet_ledger_entries WHERE user_id=%s AND bucket='cash'",
        (USER_ID,),
    ).fetchone()["balance"] == 300000
    assert db.execute(
        "SELECT count(*) AS n FROM withdrawal_requests WHERE id=ANY(%s) AND status='paid'",
        ([first["id"], second["id"]],),
    ).fetchone()["n"] == 2
    counters = db.execute(
        "SELECT cash_balance_toman,reserved_cash_toman FROM wallet_accounts WHERE user_id=%s",
        (USER_ID,),
    ).fetchone()
    assert counters == {"cash_balance_toman": 300000, "reserved_cash_toman": 0}


def test_ledger_idempotent_replay_returns_original_entry_after_balance_is_spent(client, db):
    from commerce_service.wallet.wallet_repository import post_ledger_entry

    client.get("/wallet", headers=auth_headers())
    credited = post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=100000, idempotency_key="ledger-replay-credit-001",
        description="Initial wallet credit",
    )
    db.commit()
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="admin_debit",
        amount_toman=-100000, idempotency_key="ledger-replay-spend-001",
        description="Spend the entire balance",
    )
    db.commit()

    replay = post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=100000, idempotency_key="ledger-replay-credit-001",
        description="Initial wallet credit",
    )
    db.commit()
    assert replay["id"] == credited["id"]
    assert db.execute(
        "SELECT count(*) AS n FROM wallet_ledger_entries WHERE user_id=%s",
        (USER_ID,),
    ).fetchone()["n"] == 2
    assert client.get("/wallet", headers=auth_headers()).json()["cash_toman"] == 0


def test_concurrent_wallet_purchase_and_withdrawal_share_one_atomic_cash_limit(client, db):
    from concurrent.futures import ThreadPoolExecutor
    from commerce_service.payments.repository import pay_order_with_wallet
    from commerce_service.wallet.wallet_repository import post_ledger_entry, request_withdrawal

    client.get("/wallet", headers=auth_headers())
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=899000, idempotency_key="mixed-wallet-race-seed-001",
    )
    bank_id = uuid4()
    db.execute(
        """INSERT INTO wallet_bank_accounts
           (id,user_id,account_fingerprint,encrypted_account_token,verification_status,verified_at)
           VALUES (%s,%s,%s,'vault-reference:mixed-race','verified',now())""",
        (bank_id, USER_ID, "c" * 64),
    )
    db.commit()
    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "mixed-wallet-race-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert created.status_code == 201, created.text
    order_id = UUID(created.json()["order"]["id"])

    def purchase():
        try:
            with psycopg.connect(DSN, row_factory=dict_row) as connection:
                return ("purchase", pay_order_with_wallet(
                    connection, order_id=order_id, user_id=USER_ID,
                    idempotency_key="mixed-wallet-race-purchase-001",
                ))
        except ValueError as exc:
            return ("purchase_rejected", str(exc))

    def withdraw():
        try:
            with psycopg.connect(DSN, row_factory=dict_row) as connection:
                return ("withdrawal", request_withdrawal(
                    connection, user_id=USER_ID, amount_toman=899000,
                    bank_account_id=bank_id,
                    idempotency_key="mixed-wallet-race-withdrawal-001",
                ))
        except ValueError as exc:
            return ("withdrawal_rejected", str(exc))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda fn: fn(), (purchase, withdraw)))

    assert sum(kind == "purchase" for kind, _ in results) + sum(
        kind == "withdrawal" for kind, _ in results
    ) == 1, results
    assert sum(kind == "purchase_rejected" for kind, _ in results) + sum(
        kind == "withdrawal_rejected" for kind, _ in results
    ) == 1, results

    wallet = client.get("/wallet", headers=auth_headers()).json()
    counters = db.execute(
        """SELECT cash_balance_toman,reserved_cash_toman
           FROM wallet_accounts WHERE user_id=%s""",
        (USER_ID,),
    ).fetchone()
    assert counters["cash_balance_toman"] == wallet["cash_toman"]
    assert counters["reserved_cash_toman"] == wallet["reserved_cash_toman"]
    assert counters["cash_balance_toman"] >= counters["reserved_cash_toman"] >= 0
    assert (
        counters["cash_balance_toman"],
        counters["reserved_cash_toman"],
    ) in {(0, 0), (899000, 899000)}


def test_wallet_reads_fail_closed_if_cached_counters_diverge_from_immutable_ledger(client, db):
    from commerce_service.wallet.wallet_repository import (
        get_wallet_balances, post_ledger_entry,
    )

    client.get("/wallet", headers=auth_headers())
    post_ledger_entry(
        db, user_id=USER_ID, bucket="cash", entry_type="topup",
        amount_toman=50000, idempotency_key="wallet-counter-drift-seed-001",
    )
    db.commit()

    # Simulate out-of-band DBA damage, not a permitted application write.
    db.execute(
        "ALTER TABLE wallet_accounts DISABLE TRIGGER trg_commerce_wallet_counter_update_guard"
    )
    db.execute(
        "UPDATE wallet_accounts SET cash_balance_toman=cash_balance_toman+1 WHERE user_id=%s",
        (USER_ID,),
    )
    db.execute(
        "ALTER TABLE wallet_accounts ENABLE TRIGGER trg_commerce_wallet_counter_update_guard"
    )
    db.commit()

    with pytest.raises(RuntimeError, match="diverged from the immutable ledger"):
        get_wallet_balances(db, USER_ID)


def test_commerce_runtime_role_cannot_mutate_wallet_accounts_directly(client, db):
    from scripts.manage_commerce_migrations import _grant_runtime_role

    client.get("/wallet", headers=auth_headers())
    # The disposable CI database is discarded after this job. A unique role
    # avoids requiring CREATEROLE's separate admin-option semantics for DROP.
    role = "commerce_wallet_guard_" + uuid4().hex[:12]
    db.execute(f"CREATE ROLE {role} LOGIN")
    _grant_runtime_role(db, role)

    privileges = db.execute(
        """SELECT has_table_privilege(%s,'public.wallet_accounts','SELECT') AS can_select,
                  has_table_privilege(%s,'public.wallet_accounts','INSERT') AS can_insert,
                  has_table_privilege(%s,'public.wallet_accounts','UPDATE') AS can_update,
                  has_table_privilege(%s,'public.wallet_accounts','DELETE') AS can_delete,
                  has_table_privilege(%s,'public.wallet_ledger_entries','INSERT') AS can_post_ledger""",
        (role,role,role,role,role),
    ).fetchone()
    assert privileges == {
        "can_select": True,
        "can_insert": True,
        "can_update": False,
        "can_delete": False,
        "can_post_ledger": True,
    }
    functions = db.execute(
        """SELECT p.proname,p.prosecdef,p.proconfig
           FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
           WHERE n.nspname='public'
             AND p.proname IN (
               'guard_commerce_wallet_ledger_insert',
               'apply_commerce_wallet_ledger_insert',
               'guard_commerce_withdrawal_reservation',
               'apply_commerce_withdrawal_reservation'
             )"""
    ).fetchall()
    assert len(functions) == 4
    assert all(row["prosecdef"] for row in functions)
    assert all(
        any("search_path=pg_catalog, public" in item for item in (row["proconfig"] or []))
        for row in functions
    )
    # Prove the restricted role can still post an immutable ledger entry;
    # its SECURITY DEFINER triggers update protected counters atomically.
    with db.transaction():
        db.execute(f"SET LOCAL ROLE {role}")
        db.execute(
            """INSERT INTO wallet_ledger_entries
               (user_id,bucket,entry_type,amount_toman,idempotency_key)
               VALUES (%s,'cash','topup',12345,%s)""",
            (USER_ID, "runtime-role-wallet-credit-" + role[-12:]),
        )
    assert db.execute(
        "SELECT cash_balance_toman FROM wallet_accounts WHERE user_id=%s",
        (USER_ID,),
    ).fetchone()["cash_balance_toman"] == 12345

def test_database_allows_only_one_unresolved_provider_attempt_per_order(client, db):
    from commerce_service.payments.repository import create_payment_attempt

    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "single-attempt-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert created.status_code == 201, created.text
    order_id = UUID(created.json()["order"]["id"])
    attempt = create_payment_attempt(db, order_id=order_id, provider="snappay")
    db.execute(
        "UPDATE payment_attempts SET status='failed',failure_code='TimeoutError' WHERE id=%s",
        (attempt["id"],),
    )
    db.commit()

    # The legacy partial index covers only initiated/pending rows. The new
    # invariant must also keep an ambiguous failed attempt reserved until
    # provider reconciliation confirms success or final failure.
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(
            """INSERT INTO payment_attempts(order_id,provider,amount_toman,currency,status)
               VALUES (%s,'digipay',899000,'toman','initiated')""",
            (order_id,),
        )
    db.rollback()
    assert db.execute(
        "SELECT count(*) AS n FROM payment_attempts WHERE order_id=%s",
        (order_id,),
    ).fetchone()["n"] == 1
    assert db.execute(
        "SELECT status,failure_code FROM payment_attempts WHERE id=%s",
        (attempt["id"],),
    ).fetchone() == {"status": "failed", "failure_code": "TimeoutError"}


def test_concurrent_partial_refunds_serialize_and_mark_fully_refunded_order(client, db):
    import hashlib
    import json
    from concurrent.futures import ThreadPoolExecutor
    from commerce_service.payments.domain import VerifiedRefund
    from commerce_service.payments.repository import (
        create_refund_request, mark_refund_submitted, record_verified_refund,
    )

    created = client.post(
        "/payments/orders",
        headers={**auth_headers(), "Idempotency-Key": "refund-race-order-001"},
        json={"plan_code": "premium_monthly"},
    )
    assert created.status_code == 201, created.text
    order_id = UUID(created.json()["order"]["id"])
    attempt_id = uuid4()
    db.execute(
        "UPDATE payment_orders SET status='paid',paid_at=now() WHERE id=%s",
        (order_id,),
    )
    db.execute(
        """INSERT INTO payment_attempts
           (id,order_id,provider,provider_order_id,amount_toman,currency,status,verified_at,settled_at)
           VALUES (%s,%s,'snappay','refund-race-provider-order',899000,'toman','verified',now(),now())""",
        (attempt_id,order_id),
    )
    first = create_refund_request(
        db, order_id=order_id, requested_by=USER_ID, amount_toman=449500,
        idempotency_key="refund-race-first-001", reason="First partial refund",
    )
    second = create_refund_request(
        db, order_id=order_id, requested_by=USER_ID, amount_toman=449500,
        idempotency_key="refund-race-second-001", reason="Second partial refund",
    )
    mark_refund_submitted(
        db, refund_id=first["id"], provider_refund_id="refund-race-provider-1",
    )
    mark_refund_submitted(
        db, refund_id=second["id"], provider_refund_id="refund-race-provider-2",
    )
    db.commit()

    def finalize(refund_id, provider_refund_id, event_id):
        verified = VerifiedRefund(
            provider_event_id=event_id,
            provider_refund_id=provider_refund_id,
            amount_toman=449500,
            status="succeeded",
        )
        canonical = {
            "provider_event_id": verified.provider_event_id,
            "provider_refund_id": verified.provider_refund_id,
            "amount_toman": verified.amount_toman,
            "status": verified.status,
        }
        digest = hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        with psycopg.connect(DSN, row_factory=dict_row) as connection:
            return record_verified_refund(
                connection, refund_id=refund_id, verified=verified,
                payload_sha256=digest,
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(
            lambda args: finalize(*args),
            [
                (first["id"], "refund-race-provider-1", "refund-race-event-1"),
                (second["id"], "refund-race-provider-2", "refund-race-event-2"),
            ],
        ))

    assert all(result["status"] == "succeeded" for result in results)
    assert db.execute(
        "SELECT status FROM payment_orders WHERE id=%s", (order_id,)
    ).fetchone()["status"] == "refunded"
    assert db.execute(
        "SELECT count(*) AS n FROM payment_refunds WHERE order_id=%s AND status='succeeded'",
        (order_id,),
    ).fetchone()["n"] == 2
    assert db.execute(
        "SELECT sum(amount_toman) AS total FROM payment_refunds WHERE order_id=%s AND status='succeeded'",
        (order_id,),
    ).fetchone()["total"] == 899000
