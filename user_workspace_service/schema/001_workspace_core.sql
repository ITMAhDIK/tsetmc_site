-- Durable Pro user workspace. Owned only by User Workspace PostgreSQL.
-- Never apply to Market source SQLite or the rebuildable Market Sidecar.
BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS workspace_watchlists (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id UUID NOT NULL,
 name VARCHAR(80) NOT NULL,
 description VARCHAR(240),
 sort_order INTEGER NOT NULL DEFAULT 0,
 is_default BOOLEAN NOT NULL DEFAULT FALSE,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK (length(trim(name)) BETWEEN 1 AND 80),
 UNIQUE(user_id,id)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_workspace_default_list
 ON workspace_watchlists(user_id) WHERE is_default=TRUE;

CREATE TABLE IF NOT EXISTS workspace_watchlist_symbols (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id UUID NOT NULL,
 list_id UUID NOT NULL,
 instrument_key VARCHAR(180) NOT NULL,
 symbol_snapshot VARCHAR(80) NOT NULL,
 note VARCHAR(500),
 tags TEXT[] NOT NULL DEFAULT '{}',
 position INTEGER NOT NULL DEFAULT 0,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY(user_id,list_id) REFERENCES workspace_watchlists(user_id,id) ON DELETE CASCADE,
 UNIQUE(list_id,instrument_key),
 CHECK (length(trim(instrument_key)) BETWEEN 1 AND 180),
 CHECK (length(trim(symbol_snapshot)) BETWEEN 1 AND 80)
);
CREATE INDEX IF NOT EXISTS idx_workspace_watchlist_items
 ON workspace_watchlist_symbols(user_id,list_id,position,created_at);

CREATE TABLE IF NOT EXISTS workspace_entities (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id UUID NOT NULL,
 entity_type VARCHAR(16) NOT NULL CHECK(entity_type IN ('investor','company')),
 id_scheme VARCHAR(32),
 shareholder_id VARCHAR(180),
 instrument_key VARCHAR(180),
 stable_entity_key VARCHAR(260) NOT NULL,
 display_snapshot VARCHAR(240) NOT NULL,
 folder VARCHAR(80),
 note VARCHAR(500),
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(user_id,id),
 UNIQUE(user_id,stable_entity_key),
 CHECK (length(trim(stable_entity_key)) BETWEEN 1 AND 260),
 CHECK (
   (entity_type='investor' AND id_scheme IS NOT NULL AND length(trim(id_scheme))>0
      AND shareholder_id IS NOT NULL AND length(trim(shareholder_id))>0
      AND instrument_key IS NULL)
   OR
   (entity_type='company' AND instrument_key IS NOT NULL AND length(trim(instrument_key))>0
      AND id_scheme IS NULL AND shareholder_id IS NULL)
 )
);
CREATE INDEX IF NOT EXISTS idx_workspace_entities_user_type
 ON workspace_entities(user_id,entity_type,created_at DESC);

CREATE TABLE IF NOT EXISTS workspace_alert_rules (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id UUID NOT NULL,
 scope VARCHAR(16) NOT NULL CHECK(scope IN ('watchlist','entity','global')),
 scope_id UUID,
 event_type VARCHAR(48) NOT NULL,
 threshold JSONB NOT NULL DEFAULT '{}'::jsonb,
 comparison_window VARCHAR(24) NOT NULL DEFAULT 'latest',
 cooldown_seconds INTEGER NOT NULL DEFAULT 3600 CHECK(cooldown_seconds BETWEEN 60 AND 2592000),
 channels TEXT[] NOT NULL DEFAULT ARRAY['in_app'],
 quiet_hours JSONB,
 is_enabled BOOLEAN NOT NULL DEFAULT TRUE,
 last_triggered_at TIMESTAMPTZ,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 CHECK (scope<>'global' OR scope_id IS NULL)
);
CREATE INDEX IF NOT EXISTS idx_workspace_alert_rules_due
 ON workspace_alert_rules(user_id,created_at) WHERE is_enabled=TRUE;

CREATE TABLE IF NOT EXISTS workspace_alert_events (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id UUID NOT NULL,
 rule_id UUID NOT NULL REFERENCES workspace_alert_rules(id) ON DELETE RESTRICT,
 event_key CHAR(64) NOT NULL,
 source_event_ref VARCHAR(240),
 observed_at TIMESTAMPTZ NOT NULL,
 payload JSONB NOT NULL DEFAULT '{}'::jsonb,
 notification_ids UUID[] NOT NULL DEFAULT '{}',
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(rule_id,event_key)
);
CREATE INDEX IF NOT EXISTS idx_workspace_alert_events_inbox
 ON workspace_alert_events(user_id,observed_at DESC,id);

CREATE TABLE IF NOT EXISTS workspace_entity_snapshots (
 id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
 user_id UUID NOT NULL,
 entity_id UUID NOT NULL,
 as_of_date DATE NOT NULL,
 observed_value_rial BIGINT,
 valued_position_count INTEGER NOT NULL DEFAULT 0 CHECK(valued_position_count>=0),
 unvalued_position_count INTEGER NOT NULL DEFAULT 0 CHECK(unvalued_position_count>=0),
 value_coverage_ratio NUMERIC(6,5),
 concentration_top5 NUMERIC(8,5),
 sector_exposure JSONB NOT NULL DEFAULT '{}'::jsonb,
 source_fingerprint VARCHAR(160),
 data_quality JSONB NOT NULL DEFAULT '{}'::jsonb,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 FOREIGN KEY(user_id,entity_id) REFERENCES workspace_entities(user_id,id) ON DELETE CASCADE,
 UNIQUE(entity_id,as_of_date),
 CHECK(observed_value_rial IS NULL OR observed_value_rial>=0),
 CHECK(value_coverage_ratio IS NULL OR value_coverage_ratio BETWEEN 0 AND 1),
 CHECK(concentration_top5 IS NULL OR concentration_top5 BETWEEN 0 AND 1)
);
CREATE INDEX IF NOT EXISTS idx_workspace_entity_snapshots
 ON workspace_entity_snapshots(user_id,entity_id,as_of_date DESC);

CREATE TABLE IF NOT EXISTS workspace_preferences (
 user_id UUID PRIMARY KEY,
 timezone VARCHAR(64) NOT NULL DEFAULT 'Asia/Tehran',
 currency VARCHAR(8) NOT NULL DEFAULT 'IRR' CHECK(currency IN ('IRR','IRT')),
 quiet_hours JSONB,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS workspace_audit_log (
 id BIGSERIAL PRIMARY KEY,
 user_id UUID NOT NULL,
 action VARCHAR(80) NOT NULL,
 object_type VARCHAR(48) NOT NULL,
 object_id TEXT,
 request_id VARCHAR(100),
 metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
 created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_workspace_audit_user_time
 ON workspace_audit_log(user_id,created_at DESC);
CREATE OR REPLACE FUNCTION workspace_audit_immutable()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'workspace audit log is append-only'; END;
$$;
DROP TRIGGER IF EXISTS trg_workspace_audit_immutable ON workspace_audit_log;
CREATE TRIGGER trg_workspace_audit_immutable
 BEFORE UPDATE OR DELETE ON workspace_audit_log
 FOR EACH ROW EXECUTE FUNCTION workspace_audit_immutable();

COMMIT;
