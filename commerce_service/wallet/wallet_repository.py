"""Wallet persistence and withdrawal reservation rules.

All money is integer Toman. Every mutation targets the dedicated Commerce database.
"""
from __future__ import annotations
from uuid import UUID
from commerce_service.domain.wallet import WalletBalances, validate_withdrawal


def _lock_wallet(conn, user_id: UUID):
    with conn.cursor() as cur:
        # Global lock order: user row first, wallet row second. Payment
        # settlement already locks the user before the wallet; withdrawals
        # must follow the same order before their user foreign-key checks.
        cur.execute("SELECT id FROM users WHERE id=%s FOR UPDATE", (user_id,))
        if cur.fetchone() is None:
            raise LookupError("wallet owner not found")
        cur.execute(
            "INSERT INTO wallet_accounts(user_id) VALUES (%s) ON CONFLICT DO NOTHING",
            (user_id,),
        )
        cur.execute("SELECT user_id FROM wallet_accounts WHERE user_id=%s FOR UPDATE", (user_id,))
        if cur.fetchone() is None:
            raise LookupError("wallet account not found")


def get_wallet_balances(conn, user_id: UUID):
    # One SQL statement gives a single MVCC snapshot. Separate aggregate and
    # counter queries could otherwise observe different commits during a
    # concurrent purchase/withdrawal and report a false integrity alarm.
    with conn.cursor() as cur:
        cur.execute(
            """SELECT
                 COALESCE((
                   SELECT SUM(amount_toman) FROM wallet_ledger_entries
                    WHERE user_id=%s AND bucket='cash'
                 ),0)::bigint AS cash,
                 COALESCE((
                   SELECT SUM(amount_toman) FROM wallet_ledger_entries
                    WHERE user_id=%s AND bucket='gift'
                 ),0)::bigint AS gift,
                 COALESCE((
                   SELECT SUM(amount_toman) FROM withdrawal_requests
                    WHERE user_id=%s AND status IN ('requested','approved')
                 ),0)::bigint AS reserved,
                 (SELECT cash_balance_toman FROM wallet_accounts WHERE user_id=%s)
                   AS counter_cash,
                 (SELECT gift_balance_toman FROM wallet_accounts WHERE user_id=%s)
                   AS counter_gift,
                 (SELECT reserved_cash_toman FROM wallet_accounts WHERE user_id=%s)
                   AS counter_reserved""",
            (user_id,user_id,user_id,user_id,user_id,user_id),
        )
        row = cur.fetchone()

    if row["counter_cash"] is not None and (
        row["counter_cash"] != row["cash"]
        or row["counter_gift"] != row["gift"]
        or row["counter_reserved"] != row["reserved"]
    ):
        raise RuntimeError(
            "wallet balance counters diverged from the immutable ledger/reservations; "
            "halt financial writes and reconcile before continuing"
        )
    return WalletBalances(row["cash"], row["gift"], row["reserved"])


def list_wallet_ledger(conn, user_id: UUID, *, limit: int = 50):
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    with conn.cursor() as cur:
        cur.execute(
            """SELECT id,bucket,entry_type,amount_toman,reference_type,reference_id,
                      description,created_at
               FROM wallet_ledger_entries WHERE user_id=%s
               ORDER BY created_at DESC,id DESC LIMIT %s""", (user_id,limit)
        )
        return cur.fetchall()


def _validate_ledger_entry(*, bucket: str, entry_type: str, amount_toman: int,
                           idempotency_key: str) -> None:
    """Enforce the ledger's accounting semantics before touching PostgreSQL."""
    if bucket not in {"cash", "gift"}:
        raise ValueError("invalid wallet bucket")
    if entry_type not in {"topup","referral_reward","purchase_debit","withdrawal_debit",
                          "refund","admin_credit","admin_debit","reversal"}:
        raise ValueError("invalid ledger entry type")
    if isinstance(amount_toman, bool) or not isinstance(amount_toman, int) or amount_toman == 0:
        raise ValueError("ledger amount must be a non-zero integer Toman")

    positive_types = {"topup", "referral_reward", "refund", "admin_credit"}
    negative_types = {"purchase_debit", "withdrawal_debit", "admin_debit"}
    if entry_type in positive_types and amount_toman < 0:
        raise ValueError(f"{entry_type} ledger entries must be positive")
    if entry_type in negative_types and amount_toman > 0:
        raise ValueError(f"{entry_type} ledger entries must be negative")
    if entry_type == "referral_reward" and bucket != "gift":
        raise ValueError("referral rewards must be credited to the gift bucket")
    if entry_type in {"topup", "withdrawal_debit"} and bucket != "cash":
        raise ValueError(f"{entry_type} ledger entries must use the cash bucket")
    if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 120:
        raise ValueError("valid idempotency key is required")


