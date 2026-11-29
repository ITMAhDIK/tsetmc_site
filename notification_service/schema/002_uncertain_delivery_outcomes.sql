-- Unknown external-delivery outcomes must not be retried automatically.
ALTER TABLE notification_deliveries
    ADD COLUMN IF NOT EXISTS uncertain_at TIMESTAMPTZ;

DO $$
DECLARE
    status_constraint TEXT;
BEGIN
    SELECT conname
      INTO status_constraint
      FROM pg_constraint
     WHERE conrelid = 'public.notification_deliveries'::regclass
       AND contype = 'c'
       AND pg_get_constraintdef(oid) ILIKE '%status%';

    IF status_constraint IS NULL THEN
        RAISE EXCEPTION 'Notification delivery status constraint was not found';
    END IF;

    EXECUTE format(
        'ALTER TABLE public.notification_deliveries DROP CONSTRAINT %I',
        status_constraint
    );
END
$$;

ALTER TABLE notification_deliveries
    ADD CONSTRAINT notification_deliveries_status_check
    CHECK (status IN ('pending','processing','sent','retry','dead','skipped','uncertain'));

CREATE OR REPLACE FUNCTION notification_delivery_transition_guard()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    IF OLD.status = 'sent' AND NEW.status <> 'sent' THEN
        RAISE EXCEPTION 'sent notification deliveries are immutable';
    END IF;

    IF OLD.status = 'dead' AND NEW.status NOT IN ('dead','pending') THEN
        RAISE EXCEPTION 'dead deliveries require explicit replay';
    END IF;

    IF OLD.status = 'uncertain' AND NEW.status NOT IN ('uncertain','pending') THEN
        RAISE EXCEPTION 'uncertain deliveries require explicit reconciliation and replay';
    END IF;

    IF OLD.status IN ('dead','uncertain') AND NEW.status = 'pending' THEN
        INSERT INTO notification_audit_log(actor,action,notification_id,metadata)
        VALUES (
            current_user,
            CASE WHEN OLD.status = 'uncertain'
                 THEN 'notification.delivery.uncertain_replay'
                 ELSE 'notification.delivery.dead_replay' END,
            OLD.notification_id,
            jsonb_build_object(
                'delivery_id', OLD.id,
                'channel', OLD.channel,
                'previous_status', OLD.status,
                'previous_error_code', OLD.last_error_code
            )
        );
        IF OLD.status = 'uncertain' THEN
            NEW.uncertain_at := NULL;
        END IF;
    END IF;

    RETURN NEW;
END;
$$;
