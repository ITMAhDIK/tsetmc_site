-- Pre-existing withdrawal rows can predate the wallet-account projection.
-- Materialize their zeroed account rows before checking and backfilling balances.
INSERT INTO wallet_accounts(user_id)
SELECT DISTINCT user_id FROM withdrawal_requests
WHERE true
ON CONFLICT (user_id) DO NOTHING;

-- Refuse to install the guard over already-invalid financial state. Such
-- balances must be reconciled explicitly before this migration is approved.
DO $wallet_preflight$
BEGIN
  IF EXISTS (
    SELECT 1 FROM wallet_ledger_entries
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
          FROM wallet_ledger_entries WHERE bucket='cash' GROUP BY user_id
      ) cash ON cash.user_id=wa.user_id
      LEFT JOIN (
        SELECT user_id,SUM(amount_toman) AS reserved_cash
          FROM withdrawal_requests WHERE status IN ('requested','approved') GROUP BY user_id
      ) reserved ON reserved.user_id=wa.user_id
     WHERE COALESCE(cash.cash_balance,0) < COALESCE(reserved.reserved_cash,0)
  ) THEN
    RAISE EXCEPTION 'wallet migration blocked: reserved withdrawals exceed an existing cash balance';
  END IF;

  IF EXISTS (
    SELECT reference_id FROM wallet_ledger_entries
     WHERE entry_type='withdrawal_debit' AND reference_type='withdrawal'
       AND reference_id IS NOT NULL
     GROUP BY reference_id HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION 'wallet migration blocked: duplicate withdrawal settlement ledger references exist';
  END IF;

  IF EXISTS (
    SELECT reference_id,bucket FROM wallet_ledger_entries
     WHERE entry_type='purchase_debit' AND reference_type='payment_order'
       AND reference_id IS NOT NULL
     GROUP BY reference_id,bucket HAVING count(*) > 1
  ) THEN
    RAISE EXCEPTION 'wallet migration blocked: duplicate purchase debit ledger references exist';
  END IF;
END;
$wallet_preflight$;

-- Maintain atomic per-wallet counters. A BEFORE trigger locks and validates
-- the current row; an AFTER trigger changes counters only for an INSERT that
-- actually happened (unlike BEFORE-trigger side effects with ON CONFLICT DO NOTHING).
ALTER TABLE wallet_accounts
  ADD COLUMN IF NOT EXISTS cash_balance_toman BIGINT NOT NULL DEFAULT 0;
ALTER TABLE wallet_accounts
  ADD COLUMN IF NOT EXISTS gift_balance_toman BIGINT NOT NULL DEFAULT 0;
ALTER TABLE wallet_accounts
  ADD COLUMN IF NOT EXISTS reserved_cash_toman BIGINT NOT NULL DEFAULT 0;

UPDATE wallet_accounts wa
   SET cash_balance_toman = COALESCE((
         SELECT SUM(amount_toman) FROM wallet_ledger_entries
          WHERE user_id=wa.user_id AND bucket='cash'
       ),0),
       gift_balance_toman = COALESCE((
         SELECT SUM(amount_toman) FROM wallet_ledger_entries
          WHERE user_id=wa.user_id AND bucket='gift'
       ),0),
       reserved_cash_toman = COALESCE((
         SELECT SUM(amount_toman) FROM withdrawal_requests
          WHERE user_id=wa.user_id AND status IN ('requested','approved')
       ),0);

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_wallet_cash_balance_nonnegative'
                 AND conrelid='public.wallet_accounts'::regclass) THEN
    ALTER TABLE wallet_accounts ADD CONSTRAINT ck_wallet_cash_balance_nonnegative
      CHECK (cash_balance_toman >= 0);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_wallet_gift_balance_nonnegative'
                 AND conrelid='public.wallet_accounts'::regclass) THEN
    ALTER TABLE wallet_accounts ADD CONSTRAINT ck_wallet_gift_balance_nonnegative
      CHECK (gift_balance_toman >= 0);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_wallet_reserved_cash_nonnegative'
                 AND conrelid='public.wallet_accounts'::regclass) THEN
    ALTER TABLE wallet_accounts ADD CONSTRAINT ck_wallet_reserved_cash_nonnegative
      CHECK (reserved_cash_toman >= 0);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='ck_wallet_cash_covers_reservations'
                 AND conrelid='public.wallet_accounts'::regclass) THEN
    ALTER TABLE wallet_accounts ADD CONSTRAINT ck_wallet_cash_covers_reservations
      CHECK (cash_balance_toman >= reserved_cash_toman);
  END IF;