def post_ledger_entry(conn, *, user_id: UUID, bucket: str, entry_type: str,
                      amount_toman: int, idempotency_key: str,
                      reference_type: str | None = None, reference_id: UUID | None = None,
                      description: str | None = None):
    _validate_ledger_entry(
        bucket=bucket, entry_type=entry_type, amount_toman=amount_toman,
        idempotency_key=idempotency_key,
    )
    with conn.transaction():
        with conn.cursor() as cur:
            # Serialize reuse of a key before the ledger INSERT/BEFORE trigger. An
            # exact replay must return its original row even when the wallet has
            # since spent the credited funds.
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 20261129))",
                (idempotency_key,),
            )
            cur.execute(
                """SELECT id,user_id,bucket,entry_type,amount_toman,reference_type,
                          reference_id,description
                   FROM wallet_ledger_entries WHERE idempotency_key=%s FOR UPDATE""",
                (idempotency_key,),
            )
            existing = cur.fetchone()
            if existing:
                expected = (
                    user_id,bucket,entry_type,amount_toman,
                    reference_type,reference_id,description,
                )
                actual = tuple(existing[key] for key in (
                    "user_id","bucket","entry_type","amount_toman",
                    "reference_type","reference_id","description",
                ))
                if actual != expected:
                    raise ValueError("idempotency key was reused with different ledger data")
                return existing

            cur.execute(
                """INSERT INTO wallet_ledger_entries
                   (user_id,bucket,entry_type,amount_toman,reference_type,reference_id,
                    idempotency_key,description)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                   RETURNING id,user_id,bucket,entry_type,amount_toman,reference_type,
                             reference_id,description""",
                (user_id,bucket,entry_type,amount_toman,reference_type,reference_id,
                 idempotency_key,description),
            )
            return cur.fetchone()


def request_withdrawal(conn, *, user_id: UUID, amount_toman: int,
                       bank_account_id: UUID, idempotency_key: str):
    if isinstance(amount_toman, bool) or not isinstance(amount_toman, int):
        raise TypeError("withdrawal amount must be integer Toman")
    if not idempotency_key or len(idempotency_key) > 120:
        raise ValueError("valid idempotency key is required")
    with conn.transaction():
        _lock_wallet(conn, user_id)
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id,user_id,amount_toman,bank_account_id,status
                   FROM withdrawal_requests WHERE idempotency_key=%s FOR UPDATE""",
                (idempotency_key,),
            )
            existing=cur.fetchone()
            if existing:
                if (existing["user_id"] != user_id or existing["amount_toman"] != amount_toman
                        or existing["bank_account_id"] != bank_account_id):
                    raise ValueError("idempotency key was reused with different withdrawal data")
                return existing
        balances = get_wallet_balances(conn, user_id)
        validate_withdrawal(balances, amount_toman)
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id FROM wallet_bank_accounts
                   WHERE id=%s AND user_id=%s AND verification_status='verified'""",
                (bank_account_id,user_id),
            )
            if not cur.fetchone():
                raise PermissionError("a verified bank account is required")
            cur.execute(
                """INSERT INTO withdrawal_requests
                   (user_id,amount_toman,status,bank_account_token,bank_account_id,idempotency_key)
                   VALUES (%s,%s,'requested',%s,%s,%s)
                   RETURNING id,user_id,amount_toman,status,requested_at""",
                (user_id,amount_toman,"vault-reference:"+str(bank_account_id),
                 bank_account_id,idempotency_key),
            )
            return cur.fetchone()


def cancel_withdrawal(conn, *, user_id: UUID, withdrawal_id: UUID):
    with conn.transaction():
        _lock_wallet(conn,user_id)
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE withdrawal_requests SET status='cancelled'
                   WHERE id=%s AND user_id=%s AND status='requested'
                   RETURNING id,status""", (withdrawal_id,user_id)
            )
            return cur.fetchone()


def settle_withdrawal(conn, *, withdrawal_id: UUID, reviewer_id: UUID, idempotency_key: str):
    """Record the cash debit only after an approved payout is confirmed paid."""
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM withdrawal_requests WHERE id=%s", (withdrawal_id,))
            owner = cur.fetchone()
            if not owner:
                raise LookupError("withdrawal request not found")
            _lock_wallet(conn,owner["user_id"])
            cur.execute(
                """SELECT user_id,amount_toman,status FROM withdrawal_requests
                   WHERE id=%s FOR UPDATE""", (withdrawal_id,)
            )
            request = cur.fetchone()
            if not request:
                raise LookupError("withdrawal request not found")
            if request["status"] == "paid":
                settled = cur.execute(
                    """SELECT user_id,bucket,entry_type,amount_toman,reference_type,
                              reference_id,description
                       FROM wallet_ledger_entries
                       WHERE reference_type='withdrawal' AND reference_id=%s
                         AND entry_type='withdrawal_debit'""",
                    (withdrawal_id,),
                ).fetchone()
                if not settled:
                    raise RuntimeError(
                        "withdrawal is marked paid but its immutable ledger debit is missing"
                    )
                expected = (
                    request["user_id"], "cash", "withdrawal_debit",
                    -request["amount_toman"], "withdrawal", withdrawal_id,
                    "Confirmed bank withdrawal",
                )
                actual = tuple(settled[key] for key in (
                    "user_id","bucket","entry_type","amount_toman",
                    "reference_type","reference_id","description",
                ))
                if actual != expected:
                    raise RuntimeError(
                        "paid withdrawal ledger entry does not match its withdrawal record"
                    )
                return {
                    "withdrawal_id": withdrawal_id,
                    "status": "paid",
                    "already_processed": True,
                }
            if request["status"] != "approved":
                raise ValueError("only approved withdrawals can be settled")
            post_ledger_entry(
                conn,user_id=request["user_id"],bucket="cash",entry_type="withdrawal_debit",
                amount_toman=-request["amount_toman"],idempotency_key=idempotency_key,
                reference_type="withdrawal",reference_id=withdrawal_id,
                description="Confirmed bank withdrawal",
            )
            cur.execute(
                """UPDATE withdrawal_requests SET status='paid',paid_at=now(),
                   reviewed_at=COALESCE(reviewed_at,now()),reviewed_by=%s
                   WHERE id=%s AND status='approved'""", (reviewer_id,withdrawal_id)
            )
            return {
                "withdrawal_id":withdrawal_id,
                "status":"paid",
                "already_processed":False,
            }
