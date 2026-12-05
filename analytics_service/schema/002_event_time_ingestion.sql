-- Phase 1: additive, forward-only event-time and ingestion contract.
-- Existing rows remain explicitly legacy; no browser timestamps are backfilled.
ALTER TABLE analytics_events
    ADD COLUMN IF NOT EXISTS client_instance_id UUID,
    ADD COLUMN IF NOT EXISTS client_sequence BIGINT,
    ADD COLUMN IF NOT EXISTS client_occurred_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS event_schema_version SMALLINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS timestamp_validation_status VARCHAR(24) NOT NULL DEFAULT 'legacy_unavailable',
    ADD COLUMN IF NOT EXISTS event_payload_hash CHAR(64),
    ADD COLUMN IF NOT EXISTS event_payload_hash_version SMALLINT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'analytics_events_client_sequence_nonnegative'
          AND conrelid = 'analytics_events'::regclass
    ) THEN
        ALTER TABLE analytics_events
            ADD CONSTRAINT analytics_events_client_sequence_nonnegative
            CHECK (client_sequence IS NULL OR client_sequence >= 0);
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'analytics_events_schema_version_supported'
          AND conrelid = 'analytics_events'::regclass
    ) THEN
        ALTER TABLE analytics_events
            ADD CONSTRAINT analytics_events_schema_version_supported
            CHECK (event_schema_version IN (0, 1));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'analytics_events_timestamp_status_valid'
          AND conrelid = 'analytics_events'::regclass
    ) THEN
        ALTER TABLE analytics_events
            ADD CONSTRAINT analytics_events_timestamp_status_valid
            CHECK (timestamp_validation_status IN
                ('trusted', 'clock_skew_suspect', 'legacy_unavailable'));
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'analytics_events_payload_hash_valid'
          AND conrelid = 'analytics_events'::regclass
    ) THEN
        ALTER TABLE analytics_events
            ADD CONSTRAINT analytics_events_payload_hash_valid
            CHECK (
                (event_payload_hash IS NULL AND event_payload_hash_version IS NULL)
                OR
                (event_payload_hash ~ '^[0-9a-f]{64}$' AND event_payload_hash_version = 1)
            );
    END IF;
END $$;

-- A sequence is unique only within one authenticated user's browser instance.
-- NULL legacy values are intentionally excluded.
CREATE UNIQUE INDEX IF NOT EXISTS uq_analytics_user_instance_sequence
    ON analytics_events(user_id, client_instance_id, client_sequence)
    WHERE client_instance_id IS NOT NULL AND client_sequence IS NOT NULL;

-- Supports event-time reconstruction and bounded instance timelines.
CREATE INDEX IF NOT EXISTS idx_analytics_user_instance_event_time
    ON analytics_events(user_id, client_instance_id, occurred_at, client_sequence, event_order)
    WHERE client_instance_id IS NOT NULL;

-- Existing received_at already exists in 001; it remains server-owned.
COMMENT ON COLUMN analytics_events.occurred_at IS
    'Effective event time for existing reports: validated client time, otherwise server receive time. Not insertion order.';
COMMENT ON COLUMN analytics_events.client_occurred_at IS
    'Original browser-reported occurrence instant; NULL for legacy v0 or unavailable client time.';
COMMENT ON COLUMN analytics_events.received_at IS
    'Server receive time; never supplied by the browser.';
COMMENT ON COLUMN analytics_events.event_order IS
    'Database insertion sequence only; never browser occurrence order.';
COMMENT ON COLUMN analytics_events.timestamp_validation_status IS
    'trusted, clock_skew_suspect, or legacy_unavailable; original client time is never rewritten.';
