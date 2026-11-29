"""Payment persistence. All operations use the dedicated Commerce PostgreSQL connection."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from uuid import UUID
from .domain import PaymentRejected, validate_verified_payment

ORDER_TTL = timedelta(minutes=20)

def create_subscription_order(conn, *, user_id: UUID, plan_code: str, idempotency_key: str):
    if not idempotency_key or len(idempotency_key) > 100:
        raise ValueError("a valid idempotency key is required")
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT phone_e164, phone_verified_at, status FROM users WHERE id=%s FOR UPDATE",
                (user_id,),
            )
            user = cur.fetchone()
            if not user or user["status"] != "active":
                raise LookupError("active account not found")
            if not user["phone_e164"] or not user["phone_verified_at"]:
                raise PermissionError("verified phone is required before purchase")
            cur.execute(
                "SELECT id, code, title, duration_days, price_toman FROM plans "
                "WHERE code=%s AND active=TRUE FOR SHARE",
                (plan_code,),
            )
            plan = cur.fetchone()
            if not plan:
                raise LookupError("active subscription plan not found")
            cur.execute(
                """INSERT INTO payment_orders
                   (user_id,plan_id,amount_toman,plan_duration_days,status,idempotency_key,phone_e164,expires_at)
                   VALUES (%s,%s,%s,%s,'created',%s,%s,%s)
                   ON CONFLICT (idempotency_key) DO NOTHING
                   RETURNING id,user_id,plan_id,amount_toman,plan_duration_days,status,created_at,expires_at""",
                (user_id, plan["id"], plan["price_toman"], plan["duration_days"], idempotency_key,
                 user["phone_e164"], datetime.now(timezone.utc) + ORDER_TTL),
            )
            order = cur.fetchone()
            if order is None:
                cur.execute(
                    """SELECT id,user_id,plan_id,amount_toman,plan_duration_days,status,created_at,expires_at
                       FROM payment_orders WHERE idempotency_key=%s""", (idempotency_key,)
                )
                order = cur.fetchone()
                if order["user_id"] != user_id or order["plan_id"] != plan["id"]:
                    raise ValueError("idempotency key was already used for a different order")
            order["plan_code"] = plan["code"]
            order["plan_title"] = plan["title"]
            order["duration_days"] = order["plan_duration_days"]
            return order

def get_order_for_user(conn, *, order_id: UUID, user_id: UUID):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT o.id,o.user_id,o.plan_id,o.amount_toman,o.status,o.created_at,
                      o.expires_at,o.paid_at,p.code AS plan_code,p.title AS plan_title
               FROM payment_orders o JOIN plans p ON p.id=o.plan_id
               WHERE o.id=%s AND o.user_id=%s""", (order_id,user_id)
        )
        return cur.fetchone()

