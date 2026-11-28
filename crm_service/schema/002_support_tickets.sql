-- Support belongs to the CRM service and its independent PostgreSQL database.
-- Identity UUIDs are logical references only; no cross-service foreign keys.
CREATE TABLE IF NOT EXISTS crm_support_tickets (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  ticket_number BIGSERIAL NOT NULL UNIQUE,
  user_id UUID NOT NULL,
  assigned_to UUID,
  subject VARCHAR(180) NOT NULL CHECK (length(btrim(subject)) BETWEEN 3 AND 180),
  category VARCHAR(40),
  priority VARCHAR(12) NOT NULL DEFAULT 'normal'
    CHECK (priority IN ('low','normal','high','urgent')),
  status VARCHAR(16) NOT NULL DEFAULT 'open'
    CHECK (status IN ('open','waiting','answered','closed')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_crm_support_tickets_user
  ON crm_support_tickets(user_id,ticket_number DESC);
CREATE INDEX IF NOT EXISTS idx_crm_support_tickets_queue
  ON crm_support_tickets(status,priority,updated_at DESC,ticket_number DESC);
CREATE INDEX IF NOT EXISTS idx_crm_support_tickets_assignee
  ON crm_support_tickets(assigned_to,status,updated_at DESC)
  WHERE assigned_to IS NOT NULL;

CREATE TABLE IF NOT EXISTS crm_support_messages (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  ticket_id UUID NOT NULL REFERENCES crm_support_tickets(id) ON DELETE RESTRICT,
  sender_user_id UUID NOT NULL,
  body TEXT NOT NULL CHECK (length(btrim(body)) BETWEEN 2 AND 10000),
  is_internal_note BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_crm_support_messages_ticket_time
  ON crm_support_messages(ticket_id,created_at,id);
CREATE OR REPLACE FUNCTION crm_reject_support_message_mutation()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'CRM support messages are append-only';
END;
$$;
DROP TRIGGER IF EXISTS trg_crm_support_messages_immutable ON crm_support_messages;
CREATE TRIGGER trg_crm_support_messages_immutable
  BEFORE UPDATE OR DELETE ON crm_support_messages
  FOR EACH ROW EXECUTE FUNCTION crm_reject_support_message_mutation();

CREATE TABLE IF NOT EXISTS crm_support_faq_articles (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  slug VARCHAR(120) NOT NULL UNIQUE,
  question VARCHAR(300) NOT NULL CHECK (length(btrim(question)) BETWEEN 3 AND 300),
  answer TEXT NOT NULL CHECK (length(btrim(answer)) BETWEEN 2 AND 20000),
  sort_order INTEGER NOT NULL DEFAULT 0 CHECK (sort_order BETWEEN -10000 AND 10000),
  published BOOLEAN NOT NULL DEFAULT FALSE,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (slug ~ '^[a-z0-9-]{2,120}$')
);
CREATE INDEX IF NOT EXISTS idx_crm_support_faq_published
  ON crm_support_faq_articles(published,sort_order,question);