END;
$$;

CREATE OR REPLACE FUNCTION guard_commerce_wallet_ledger_insert()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $wallet_guard$
DECLARE
  cash_balance BIGINT;
  gift_balance BIGINT;
  reserved_cash BIGINT;
BEGIN
  SELECT cash_balance_toman,gift_balance_toman,reserved_cash_toman
    INTO cash_balance,gift_balance,reserved_cash
    FROM wallet_accounts
   WHERE user_id=NEW.user_id
   FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'wallet account does not exist';
  END IF;

  IF NEW.amount_toman < 0 AND NEW.bucket='gift'
     AND gift_balance::numeric + NEW.amount_toman::numeric < 0 THEN
    RAISE EXCEPTION 'insufficient gift wallet balance';
  END IF;
  IF NEW.amount_toman < 0 AND NEW.bucket='cash'
     AND cash_balance::numeric + NEW.amount_toman::numeric < reserved_cash::numeric THEN
    RAISE EXCEPTION 'cash debit would consume reserved or unavailable wallet funds';
  END IF;
  RETURN NEW;
END;
$wallet_guard$;

CREATE OR REPLACE FUNCTION apply_commerce_wallet_ledger_insert()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $wallet$
BEGIN
  UPDATE wallet_accounts
     SET cash_balance_toman = cash_balance_toman
           + CASE WHEN NEW.bucket='cash' THEN NEW.amount_toman ELSE 0 END,
         gift_balance_toman = gift_balance_toman
           + CASE WHEN NEW.bucket='gift' THEN NEW.amount_toman ELSE 0 END
   WHERE user_id=NEW.user_id;
  RETURN NEW;
END;
$wallet$;

DROP TRIGGER IF EXISTS trg_commerce_wallet_balance_guard ON wallet_ledger_entries;
DROP TRIGGER IF EXISTS trg_commerce_wallet_ledger_guard ON wallet_ledger_entries;
DROP TRIGGER IF EXISTS trg_commerce_wallet_ledger_balance ON wallet_ledger_entries;
CREATE TRIGGER trg_commerce_wallet_ledger_guard
  BEFORE INSERT ON wallet_ledger_entries
  FOR EACH ROW EXECUTE FUNCTION guard_commerce_wallet_ledger_insert();
CREATE TRIGGER trg_commerce_wallet_ledger_balance
  AFTER INSERT ON wallet_ledger_entries
  FOR EACH ROW EXECUTE FUNCTION apply_commerce_wallet_ledger_insert();

-- Withdrawal reservations are part of the same serialized wallet row. The
-- database, not the request handler, prevents concurrent over-reservation.
CREATE OR REPLACE FUNCTION guard_commerce_withdrawal_reservation()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $wallet_guard$
DECLARE
  cash_balance BIGINT;
  reserved_cash BIGINT;
  old_reserved BIGINT := 0;
  new_reserved BIGINT := 0;
  target_user UUID;
BEGIN
  IF TG_OP='UPDATE' AND NEW.user_id <> OLD.user_id THEN
    RAISE EXCEPTION 'withdrawal ownership is immutable';
  END IF;
  target_user := CASE WHEN TG_OP='DELETE' THEN OLD.user_id ELSE NEW.user_id END;

  -- Withdrawal rows may be inserted by trusted service SQL before the normal
  -- wallet read path has materialized the account row.
  INSERT INTO wallet_accounts(user_id) VALUES(target_user)
    ON CONFLICT (user_id) DO NOTHING;

  SELECT cash_balance_toman,reserved_cash_toman
    INTO cash_balance,reserved_cash
    FROM wallet_accounts
   WHERE user_id=target_user
   FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'wallet account does not exist';
  END IF;

  IF TG_OP IN ('UPDATE','DELETE') AND OLD.status IN ('requested','approved') THEN
    old_reserved := OLD.amount_toman;
  END IF;
  IF TG_OP IN ('INSERT','UPDATE') AND NEW.status IN ('requested','approved') THEN
    new_reserved := NEW.amount_toman;
  END IF;

  IF cash_balance::numeric < reserved_cash::numeric - old_reserved::numeric + new_reserved::numeric THEN
    RAISE EXCEPTION 'withdrawal reservation exceeds available cash balance';
  END IF;

  IF TG_OP='DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$wallet_guard$;