def create_payment_attempt(conn, *, order_id: UUID, provider: str):
    """Create one attempt, or safely resume an unknown request with the same key."""
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id,amount_toman,status,expires_at
                   FROM payment_orders WHERE id=%s FOR UPDATE""",
                (order_id,),
            )
            order = cur.fetchone()
            if not order:
                raise LookupError("order not found")
            if order["status"] not in {"created", "pending"}:
                raise ValueError("order is not payable")
            if order["expires_at"] and order["expires_at"] <= datetime.now(timezone.utc):
                raise ValueError("order has expired")

            cur.execute(
                """SELECT id,provider,provider_order_id,status,failure_code,
                          amount_toman
                   FROM payment_attempts
                   WHERE order_id=%s
                     AND (
                         status IN ('initiated','pending','verified')
                         OR (status='failed' AND COALESCE(failure_code,'') NOT IN
                             ('PaymentNotConfigured','ProviderConfirmedFailure'))
                     )
                   ORDER BY created_at DESC,id DESC
                   LIMIT 1 FOR UPDATE""",
                (order_id,),
            )
            existing = cur.fetchone()
            if existing:
                if existing["provider"] != provider:
                    raise ValueError("an unresolved payment attempt must be retried with its original provider")
                # The provider may have accepted a request before our HTTP
                # response timed out. Reissue only the same attempt with the
                # same deterministic provider idempotency key; never create a
                # second provider transaction for this order.
                if (existing["status"] == "failed"
                        and existing["provider_order_id"] is None):
                    cur.execute(
                        """UPDATE payment_attempts
                           SET status='initiated',failure_code=NULL,failure_message=NULL
                           WHERE id=%s
                           RETURNING id,order_id,provider,amount_toman,status""",
                        (existing["id"],),
                    )
                    return cur.fetchone()
                raise ValueError("a prior payment attempt has an unresolved provider outcome")

            cur.execute(
                """INSERT INTO payment_attempts(order_id,provider,amount_toman,currency,status)
                   VALUES (%s,%s,%s,'toman','initiated')
                   RETURNING id,order_id,provider,amount_toman,status""",
                (order_id,provider,order["amount_toman"]),
            )
            return cur.fetchone()

def attach_provider_checkout(conn, *, attempt_id: UUID, provider_order_id: str,
                             redirect_url: str, request_ref: str | None):
    if not provider_order_id or len(provider_order_id) > 160:
        raise ValueError("invalid provider order reference")
    if not redirect_url.startswith("https://"):
        raise ValueError("gateway checkout URL must use HTTPS")
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE payment_attempts
                   SET provider_order_id=%s,redirect_url=%s,request_ref=%s,status='pending'
                   WHERE id=%s AND status='initiated'
                   RETURNING order_id""",
                (provider_order_id,redirect_url,request_ref,attempt_id),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError("payment attempt is no longer initiatable")
            cur.execute(
                "UPDATE payment_orders SET status='pending',updated_at=now() WHERE id=%s",
                (row["order_id"],),
            )

