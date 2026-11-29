-- Refuse to install the guard over already-invalid financial state. Such
-- balances must be reconciled explicitly before this migration is approved.
DO $$
BEGIN
  IF EXISTS (
    SELECT 1
      FROM wallet_ledger_entries
     GROUP BY user_id,bucket
    HAVING SUM(amount_toman) < 0
  ) THEN
    RAISE EXCEPTION 'wallet migration blocked: an existing wallet bucket has a negative balance';
  END IF;

  IF EXISTS (
    SELECT 1
      FROM wallet_accounts wa
      LEFT JOIN (
        SELECT user_id,SUM(amount_toman) AS cash_balance
          FROM wallet_ledger_entries
         WHERE bucket='cash'
         GROUP BY user_id
      ) cash ON cash.user_id=wa.user_id
      LEFT JOIN (
        SELECT user_id,SUM(amount_toman) AS reserved_cash
          FROM withdrawal_requests
         WHERE status IN ('requested','approved')
         GROUP BY user_id
      ) reserved ON reserved.user_id=wa.user_id
     WHERE COALESCE(cash.cash_balance,0) < COALESCE(reserved.reserved_cash,0)
  ) THEN
    RAISE EXCEPTION 'wallet migration blocked: reserved withdrawals exceed an existing cash balance';
  END IF;

  IF EXISTS (
    SELECT reference_id
      FROM wallet_ledger_entries
     WHERE entry_type='withdrawal_debit'
       AND reference_type='withdrawal'
       AND reference_id IS NOT NULL
     GROUP BY reference_id
    HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION 'wallet migration blocked: duplicate withdrawal settlement ledger references exist';
  END IF;

  IF EXISTS (
    SELECT reference_id,bucket
      FROM wallet_ledger_entries
     WHERE entry_type='purchase_debit'
       AND reference_type='payment_order'
       AND reference_id IS NOT NULL
     GROUP BY reference_id,bucket
    HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION 'wallet migration blocked: duplicate purchase debit ledger references exist';
  END IF;
END;
$$;

-- Enforce wallet solvency inside PostgreSQL, not only in application code.
-- The per-wallet row lock serializes every ledger INSERT for one user, including
-- writes issued outside the Python repository (e.g. an accidentally exposed SQL path).
CREATE OR REPLACE FUNCTION enforce_commerce_wallet_nonnegative()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
  current_balance NUMERIC;
  reserved_cash NUMERIC;
BEGIN
  PERFORM 1
    FROM wallet_accounts
   WHERE user_id = NEW.user_id
   FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'wallet account does not exist';
  END IF;

  IF NEW.amount_toman < 0 THEN
    SELECT COALESCE(SUM(amount_toman), 0)
      INTO current_balance
      FROM wallet_ledger_entries
     WHERE user_id = NEW.user_id
       AND bucket = NEW.bucket;

    IF NEW.bucket = 'gift' THEN
      IF current_balance + NEW.amount_toman < 0 THEN
        RAISE EXCEPTION 'insufficient gift wallet balance';
      END IF;
    ELSE
      SELECT COALESCE(SUM(amount_toman), 0)
        INTO reserved_cash
        FROM withdrawal_requests
       WHERE user_id = NEW.user_id
         AND status IN ('requested', 'approved');

      IF current_balance + NEW.amount_toman < reserved_cash THEN
        RAISE EXCEPTION 'cash debit would consume reserved or unavailable wallet funds';
      END IF;
    END IF;
  END IF;

  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_commerce_wallet_balance_guard ON wallet_ledger_entries;
CREATE TRIGGER trg_commerce_wallet_balance_guard
  BEFORE INSERT ON wallet_ledger_entries
  FOR EACH ROW
  EXECUTE FUNCTION enforce_commerce_wallet_nonnegative();

-- A transaction can be settled at most once even if a caller changes the
-- idempotency key. The reference is the authoritative business identity.
CREATE UNIQUE INDEX IF NOT EXISTS uq_commerce_withdrawal_ledger_reference
  ON wallet_ledger_entries(reference_id)
  WHERE entry_type = 'withdrawal_debit'
    AND reference_type = 'withdrawal'
    AND reference_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_commerce_purchase_ledger_reference_bucket
  ON wallet_ledger_entries(reference_id, bucket)
  WHERE entry_type = 'purchase_debit'
    AND reference_type = 'payment_order'
    AND reference_id IS NOT NULL;