CREATE OR REPLACE FUNCTION apply_commerce_withdrawal_reservation()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, public
AS $wallet$
DECLARE
  old_reserved BIGINT := 0;
  new_reserved BIGINT := 0;
  target_user UUID;
BEGIN
  IF TG_OP IN ('UPDATE','DELETE') AND OLD.status IN ('requested','approved') THEN
    old_reserved := OLD.amount_toman;
  END IF;
  IF TG_OP IN ('INSERT','UPDATE') AND NEW.status IN ('requested','approved') THEN
    new_reserved := NEW.amount_toman;
  END IF;
  target_user := CASE WHEN TG_OP='DELETE' THEN OLD.user_id ELSE NEW.user_id END;

  UPDATE wallet_accounts
     SET reserved_cash_toman = reserved_cash_toman - old_reserved + new_reserved
   WHERE user_id=target_user;

  IF TG_OP='DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$wallet$;

DROP TRIGGER IF EXISTS trg_commerce_withdrawal_reservation_guard ON withdrawal_requests;
DROP TRIGGER IF EXISTS trg_commerce_withdrawal_reservation_apply ON withdrawal_requests;
CREATE TRIGGER trg_commerce_withdrawal_reservation_guard
  BEFORE INSERT OR UPDATE OR DELETE ON withdrawal_requests
  FOR EACH ROW EXECUTE FUNCTION guard_commerce_withdrawal_reservation();
CREATE TRIGGER trg_commerce_withdrawal_reservation_apply
  AFTER INSERT OR UPDATE OR DELETE ON withdrawal_requests
  FOR EACH ROW EXECUTE FUNCTION apply_commerce_withdrawal_reservation();

-- A transaction can be settled at most once even if a caller changes the
-- idempotency key. The reference is the authoritative business identity.
CREATE UNIQUE INDEX IF NOT EXISTS uq_commerce_withdrawal_ledger_reference
  ON wallet_ledger_entries(reference_id)
  WHERE entry_type='withdrawal_debit'
    AND reference_type='withdrawal'
    AND reference_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_commerce_purchase_ledger_reference_bucket
  ON wallet_ledger_entries(reference_id,bucket)
  WHERE entry_type='purchase_debit'
    AND reference_type='payment_order'
    AND reference_id IS NOT NULL;



-- Cached balances are an internal serialization aid, never writable by normal
-- application SQL. Only the nested ledger/reservation triggers may mutate them.
CREATE OR REPLACE FUNCTION guard_commerce_wallet_counter_insert()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.cash_balance_toman <> 0
     OR NEW.gift_balance_toman <> 0
     OR NEW.reserved_cash_toman <> 0 THEN
    RAISE EXCEPTION 'wallet balance counters cannot be initialized by application SQL';
  END IF;
  RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION guard_commerce_wallet_counter_update()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF pg_trigger_depth() <= 1 THEN
    RAISE EXCEPTION 'wallet balance counters are maintained only by ledger and reservation triggers';
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_commerce_wallet_counter_insert_guard ON wallet_accounts;
DROP TRIGGER IF EXISTS trg_commerce_wallet_counter_update_guard ON wallet_accounts;
CREATE TRIGGER trg_commerce_wallet_counter_insert_guard
  BEFORE INSERT ON wallet_accounts
  FOR EACH ROW EXECUTE FUNCTION guard_commerce_wallet_counter_insert();
CREATE TRIGGER trg_commerce_wallet_counter_update_guard
  BEFORE UPDATE OF cash_balance_toman,gift_balance_toman,reserved_cash_toman
  ON wallet_accounts
  FOR EACH ROW EXECUTE FUNCTION guard_commerce_wallet_counter_update();