def mark_attempt_failed(conn, *, attempt_id: UUID, failure_code: str, failure_message: str):
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE payment_attempts SET status='failed',failure_code=%s,
                   failure_message=%s WHERE id=%s AND status='initiated'""",
                (failure_code[:80],failure_message[:300],attempt_id),
            )

def settle_verified_payment(conn, *, order_id: UUID, attempt_id: UUID, provider: str,
                            verified, payload_sha256: str):
    """Settle once; accept only an exact replay of the already-processed provider event."""
    import re

    if not isinstance(payload_sha256,str) or not re.fullmatch(r"[0-9a-fA-F]{64}",payload_sha256):
        raise ValueError("payload_sha256 must be a 64-character SHA-256 hex digest")

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """SELECT o.id,o.user_id,o.plan_id,o.amount_toman,o.plan_duration_days AS duration_days,o.status,
                          a.provider,a.provider_order_id,a.amount_toman AS attempt_amount_toman,
                          a.status AS attempt_status,a.failure_code
                   FROM payment_orders o
                   JOIN payment_attempts a ON a.order_id=o.id
                   WHERE o.id=%s AND a.id=%s FOR UPDATE OF o,a""",
                (order_id,attempt_id),
            )
            row = cur.fetchone()
            if not row or row["provider"] != provider:
                raise LookupError("payment attempt not found")
            if row["provider_order_id"] and row["provider_order_id"] != verified.provider_order_id:
                raise PaymentRejected("provider order reference mismatch")

            # A retry is successful only when it is byte-for-byte bound to the
            # same provider event, order and payload digest. Reusing an event ID
            # with different content is a hard rejection, not a silent dedupe.
            cur.execute(
                """SELECT order_id,event_type,payload_sha256,processing_status
                   FROM gateway_events WHERE provider=%s AND provider_event_id=%s""",
                (provider,verified.provider_event_id),
            )
            prior_event = cur.fetchone()
            if prior_event:
                same_event = (
                    prior_event["order_id"] == order_id
                    and prior_event["event_type"] == "payment.verified"
                    and prior_event["payload_sha256"].strip() == payload_sha256
                )
                if not same_event:
                    raise PaymentRejected("provider event ID was reused with different event data")
                if prior_event["processing_status"] == "processed":
                    return {"already_processed":True,"order_id":order_id}
                raise PaymentRejected("provider event was already received and needs reconciliation")

            if row["status"] == "paid":
                raise PaymentRejected("order is already settled by a different provider event")
            if row["status"] not in {"created","pending"}:
                raise PaymentRejected("order is not eligible for settlement")
            if row["attempt_status"] not in {"initiated", "pending"} and not (
                row["attempt_status"] == "failed"
                and row["failure_code"] not in {"PaymentNotConfigured", "ProviderConfirmedFailure"}
            ):
                raise PaymentRejected("payment attempt is not awaiting verification")
            if row["attempt_amount_toman"] != row["amount_toman"]:
                raise PaymentRejected("payment attempt amount does not match the order")

            validate_verified_payment(expected_amount_toman=row["amount_toman"],verified=verified)
            cur.execute(
                """INSERT INTO gateway_events
                   (provider,provider_event_id,order_id,event_type,payload_sha256,processing_status)
                   VALUES (%s,%s,%s,'payment.verified',%s,'received')
                   ON CONFLICT (provider,provider_event_id) DO NOTHING RETURNING id""",
                (provider,verified.provider_event_id,order_id,payload_sha256),
            )
            event = cur.fetchone()
            if not event:
                # This can occur when the same provider event is concurrently
                # delivered for another order. Re-read and verify the exact tuple.
                cur.execute(
                    """SELECT order_id,event_type,payload_sha256,processing_status
                       FROM gateway_events WHERE provider=%s AND provider_event_id=%s""",
                    (provider,verified.provider_event_id),
                )
                duplicate = cur.fetchone()
                if (duplicate and duplicate["order_id"] == order_id
                        and duplicate["event_type"] == "payment.verified"
                        and duplicate["payload_sha256"].strip() == payload_sha256
                        and duplicate["processing_status"] == "processed"):
                    return {"already_processed":True,"order_id":order_id}
                raise PaymentRejected("provider event was already received and needs reconciliation")

            cur.execute(
                """UPDATE payment_attempts
                   SET status='verified',provider_order_id=COALESCE(provider_order_id,%s),
                       verified_at=now(),settled_at=now(),failure_code=NULL,failure_message=NULL
                   WHERE id=%s""",
                (verified.provider_order_id,attempt_id),
            )
            cur.execute(
                "UPDATE payment_orders SET status='paid',paid_at=now(),updated_at=now() WHERE id=%s",
                (order_id,),
            )
            cur.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (row["user_id"],))
            cur.execute(
                """WITH next_start AS (
                       SELECT GREATEST(now(), COALESCE(MAX(ends_at), now())) AS starts_at
                       FROM subscriptions
                       WHERE user_id=%s AND status='active' AND ends_at>now()
                   )
                   INSERT INTO subscriptions
                       (user_id,plan_id,status,starts_at,ends_at,payment_order_id)
                   SELECT %s,%s,'active',next_start.starts_at,
                          next_start.starts_at + (%s * interval '1 day'),%s
                   FROM next_start
                   ON CONFLICT (payment_order_id) WHERE payment_order_id IS NOT NULL DO NOTHING""",
                (row["user_id"],row["user_id"],row["plan_id"],row["duration_days"],order_id),
            )
            # Referral rewards are issued only from this trusted, verified settlement path.
            from commerce_service.wallet.referrals import qualify_and_reward_referral
            qualify_and_reward_referral(
                conn,referred_user_id=row["user_id"],payment_order_id=order_id
            )
            cur.execute(
                "UPDATE gateway_events SET processing_status='processed',processed_at=now() WHERE id=%s",
                (event["id"],),
            )
            return {"already_processed":False,"order_id":order_id}


def find_attempt_by_provider_order(conn, *, provider: str, provider_order_id: str):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT a.id AS attempt_id,a.order_id,a.provider,a.provider_order_id,
                      o.amount_toman,o.status AS order_status
               FROM payment_attempts a JOIN payment_orders o ON o.id=a.order_id
               WHERE a.provider=%s AND a.provider_order_id=%s""",
            (provider,provider_order_id),
        )
        return cur.fetchone()



