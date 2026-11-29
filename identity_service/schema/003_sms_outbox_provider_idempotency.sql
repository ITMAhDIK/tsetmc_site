-- Stable provider-side deduplication and uncertain-outcome quarantine for the legacy SMS outbox.
CREATE SEQUENCE IF NOT EXISTS identity_notification_outbox_kavenegar_localid_seq
    AS BIGINT START WITH 2000000000000000000 INCREMENT BY 1 NO CYCLE;

ALTER TABLE notification_outbox
    ADD COLUMN IF NOT EXISTS lock_token UUID,
    ADD COLUMN IF NOT EXISTS kavenegar_local_id BIGINT,
    ADD COLUMN IF NOT EXISTS provider_message_id VARCHAR(80);

UPDATE notification_outbox
   SET kavenegar_local_id = nextval('identity_notification_outbox_kavenegar_localid_seq')
 WHERE kavenegar_local_id IS NULL;

ALTER TABLE notification_outbox
    ALTER COLUMN kavenegar_local_id
    SET DEFAULT nextval('identity_notification_outbox_kavenegar_localid_seq');

ALTER TABLE notification_outbox
    ALTER COLUMN kavenegar_local_id SET NOT NULL;

ALTER SEQUENCE identity_notification_outbox_kavenegar_localid_seq
    OWNED BY notification_outbox.kavenegar_local_id;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
         WHERE conrelid='public.notification_outbox'::regclass
           AND conname='notification_outbox_kavenegar_localid_key'
    ) THEN
        ALTER TABLE notification_outbox
            ADD CONSTRAINT notification_outbox_kavenegar_localid_key
            UNIQUE(kavenegar_local_id);
    END IF;
END
$$;

ALTER TABLE notification_outbox
    DROP CONSTRAINT IF EXISTS notification_outbox_status_check;

ALTER TABLE notification_outbox
    ADD CONSTRAINT notification_outbox_status_check
    CHECK(status IN ('pending','sent','failed','uncertain'));

CREATE TABLE IF NOT EXISTS notification_outbox_audit (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    outbox_id UUID NOT NULL,
    actor TEXT NOT NULL DEFAULT current_user,
    action VARCHAR(80) NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_notification_outbox_audit_id
    ON notification_outbox_audit(outbox_id,created_at DESC);

CREATE OR REPLACE FUNCTION audit_notification_outbox_state()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.status='sent' AND NEW.status<>'sent' THEN
        RAISE EXCEPTION 'sent notification outbox rows are immutable';
    END IF;

    IF OLD.status='uncertain' AND NEW.status NOT IN ('uncertain','pending') THEN
        RAISE EXCEPTION 'uncertain SMS delivery requires explicit reconciliation';
    END IF;

    IF OLD.status='failed' AND NEW.status NOT IN ('failed','pending') THEN
        RAISE EXCEPTION 'failed SMS delivery requires explicit replay';
    END IF;

    IF NEW.status='uncertain' AND OLD.status<>'uncertain' THEN
        INSERT INTO notification_outbox_audit(outbox_id,action,metadata)
        VALUES(NEW.id,'sms.delivery.uncertain',
               jsonb_build_object('previous_status',OLD.status,'last_error',NEW.last_error,
                                  'kavenegar_local_id',NEW.kavenegar_local_id));
    ELSIF OLD.status IN ('uncertain','failed') AND NEW.status='pending' THEN
        INSERT INTO notification_outbox_audit(outbox_id,action,metadata)
        VALUES(NEW.id,'sms.delivery.explicit_replay',
               jsonb_build_object('previous_status',OLD.status,'previous_error',OLD.last_error,
                                  'kavenegar_local_id',OLD.kavenegar_local_id));
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_notification_outbox_audit_state ON notification_outbox;
CREATE TRIGGER trg_notification_outbox_audit_state
BEFORE UPDATE OF status ON notification_outbox
FOR EACH ROW
EXECUTE FUNCTION audit_notification_outbox_state();
