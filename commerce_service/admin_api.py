"""Superadmin operations for Commerce-owned plans, subscriptions, orders and wallet.

The service verifies the user's Identity claims on every request. All writes and
audit records commit in the Commerce database; SaaS never writes Commerce facts.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from commerce_service.db import get_conn
from commerce_service.identity import current_user
from commerce_service import identity as identity_client
from commerce_service.wallet.wallet_repository import (
    _lock_wallet, get_wallet_balances, list_wallet_ledger, post_ledger_entry,
)

router = APIRouter(prefix="/admin", tags=["commerce-admin"])


def _require(principal: dict, permission: str) -> None:
    roles = principal.get("roles")
    if not isinstance(roles, list) or "superadmin" not in roles:
        raise HTTPException(403, detail="Super Admin role required")
    permissions = principal.get("permissions")
    if not isinstance(permissions, list) or "superadmin.console.access" not in permissions or permission not in permissions:
        raise HTTPException(403, detail="superadmin permission required")
    verified = principal.get("mfa_verified_at")
    if not principal.get("mfa_enabled") or not verified:
        raise HTTPException(403, detail="recent privileged MFA verification required")
    try:
        stamp = datetime.fromisoformat(verified.replace("Z", "+00:00")) if isinstance(verified, str) else verified
        now = datetime.now(timezone.utc)
        if stamp.tzinfo is None:
            raise ValueError()
        age = now - stamp.astimezone(timezone.utc)
        if age > timedelta(minutes=15) or age < timedelta(seconds=-120):
            raise ValueError()
    except (TypeError, ValueError, OverflowError):
        raise HTTPException(403, detail="recent privileged MFA verification required") from None


def _audit(conn, actor_id: UUID, action: str, target_type: str, target_id: object, metadata=None):
    conn.execute(
        """INSERT INTO commerce_admin_audit_logs
           (actor_user_id,action,target_type,target_id,metadata)
           VALUES(%s,%s,%s,%s,%s::jsonb)""",
        (actor_id, action, target_type, str(target_id),
         __import__("json").dumps(metadata or {}, separators=(",", ":"), default=str)),
    )


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlanUpdateBody(StrictBody):
    title: str | None = Field(default=None, min_length=2, max_length=100)
    duration_days: int | None = Field(default=None, ge=1, le=3650, strict=True)
    price_toman: int | None = Field(default=None, ge=0, le=10**12, strict=True)
    active: bool | None = None


class SubscriptionCancelBody(StrictBody):
    reason: str = Field(min_length=3, max_length=500)


class ReconciliationNoteBody(StrictBody):
    note: str = Field(min_length=3, max_length=2000)


class RefundRequestBody(StrictBody):
    amount_toman: int = Field(strict=True, gt=0, le=2**63 - 1)
    reason: str = Field(min_length=3, max_length=300)


class WalletAdjustmentBody(StrictBody):
    bucket: str = Field(pattern="^(cash|gift)$")
    amount_toman: int = Field(strict=True, ge=-(2**63)+1, le=2**63-1)
    reason: str = Field(min_length=3, max_length=500)


class WithdrawalReviewBody(StrictBody):
    decision: str = Field(pattern="^(approved|rejected)$")
    note: str = Field(min_length=3, max_length=500)


@router.get("/plans")
def list_plans(user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "subscriptions.manage")
    rows = conn.execute(
        """SELECT id,code,title,duration_days,price_toman,currency,active,created_at
           FROM plans ORDER BY price_toman,code"""
    ).fetchall()
    return {"plans": rows}


@router.patch("/plans/{plan_id}")
def update_plan(plan_id: UUID, body: PlanUpdateBody, user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "subscriptions.manage")
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if not changes:
        raise HTTPException(422, detail="provide at least one plan field")
    if "title" in changes:
        changes["title"] = changes["title"].strip()
    with conn.transaction():
        before = conn.execute(
            "SELECT title,duration_days,price_toman,active FROM plans WHERE id=%s FOR UPDATE",
            (plan_id,),
        ).fetchone()
        if not before:
            raise HTTPException(404, detail="plan not found")
        columns = sorted(changes)
        assignments = ", ".join(f"{name}=%s" for name in columns)
        row = conn.execute(
            f"""UPDATE plans SET {assignments}
                WHERE id=%s
                RETURNING id,code,title,duration_days,price_toman,currency,active""",
            (*[changes[name] for name in columns], plan_id),
        ).fetchone()
        _audit(conn, user["id"], "commerce.plan.update", "plan", plan_id,
               {"before": before, "after": row})
        return {"plan": row, "note": "Price changes affect new orders only."}


@router.get("/subscriptions")
def list_subscriptions(
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(user, "subscriptions.manage")
    allowed = {"pending", "active", "expired", "cancelled", "refunded"}
    if status is not None and status not in allowed:
        raise HTTPException(422, detail="invalid subscription status")
    where = "WHERE s.status=%s" if status else ""
    params = [status] if status else []
    rows = conn.execute(
        f"""SELECT s.id,s.user_id,s.status,s.starts_at,s.ends_at,s.created_at,
                   p.code AS plan_code,p.title AS plan_title,p.price_toman,s.payment_order_id
            FROM subscriptions s JOIN plans p ON p.id=s.plan_id
            {where} ORDER BY s.created_at DESC,s.id DESC LIMIT %s OFFSET %s""",
        (*params, limit, offset),
    ).fetchall()
    return {"subscriptions": rows}


@router.post("/subscriptions/{subscription_id}/cancel")
def cancel_subscription(
    subscription_id: UUID, body: SubscriptionCancelBody,
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(user, "subscriptions.manage")
    reason = body.reason.strip()
    if len(reason) < 3:
        raise HTTPException(422, detail="reason must contain at least 3 characters")
    with conn.transaction():
        before = conn.execute(
            "SELECT user_id,status,ends_at FROM subscriptions WHERE id=%s FOR UPDATE",
            (subscription_id,),
        ).fetchone()
        if not before:
            raise HTTPException(404, detail="subscription not found")
        if before["status"] not in {"active", "pending"}:
            raise HTTPException(409, detail="only active or pending subscriptions can be cancelled")
        row = conn.execute(
            """UPDATE subscriptions SET status='cancelled'
               WHERE id=%s RETURNING id,user_id,status,ends_at""",
            (subscription_id,),
        ).fetchone()
        _audit(conn, user["id"], "commerce.subscription.cancel", "subscription", subscription_id,
               {"before_status": before["status"], "reason": reason})
        return {"subscription": row}


@router.get("/payments/orders")
def list_payment_orders(
    status: str | None = None, limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(user, "payments.read")
    allowed = {"created", "pending", "paid", "failed", "cancelled", "refunded"}
    if status is not None and status not in allowed:
        raise HTTPException(422, detail="invalid payment status")
    where = "WHERE o.status=%s" if status else ""
    params = [status] if status else []
    rows = conn.execute(
        f"""SELECT o.id,o.user_id,o.status,o.amount_toman,o.currency,o.created_at,o.paid_at,
                   o.expires_at,p.code AS plan_code,p.title AS plan_title,
                   latest.provider,latest.attempt_status,latest.provider_order_id
            FROM payment_orders o LEFT JOIN plans p ON p.id=o.plan_id
            LEFT JOIN LATERAL (
              SELECT a.provider,a.status AS attempt_status,a.provider_order_id
              FROM payment_attempts a WHERE a.order_id=o.id
              ORDER BY a.created_at DESC LIMIT 1
            ) latest ON TRUE
            {where} ORDER BY o.created_at DESC,o.id DESC LIMIT %s OFFSET %s""",
        (*params, limit, offset),
    ).fetchall()
    return {"orders": rows}


@router.post("/payments/orders/{order_id}/reconcile")
def reconcile_payment_order(
    order_id: UUID,
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    """Resolve an ambiguous payment only from a fresh provider server-to-server query."""
    _require(user, "payments.read")
    import hashlib
    import json
    from commerce_service.payments.domain import PaymentNotConfigured, PaymentRejected
    from commerce_service.payments.gateways import get_gateway
    from commerce_service.payments.repository import (
        get_unresolved_payment_attempt, record_verified_payment_failure,
        settle_verified_payment,
    )
    order = conn.execute(
        "SELECT id,status FROM payment_orders WHERE id=%s", (order_id,),
    ).fetchone()
    if not order:
        raise HTTPException(404, detail="payment order not found")
    if order["status"] == "paid":
        return {"order_id": order_id, "status": "paid", "already_processed": True}
    attempt = get_unresolved_payment_attempt(conn, order_id=order_id)
    if not attempt:
        raise HTTPException(409, detail="no unresolved provider attempt is available for reconciliation")
    gateway = get_gateway(attempt["provider"])
    try:
        verified = gateway.reconcile_payment(
            provider_order_id=attempt["provider_order_id"],
            idempotency_key=f"commerce-payment-attempt:{attempt['attempt_id']}",
        )
        canonical = {
            "provider_event_id": verified.provider_event_id,
            "provider_order_id": verified.provider_order_id,
            "amount_toman": verified.amount_toman,
            "success": verified.success,
            "reference": verified.reference,
        }
        digest = hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        if verified.success:
            result = settle_verified_payment(
                conn, order_id=order_id, attempt_id=attempt["attempt_id"],
                provider=attempt["provider"], verified=verified, payload_sha256=digest,
            )
        else:
            result = record_verified_payment_failure(
                conn, order_id=order_id, attempt_id=attempt["attempt_id"],
                provider=attempt["provider"], verified=verified, payload_sha256=digest,
            )
    except PaymentNotConfigured as exc:
        raise HTTPException(503, detail=str(exc)) from None
    except PaymentRejected as exc:
        raise HTTPException(409, detail="provider payment reconciliation was rejected") from exc
    except (LookupError, ValueError) as exc:
        raise HTTPException(409, detail=str(exc)) from None
    except Exception as exc:
        raise HTTPException(
            502, detail="provider reconciliation is unavailable; payment remains unresolved",
        ) from exc

    _audit(conn, user["id"], "commerce.payment.reconcile", "payment_order", order_id,
           {"status": "paid" if verified.success else "provider_failed",
            "already_processed": result["already_processed"]})
    return result


@router.post("/payments/orders/{order_id}/reconciliation-notes", status_code=201)
def add_reconciliation_note(
    order_id: UUID, body: ReconciliationNoteBody,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=120),
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(user, "payments.read")
    note = body.note.strip()
    if len(note) < 3:
        raise HTTPException(422, detail="note must contain at least 3 characters")
    with conn.transaction():
        order = conn.execute(
            "SELECT status FROM payment_orders WHERE id=%s FOR UPDATE",
            (order_id,),
        ).fetchone()
        if not order:
            raise HTTPException(404, detail="payment order not found")
        row = conn.execute(
            """INSERT INTO payment_reconciliation_notes
               (order_id,actor_user_id,observed_status,note,idempotency_key)
               VALUES(%s,%s,%s,%s,%s)
               ON CONFLICT(idempotency_key) DO NOTHING
               RETURNING id,order_id,actor_user_id,observed_status,note,created_at""",
            (order_id, user["id"], order["status"], note, idempotency_key),
        ).fetchone()
        if row is None:
            row = conn.execute(
                """SELECT id,order_id,actor_user_id,observed_status,note,created_at
                   FROM payment_reconciliation_notes WHERE idempotency_key=%s""",
                (idempotency_key,),
            ).fetchone()
            if (row["order_id"] != order_id or row["actor_user_id"] != user["id"]
                    or row["note"] != note):
                raise HTTPException(409, detail="idempotency key was reused with different reconciliation data")
            return {"note": row, "already_processed": True}
        _audit(conn, user["id"], "commerce.payment.reconciliation_note", "payment_order", order_id,
               {"note_id": row["id"], "observed_status": order["status"]})
        return {"note": row, "already_processed": False}


@router.post("/payments/orders/{order_id}/refunds", status_code=202)
def request_payment_refund(
    order_id: UUID,
    body: RefundRequestBody,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=120),
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    """Submit an idempotent provider refund; acceptance is not treated as settlement."""
    _require(user, "payments.read")
    from commerce_service.payments.domain import PaymentNotConfigured
    from commerce_service.payments.gateways import get_gateway
    from commerce_service.payments.repository import (
        create_refund_request, mark_refund_submitted,
    )
    try:
        # Commit the refund request and its audit record before the provider
        # network call. A timeout must not erase evidence that an operator
        # initiated the refund.
        with conn.transaction():
            refund = create_refund_request(
                conn, order_id=order_id, requested_by=user["id"],
                amount_toman=body.amount_toman, idempotency_key=idempotency_key,
                reason=body.reason,
            )
            if not refund["already_processed"]:
                _audit(conn, user["id"], "commerce.payment.refund.request",
                       "payment_refund", refund["id"],
                       {"order_id": order_id, "amount_toman": refund["amount_toman"]})
    except LookupError as exc:
        raise HTTPException(404, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(409, detail=str(exc)) from None

    if refund["status"] in {"pending", "succeeded", "failed", "cancelled"}:
        return {"refund": refund, "already_processed": True}

    gateway = get_gateway(refund["provider"])
    if not getattr(gateway, "configured", False):
        raise HTTPException(503, detail="provider refund adapter is not configured; refund remains safely queued")
    try:
        # The same key is reused after an unknown network outcome. The provider
        # adapter contract must map it to its own idempotency mechanism.
        provider_refund_id = gateway.refund(
            provider_order_id=refund["provider_order_id"],
            amount_toman=refund["amount_toman"],
            idempotency_key=refund["idempotency_key"],
        )
        submitted = mark_refund_submitted(
            conn, refund_id=refund["id"], provider_refund_id=provider_refund_id,
        )
    except PaymentNotConfigured as exc:
        raise HTTPException(503, detail=str(exc)) from None
    except Exception as exc:
        # A timeout is an unknown outcome, not a failed refund. Keep the
        # requested record so an idempotent retry can safely query/submit it.
        raise HTTPException(502, detail="provider refund outcome is unknown; reconcile before retrying") from exc

    return {"refund": {**refund, **submitted, "provider_refund_id": provider_refund_id},
            "already_processed": False}


@router.post("/payments/refunds/{refund_id}/reconcile")
def reconcile_payment_refund(
    refund_id: UUID,
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    """Query the provider directly; caller-supplied status is never accepted."""
    _require(user, "payments.read")
    import hashlib
    import json
    from commerce_service.payments.domain import PaymentNotConfigured, PaymentRejected
    from commerce_service.payments.gateways import get_gateway
    from commerce_service.payments.repository import (
        get_refund_for_reconciliation, record_verified_refund,
    )
    refund = get_refund_for_reconciliation(conn, refund_id=refund_id)
    if not refund:
        raise HTTPException(404, detail="refund not found")
    if refund["status"] in {"succeeded", "failed", "cancelled"}:
        return {"refund_id": refund_id, "status": refund["status"], "already_processed": True}
    if not refund["provider_refund_id"]:
        raise HTTPException(409, detail="refund has not been submitted to the provider")
    gateway = get_gateway(refund["provider"])
    try:
        verified = gateway.verify_refund(
            provider_order_id=refund["provider_order_id"],
            provider_refund_id=refund["provider_refund_id"],
        )
        canonical = {
            "provider_event_id": verified.provider_event_id,
            "provider_refund_id": verified.provider_refund_id,
            "amount_toman": verified.amount_toman,
            "status": verified.status,
        }
        digest = hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        result = record_verified_refund(
            conn, refund_id=refund_id, verified=verified, payload_sha256=digest,
        )
    except PaymentNotConfigured as exc:
        raise HTTPException(503, detail=str(exc)) from None
    except PaymentRejected as exc:
        raise HTTPException(409, detail="provider refund verification was rejected") from exc
    except (ValueError, LookupError) as exc:
        raise HTTPException(409, detail=str(exc)) from None
    except Exception as exc:
        raise HTTPException(
            502, detail="provider refund reconciliation is unavailable; refund remains pending",
        ) from exc
    _audit(conn, user["id"], "commerce.payment.refund.reconcile", "payment_refund",
           refund_id, {"status": result["status"], "already_processed": result["already_processed"]})
    return result


@router.get("/payments/orders/{order_id}/refunds")
def list_payment_refunds(
    order_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    _require(user, "payments.read")
    rows = conn.execute(
        """SELECT id,order_id,payment_attempt_id,amount_toman,status,
                  provider_refund_id,reason,requested_by,created_at,updated_at,completed_at
           FROM payment_refunds WHERE order_id=%s
           ORDER BY created_at DESC,id DESC LIMIT %s""",
        (order_id, limit),
    ).fetchall()
    return {"refunds": rows}


@router.get("/payments/orders/{order_id}/reconciliation-notes")
def list_reconciliation_notes(
    order_id: UUID, limit: int = Query(default=50, ge=1, le=100),
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(user, "payments.read")
    rows = conn.execute(
        """SELECT id,order_id,actor_user_id,observed_status,note,created_at
           FROM payment_reconciliation_notes
           WHERE order_id=%s ORDER BY created_at DESC,id DESC LIMIT %s""",
        (order_id, limit),
    ).fetchall()
    return {"notes": rows}


def _ensure_wallet_customer(conn, user_id: UUID) -> None:
    """Synchronize one minimal Identity projection before reading or adjusting Wallet."""
    try:
        user = identity_client.get_identity_user_projection(user_id)
    except identity_client.IdentityUnavailable:
        raise HTTPException(503, detail="Identity service is temporarily unavailable") from None
    if user is None:
        raise HTTPException(404, detail="user not found in Identity")
    with conn.transaction():
        conn.execute(
            """INSERT INTO users(id,status,phone_e164,phone_verified_at,created_at,updated_at)
               VALUES(%s,%s,%s,%s,%s,%s)
               ON CONFLICT(id) DO UPDATE SET
                 status=EXCLUDED.status,
                 phone_e164=EXCLUDED.phone_e164,
                 phone_verified_at=EXCLUDED.phone_verified_at,
                 updated_at=EXCLUDED.updated_at""",
            (
                user["id"],user["status"],user["phone_e164"],
                user["phone_verified_at"],user["created_at"],user["updated_at"],
            ),
        )
        conn.execute(
            "INSERT INTO wallet_accounts(user_id) VALUES(%s) ON CONFLICT DO NOTHING",
            (user_id,),
        )


def _wallet_payload(conn, user_id: UUID):
    balances = get_wallet_balances(conn, user_id)
    ledger = list_wallet_ledger(conn, user_id, limit=100)
    withdrawals = conn.execute(
        """SELECT status,count(*)::bigint AS total FROM withdrawal_requests
           WHERE user_id=%s GROUP BY status""",
        (user_id,),
    ).fetchall()
    return {
        "balances": {
            "cash_toman": balances.cash_toman,
            "gift_toman": balances.gift_toman,
            "total_toman": balances.total_toman,
            "reserved_cash_toman": balances.reserved_cash_toman,
            "withdrawable_toman": balances.withdrawable_toman,
        },
        "ledger": ledger,
        "withdrawals_by_status": withdrawals,
    }


@router.get("/users/{user_id}/wallet")
def admin_user_wallet(user_id: UUID, user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "wallet.read")
    _ensure_wallet_customer(conn, user_id)
    return _wallet_payload(conn, user_id)


@router.post("/users/{user_id}/wallet/adjustments", status_code=201)
def admin_wallet_adjustment(
    user_id: UUID, body: WalletAdjustmentBody,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=120),
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(user, "wallet.adjust")
    _ensure_wallet_customer(conn, user_id)
    if body.amount_toman == 0:
        raise HTTPException(422, detail="amount_toman must be non-zero")
    reason = body.reason.strip()
    if len(reason) < 3:
        raise HTTPException(422, detail="reason must contain at least 3 characters")
    with conn.transaction():
        target = conn.execute(
            "SELECT status FROM users WHERE id=%s FOR UPDATE",
            (user_id,),
        ).fetchone()
        if not target:
            raise HTTPException(404, detail="user not found")
        _lock_wallet(conn, user_id)
        entry_type = "admin_credit" if body.amount_toman > 0 else "admin_debit"
        existing = conn.execute(
            """SELECT id,user_id,bucket,entry_type,amount_toman,reference_type,
                      reference_id,description FROM wallet_ledger_entries
               WHERE idempotency_key=%s FOR UPDATE""",
            (idempotency_key,),
        ).fetchone()
        if existing:
            expected = (user_id, body.bucket, entry_type, body.amount_toman,
                        "admin_adjustment", None, reason)
            actual = tuple(existing[key] for key in (
                "user_id","bucket","entry_type","amount_toman",
                "reference_type","reference_id","description"))
            if actual != expected:
                raise HTTPException(409, detail="idempotency key was reused with different adjustment data")
            return {"entry": existing, "already_processed": True}

        current = conn.execute(
            """SELECT COALESCE(sum(amount_toman),0)::bigint AS balance
               FROM wallet_ledger_entries WHERE user_id=%s AND bucket=%s""",
            (user_id, body.bucket),
        ).fetchone()["balance"]
        amount = body.amount_toman
        if current + amount < 0:
            raise HTTPException(409, detail="adjustment cannot make wallet bucket negative")
        if body.bucket == "cash" and amount < 0:
            balances = get_wallet_balances(conn, user_id)
            if -amount > balances.withdrawable_toman:
                raise HTTPException(409, detail="adjustment cannot consume cash reserved for withdrawal")
        entry = post_ledger_entry(
            conn, user_id=user_id, bucket=body.bucket, entry_type=entry_type,
            amount_toman=amount, idempotency_key=idempotency_key,
            reference_type="admin_adjustment", description=reason,
        )
        _audit(conn, user["id"], "commerce.wallet.adjust", "user", user_id,
               {"ledger_entry_id": entry["id"], "bucket": body.bucket,
                "amount_toman": amount, "reason": reason})
        return {"entry": entry, "already_processed": False}


@router.get("/withdrawals")
def admin_withdrawals(
    status: str | None = None, limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(user, "withdrawals.review")
    allowed = {"requested", "approved", "rejected", "paid", "cancelled"}
    if status is not None and status not in allowed:
        raise HTTPException(422, detail="invalid withdrawal status")
    where = "WHERE w.status=%s" if status else ""
    params = [status] if status else []
    rows = conn.execute(
        f"""SELECT w.id,w.user_id,w.amount_toman,w.status,w.requested_at,w.reviewed_at,
                   w.reviewed_by,w.paid_at,w.review_note,w.bank_account_id
            FROM withdrawal_requests w {where}
            ORDER BY w.requested_at DESC,w.id DESC LIMIT %s OFFSET %s""",
        (*params, limit, offset),
    ).fetchall()
    return {"withdrawals": rows}


@router.post("/withdrawals/{withdrawal_id}/review")
def review_withdrawal(
    withdrawal_id: UUID, body: WithdrawalReviewBody,
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(user, "withdrawals.review")
    note = body.note.strip()
    if len(note) < 3:
        raise HTTPException(422, detail="review note must contain at least 3 characters")
    with conn.transaction():
        # Match the wallet repository lock order (wallet account, then
        # withdrawal row) so review cannot deadlock against cancellation or
        # payout settlement.
        owner = conn.execute(
            "SELECT user_id FROM withdrawal_requests WHERE id=%s",
            (withdrawal_id,),
        ).fetchone()
        if not owner:
            raise HTTPException(404, detail="withdrawal not found")
        _lock_wallet(conn, owner["user_id"])
        before = conn.execute(
            "SELECT user_id,status,amount_toman FROM withdrawal_requests WHERE id=%s FOR UPDATE",
            (withdrawal_id,),
        ).fetchone()
        if not before:
            raise HTTPException(404, detail="withdrawal not found")
        if before["status"] != "requested":
            raise HTTPException(409, detail="only requested withdrawals can be reviewed")
        row = conn.execute(
            """UPDATE withdrawal_requests SET status=%s,reviewed_at=now(),
               reviewed_by=%s,review_note=%s WHERE id=%s
               RETURNING id,user_id,amount_toman,status,reviewed_at,reviewed_by,review_note""",
            (body.decision, user["id"], note, withdrawal_id),
        ).fetchone()
        _audit(conn, user["id"], "commerce.withdrawal.review", "withdrawal", withdrawal_id,
               {"before_status": before["status"], "decision": body.decision,
                "amount_toman": before["amount_toman"], "note": note})
        return {"withdrawal": row}


@router.get("/referrals")
def admin_referrals(
    status: str | None = None, limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(user, "users.read")
    allowed = {"pending", "qualified", "rewarded", "rejected"}
    if status is not None and status not in allowed:
        raise HTTPException(422, detail="invalid referral status")
    where = "WHERE r.status=%s" if status else ""
    params = [status] if status else []
    rows = conn.execute(
        f"""SELECT r.id,r.status,r.created_at,r.qualified_at,
                   r.inviter_user_id,r.referred_user_id,
                   reward.amount_toman AS reward_toman,reward.ledger_entry_id,reward.sms_status
            FROM referrals r LEFT JOIN referral_rewards reward ON reward.referral_id=r.id
            {where} ORDER BY r.created_at DESC,r.id DESC LIMIT %s OFFSET %s""",
        (*params, limit, offset),
    ).fetchall()
    return {"referrals": rows}


@router.get("/commerce-audit-logs")
def commerce_audit_logs(
    actor_id: UUID | None = None,
    action: str | None = Query(default=None, max_length=100),
    target_type: str | None = Query(default=None, max_length=60),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    user=Depends(current_user), conn=Depends(get_conn),
):
    _require(user, "audit.read")
    clauses, params = [], []
    if actor_id is not None:
        clauses.append("actor_user_id=%s")
        params.append(actor_id)
    if action:
        clauses.append("action=%s")
        params.append(action)
    if target_type:
        clauses.append("target_type=%s")
        params.append(target_type)
    where = "WHERE " + " AND ".join(clauses) if clauses else ""
    rows = conn.execute(
        f"""SELECT id,actor_user_id,action,target_type,target_id,metadata,created_at
            FROM commerce_admin_audit_logs {where}
            ORDER BY created_at DESC,id DESC LIMIT %s OFFSET %s""",
        (*params, limit, offset),
    ).fetchall()
    return {"logs": rows, "limit": limit, "offset": offset}