def pay_order_with_wallet(conn, *, order_id: UUID, user_id: UUID, idempotency_key: str):
    """Atomically debit gift then available cash and activate the paid subscription.

    An order with any unreconciled gateway attempt cannot be wallet-paid. The
    order row and wallet account are locked so concurrent gateway callbacks,
    wallet payments and withdrawals cannot spend or settle the same funds twice.
    """
    if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 120:
        raise ValueError("a valid wallet payment idempotency key is required")

    from commerce_service.wallet.wallet_repository import (
        _lock_wallet, get_wallet_balances, post_ledger_entry,
    )
    from commerce_service.wallet.referrals import qualify_and_reward_referral

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """SELECT o.id,o.user_id,o.plan_id,o.amount_toman,o.plan_duration_days AS duration_days,
                          o.status,o.expires_at
                   FROM payment_orders o
                   WHERE o.id=%s AND o.user_id=%s
                   FOR UPDATE OF o""",
                (order_id, user_id),
            )
            order = cur.fetchone()
            if not order:
                raise LookupError("order not found")

            cur.execute(
                """SELECT id,order_id,user_id,amount_toman,gift_debit_toman,
                          cash_debit_toman,idempotency_key
                   FROM wallet_order_payments
                   WHERE idempotency_key=%s
                   FOR UPDATE""",
                (idempotency_key,),
            )
            by_key = cur.fetchone()
            if by_key:
                if by_key["order_id"] != order_id or by_key["user_id"] != user_id:
                    raise ValueError("idempotency key was already used for a different wallet payment")
                return {
                    "order_id": order_id,
                    "status": "paid",
                    "amount_toman": by_key["amount_toman"],
                    "gift_debit_toman": by_key["gift_debit_toman"],
                    "cash_debit_toman": by_key["cash_debit_toman"],
                    "already_processed": True,
                }

            cur.execute(
                "SELECT id FROM wallet_order_payments WHERE order_id=%s FOR UPDATE",
                (order_id,),
            )
            if cur.fetchone():
                raise ValueError("order has already been paid from the wallet")
            if order["status"] != "created":
                raise ValueError("only an unstarted order can be paid from the wallet")
            if order["expires_at"] and order["expires_at"] <= datetime.now(timezone.utc):
                raise ValueError("order has expired")

            # An ordinary failure may have an unknown provider outcome (for
            # example, a timeout after the gateway accepted the request), so
            # keep wallet payment blocked until reconciliation. PaymentNotConfigured
            # is different: the adapter failed closed before any provider request
            # could be sent, so this failed attempt is safe to bypass.
            cur.execute(
                """SELECT id FROM payment_attempts
                   WHERE order_id=%s
                     AND (
                         status IN ('initiated','pending','verified')
                         OR (
                             status='failed'
                             AND COALESCE(failure_code,'') NOT IN
                                 ('PaymentNotConfigured','ProviderConfirmedFailure')
                         )
                     )
                   LIMIT 1 FOR UPDATE""",
                (order_id,),
            )
            if cur.fetchone():
                raise ValueError("order has a prior payment attempt that must be reconciled")

            cur.execute(
                """SELECT status,phone_e164,phone_verified_at
                   FROM users WHERE id=%s FOR UPDATE""",
                (user_id,),
            )
            user = cur.fetchone()
            if not user or user["status"] != "active":
                raise PermissionError("active account is required")
            if not user["phone_e164"] or not user["phone_verified_at"]:
                raise PermissionError("verified phone is required before purchase")

            _lock_wallet(conn, user_id)
            balances = get_wallet_balances(conn, user_id)
            spendable_cash = balances.withdrawable_toman
            spendable_total = balances.gift_toman + spendable_cash
            amount = order["amount_toman"]
            if amount > spendable_total:
                raise ValueError("insufficient spendable wallet balance")

            gift_debit = min(balances.gift_toman, amount)
            cash_debit = amount - gift_debit
            gift_entry = None
            cash_entry = None
            if gift_debit:
                gift_entry = post_ledger_entry(
                    conn, user_id=user_id, bucket="gift",
                    entry_type="purchase_debit", amount_toman=-gift_debit,
                    idempotency_key=f"wallet-order:{order_id}:gift",
                    reference_type="payment_order", reference_id=order_id,
                    description="Subscription paid from gift wallet balance",
                )
            if cash_debit:
                cash_entry = post_ledger_entry(
                    conn, user_id=user_id, bucket="cash",
                    entry_type="purchase_debit", amount_toman=-cash_debit,
                    idempotency_key=f"wallet-order:{order_id}:cash",
                    reference_type="payment_order", reference_id=order_id,
                    description="Subscription paid from cash wallet balance",
                )

            cur.execute(
                """INSERT INTO wallet_order_payments
                   (order_id,user_id,amount_toman,gift_debit_toman,cash_debit_toman,
                    gift_ledger_entry_id,cash_ledger_entry_id,idempotency_key)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                   RETURNING id""",
                (
                    order_id, user_id, amount, gift_debit, cash_debit,
                    gift_entry["id"] if gift_entry else None,
                    cash_entry["id"] if cash_entry else None,
                    idempotency_key,
                ),
            )
            cur.execute(
                """UPDATE payment_orders SET status='paid',paid_at=now(),updated_at=now()
                   WHERE id=%s AND status='created'""",
                (order_id,),
            )
            if cur.rowcount != 1:
                raise ValueError("order changed while wallet payment was being processed")

            cur.execute(
                """WITH next_start AS (
                       SELECT GREATEST(now(),COALESCE(MAX(ends_at),now())) AS starts_at
                       FROM subscriptions
                       WHERE user_id=%s AND status='active' AND ends_at>now()
                   )
                   INSERT INTO subscriptions
                       (user_id,plan_id,status,starts_at,ends_at,payment_order_id)
                   SELECT %s,%s,'active',next_start.starts_at,
                          next_start.starts_at+(%s*interval '1 day'),%s
                   FROM next_start
                   ON CONFLICT (payment_order_id) WHERE payment_order_id IS NOT NULL
                   DO NOTHING""",
                (user_id,user_id,order["plan_id"],order["duration_days"],order_id),
            )
            qualify_and_reward_referral(
                conn, referred_user_id=user_id, payment_order_id=order_id,
            )
            return {
                "order_id": order_id,
                "status": "paid",
                "amount_toman": amount,
                "gift_debit_toman": gift_debit,
                "cash_debit_toman": cash_debit,
                "already_processed": False,
            }


