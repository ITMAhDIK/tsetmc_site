-- Commerce owns all subscription, payment and wallet administration records.
CREATE TABLE IF NOT EXISTS payment_reconciliation_notes (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id UUID NOT NULL REFERENCES payment_orders(id) ON DELETE RESTRICT,
  actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  observed_status VARCHAR(16) NOT NULL
    CHECK (observed_status IN ('created','pending','paid','failed','cancelled','refunded')),
  note TEXT NOT NULL CHECK (length(btrim(note)) BETWEEN 3 AND 2000),
  idempotency_key VARCHAR(120) NOT NULL UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_commerce_reconciliation_order_time
  ON payment_reconciliation_notes(order_id,created_at DESC);

CREATE TABLE IF NOT EXISTS commerce_admin_audit_logs (
  id BIGSERIAL PRIMARY KEY,
  actor_user_id UUID NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
  action VARCHAR(100) NOT NULL,
  target_type VARCHAR(60) NOT NULL,
  target_id VARCHAR(100) NOT NULL,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_commerce_admin_audit_actor_time
  ON commerce_admin_audit_logs(actor_user_id,created_at DESC);
CREATE INDEX IF NOT EXISTS idx_commerce_admin_audit_target
  ON commerce_admin_audit_logs(target_type,target_id,created_at DESC);
CREATE OR REPLACE FUNCTION reject_commerce_admin_audit_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'commerce_admin_audit_logs is append-only';
END;
$$;
DROP TRIGGER IF EXISTS trg_commerce_admin_audit_immutable ON commerce_admin_audit_logs;
CREATE TRIGGER trg_commerce_admin_audit_immutable
  BEFORE UPDATE OR DELETE ON commerce_admin_audit_logs
  FOR EACH ROW EXECUTE FUNCTION reject_commerce_admin_audit_mutation();