def create_refund_request(
    conn, *, order_id: UUID, requested_by: UUID, amount_toman: int,
    idempotency_key: str, reason: str,
):
    """Reserve a partial/full refund against a paid provider transaction."""
    if isinstance(amount_toman, bool) or not isinstance(amount_toman, int) or amount_toman <= 0:
        raise ValueError("refund amount must be a positive integer Toman")
    if not isinstance(idempotency_key, str) or not 8 <= len(idempotency_key) <= 120:
        raise ValueError("valid refund idempotency key is required")
    reason = reason.strip() if isinstance(reason, str) else ""
    if not 3 <= len(reason) <= 300:
        raise ValueError("refund reason must contain 3 to 300 characters")

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id,amount_toman,status FROM payment_orders WHERE id=%s FOR UPDATE",
                (order_id,),
            )
            order = cur.fetchone()
            if not order:
                raise LookupError("payment order not found")

            cur.execute(
                """SELECT r.id,r.order_id,r.payment_attempt_id,r.amount_toman,r.status,
                          r.idempotency_key,r.provider_refund_id,r.reason,r.requested_by,
                          a.provider,a.provider_order_id
                   FROM payment_refunds r
                   JOIN payment_attempts a ON a.id=r.payment_attempt_id
                   WHERE r.idempotency_key=%s FOR UPDATE OF r""",
                (idempotency_key,),
            )
            existing = cur.fetchone()
            if existing:
                expected = (order_id, requested_by, amount_toman, reason)
                actual = (
                    existing["order_id"], existing["requested_by"],
                    existing["amount_toman"], existing["reason"],
                )
                if actual != expected:
                    raise ValueError("refund idempotency key was reused with different data")
                return {**existing, "already_processed": True}

            if order["status"] != "paid":
                raise ValueError("only paid orders can be refunded")
            cur.execute(
                """SELECT id,provider,provider_order_id
                   FROM payment_attempts
                   WHERE order_id=%s AND status='verified'
                     AND provider_order_id IS NOT NULL
                   ORDER BY settled_at DESC NULLS LAST,created_at DESC
                   LIMIT 1 FOR UPDATE""",
                (order_id,),
            )
            attempt = cur.fetchone()
            if not attempt:
                raise ValueError("a verified provider payment is required for gateway refund")

            cur.execute(
                """SELECT COALESCE(SUM(amount_toman),0)::bigint AS reserved
                   FROM payment_refunds
                   WHERE order_id=%s AND status IN ('requested','pending','succeeded')""",
                (order_id,),
            )
            already_refunded_or_pending = cur.fetchone()["reserved"]
            if amount_toman > order["amount_toman"] - already_refunded_or_pending:
                raise ValueError("refund amount exceeds the remaining refundable balance")

            cur.execute(
                """INSERT INTO payment_refunds
                   (order_id,payment_attempt_id,amount_toman,status,idempotency_key,
                    reason,requested_by)
                   VALUES (%s,%s,%s,'requested',%s,%s,%s)
                   RETURNING id,order_id,payment_attempt_id,amount_toman,status,
                             idempotency_key,provider_refund_id,reason,requested_by""",
                (order_id,attempt["id"],amount_toman,idempotency_key,reason,requested_by),
            )
            refund = cur.fetchone()
            return {
                **refund,
                "provider": attempt["provider"],
                "provider_order_id": attempt["provider_order_id"],
                "already_processed": False,
            }


def mark_refund_submitted(conn, *, refund_id: UUID, provider_refund_id: str):
    if not isinstance(provider_refund_id, str) or not provider_refund_id.strip() or len(provider_refund_id) > 160:
        raise ValueError("invalid provider refund reference")
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT status,provider_refund_id FROM payment_refunds WHERE id=%s FOR UPDATE",
                (refund_id,),
            )
            row = cur.fetchone()
            if not row:
                raise LookupError("refund not found")
            if row["status"] == "pending" and row["provider_refund_id"] == provider_refund_id:
                return {"already_processed": True, "status": "pending"}
            if row["status"] != "requested":
                raise ValueError("refund is no longer awaiting provider submission")
            cur.execute(
                """UPDATE payment_refunds
                   SET status='pending',provider_refund_id=%s,updated_at=now()
                   WHERE id=%s AND status='requested'""",
                (provider_refund_id,refund_id),
            )
            return {"already_processed": False, "status": "pending"}


def get_refund_for_reconciliation(conn, *, refund_id: UUID):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT r.id,r.order_id,r.payment_attempt_id,r.amount_toman,r.status,
                      r.provider_refund_id,a.provider,a.provider_order_id
               FROM payment_refunds r
               JOIN payment_attempts a ON a.id=r.payment_attempt_id
               WHERE r.id=%s""",
            (refund_id,),
        )
        return cur.fetchone()


def record_verified_refund(
    conn, *, refund_id: UUID, verified, payload_sha256: str,
):
    """Apply only a provider-queried terminal refund result; never trust admin input."""
    import re
    if not isinstance(payload_sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", payload_sha256):
        raise ValueError("payload_sha256 must be a 64-character SHA-256 hex digest")
    if verified.status not in {"succeeded", "failed"}:
        raise PaymentRejected("provider refund status is not final")
    if not verified.provider_event_id or not verified.provider_refund_id:
        raise PaymentRejected("provider refund verification is incomplete")
    if isinstance(verified.amount_toman, bool) or not isinstance(verified.amount_toman, int) or verified.amount_toman <= 0:
        raise PaymentRejected("provider refund amount is invalid")

    with conn.transaction():
        with conn.cursor() as cur:
            # Serialize all refund finalizations for one order. Lock order
            # before refund row to match create_refund_request's lock order and
            # ensure concurrent partial refunds calculate the aggregate against
            # a committed, up-to-date set of succeeded refunds.
            cur.execute(
                "SELECT order_id FROM payment_refunds WHERE id=%s",
                (refund_id,),
            )
            owner = cur.fetchone()
            if not owner:
                raise LookupError("refund not found")
            cur.execute(
                "SELECT id FROM payment_orders WHERE id=%s FOR UPDATE",
                (owner["order_id"],),
            )
            if not cur.fetchone():
                raise LookupError("payment order for refund not found")
            cur.execute(
                """SELECT r.id,r.order_id,r.amount_toman,r.status,r.provider_refund_id,
                          a.provider
                   FROM payment_refunds r
                   JOIN payment_attempts a ON a.id=r.payment_attempt_id
                   WHERE r.id=%s FOR UPDATE OF r""",
                (refund_id,),
            )
            refund = cur.fetchone()
            if not refund:
                raise LookupError("refund not found")
            if (refund["provider_refund_id"] != verified.provider_refund_id
                    or refund["amount_toman"] != verified.amount_toman):
                raise PaymentRejected("provider refund reference or amount mismatch")

            event_type = "refund." + verified.status
            cur.execute(
                """SELECT order_id,event_type,payload_sha256,processing_status
                   FROM gateway_events WHERE provider=%s AND provider_event_id=%s""",
                (refund["provider"],verified.provider_event_id),
            )
            prior = cur.fetchone()
            if prior:
                if (prior["order_id"] != refund["order_id"]
                        or prior["event_type"] != event_type
                        or prior["payload_sha256"].strip() != payload_sha256):
                    raise PaymentRejected("provider refund event ID was reused with different data")
                if prior["processing_status"] == "processed":
                    return {"already_processed": True, "refund_id": refund_id,
                            "status": verified.status}
                raise PaymentRejected("provider refund event requires manual investigation")

            if refund["status"] not in {"pending", "requested"}:
                raise PaymentRejected("refund is already in a terminal state")

            cur.execute(
                """INSERT INTO gateway_events
                   (provider,provider_event_id,order_id,event_type,payload_sha256,processing_status)
                   VALUES (%s,%s,%s,%s,%s,'received')
                   ON CONFLICT (provider,provider_event_id) DO NOTHING
                   RETURNING id""",
                (refund["provider"],verified.provider_event_id,refund["order_id"],
                 event_type,payload_sha256),
            )
            event = cur.fetchone()
            if not event:
                raise PaymentRejected("provider refund event is already being processed")

            cur.execute(
                """UPDATE payment_refunds
                   SET status=%s,completed_at=now(),updated_at=now()
                   WHERE id=%s""",
                (verified.status,refund_id),
            )
            fully_refunded = False
            if verified.status == "succeeded":
                cur.execute(
                    """SELECT COALESCE(SUM(amount_toman),0)::bigint AS refunded
                       FROM payment_refunds WHERE order_id=%s AND status='succeeded'""",
                    (refund["order_id"],),
                )
                refunded = cur.fetchone()["refunded"]
                cur.execute(
                    "SELECT amount_toman FROM payment_orders WHERE id=%s",
                    (refund["order_id"],),
                )
                order_amount = cur.fetchone()["amount_toman"]
                fully_refunded = refunded >= order_amount
                if fully_refunded:
                    cur.execute(
                        """UPDATE payment_orders SET status='refunded',updated_at=now()
                           WHERE id=%s AND status='paid'""",
                        (refund["order_id"],),
                    )
                    cur.execute(
                        """UPDATE subscriptions SET status='refunded'
                           WHERE payment_order_id=%s AND status='active'""",
                        (refund["order_id"],),
                    )

            cur.execute(
                "UPDATE gateway_events SET processing_status='processed',processed_at=now() WHERE id=%s",
                (event["id"],),
            )
            return {
                "already_processed": False,
                "refund_id": refund_id,
                "status": verified.status,
                "fully_refunded": fully_refunded,
            }


def get_unresolved_payment_attempt(conn, *, order_id: UUID):
    with conn.cursor() as cur:
        cur.execute(
            """SELECT o.id AS order_id,o.status AS order_status,
                      a.id AS attempt_id,a.provider,a.provider_order_id,
                      a.request_ref,a.amount_toman,a.status AS attempt_status,
                      a.failure_code
               FROM payment_orders o
               JOIN payment_attempts a ON a.order_id=o.id
               WHERE o.id=%s
                 AND a.status IN ('initiated','pending','failed')
                 AND (a.status IN ('initiated','pending') OR COALESCE(a.failure_code,'') NOT IN
                      ('PaymentNotConfigured','ProviderConfirmedFailure'))
               ORDER BY a.created_at DESC,a.id DESC
               LIMIT 1""",
            (order_id,),
        )
        return cur.fetchone()


def record_verified_payment_failure(
    conn, *, order_id: UUID, attempt_id: UUID, provider: str,
    verified, payload_sha256: str,
):
    """Release an ambiguous order only after the provider confirms final failure."""
    import re
    if not isinstance(payload_sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", payload_sha256):
        raise ValueError("payload_sha256 must be a 64-character SHA-256 hex digest")
    if verified.success:
        raise PaymentRejected("successful payment cannot be recorded as a failure")
    if not verified.provider_event_id or not verified.provider_order_id:
        raise PaymentRejected("provider failure verification is incomplete")
    if isinstance(verified.amount_toman, bool) or not isinstance(verified.amount_toman, int) or verified.amount_toman <= 0:
        raise PaymentRejected("provider failure amount is invalid")

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """SELECT o.status,o.amount_toman,a.provider,a.provider_order_id,
                          a.amount_toman AS attempt_amount_toman,a.status AS attempt_status,
                          a.failure_code
                   FROM payment_orders o JOIN payment_attempts a ON a.order_id=o.id
                   WHERE o.id=%s AND a.id=%s FOR UPDATE OF o,a""",
                (order_id,attempt_id),
            )
            row = cur.fetchone()
            if not row or row["provider"] != provider:
                raise LookupError("payment attempt not found")
            if row["provider_order_id"] and row["provider_order_id"] != verified.provider_order_id:
                raise PaymentRejected("provider order reference mismatch")
            if verified.amount_toman != row["amount_toman"] or row["attempt_amount_toman"] != row["amount_toman"]:
                raise PaymentRejected("provider failure amount does not match the order")
            if row["status"] == "paid":
                raise PaymentRejected("a paid order cannot be changed to failed")
            if row["status"] not in {"created", "pending"}:
                raise PaymentRejected("order is not eligible for failure reconciliation")
            if row["attempt_status"] not in {"initiated", "pending", "failed"}:
                raise PaymentRejected("payment attempt is not eligible for reconciliation")
            cur.execute(
                """SELECT order_id,event_type,payload_sha256,processing_status
                   FROM gateway_events WHERE provider=%s AND provider_event_id=%s""",
                (provider,verified.provider_event_id),
            )
            prior = cur.fetchone()
            if prior:
                if (prior["order_id"] != order_id or prior["event_type"] != "payment.failed"
                        or prior["payload_sha256"].strip() != payload_sha256):
                    raise PaymentRejected("provider event ID was reused with different failure data")
                if prior["processing_status"] == "processed":
                    return {"already_processed": True, "order_id": order_id, "status": "failed"}
                raise PaymentRejected("provider failure event requires manual investigation")

            if row["attempt_status"] == "failed" and row["failure_code"] in {
                "PaymentNotConfigured", "ProviderConfirmedFailure"
            }:
                raise PaymentRejected("payment attempt is already in a final state")

            cur.execute(
                """INSERT INTO gateway_events
                   (provider,provider_event_id,order_id,event_type,payload_sha256,processing_status)
                   VALUES (%s,%s,%s,'payment.failed',%s,'received')
                   ON CONFLICT (provider,provider_event_id) DO NOTHING RETURNING id""",
                (provider,verified.provider_event_id,order_id,payload_sha256),
            )
            event = cur.fetchone()
            if not event:
                raise PaymentRejected("provider failure event is already being processed")

            cur.execute(
                """UPDATE payment_attempts
                   SET status='failed',provider_order_id=COALESCE(provider_order_id,%s),
                       failure_code='ProviderConfirmedFailure',
                       failure_message='Provider confirmed payment failure',
                       settled_at=now()
                   WHERE id=%s""",
                (verified.provider_order_id,attempt_id),
            )
            cur.execute(
                """UPDATE payment_orders SET status='created',updated_at=now()
                   WHERE id=%s AND status IN ('created','pending')""",
                (order_id,),
            )
            cur.execute(
                "UPDATE gateway_events SET processing_status='processed',processed_at=now() WHERE id=%s",
                (event["id"],),
            )
            return {"already_processed": False, "order_id": order_id, "status": "failed"}
