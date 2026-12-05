-- Phase 2: additive semantic UI event contract. Migrations 001 and 002 remain immutable.
ALTER TABLE analytics_events
    ADD COLUMN IF NOT EXISTS page_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS tab_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS panel_key VARCHAR(80),
    ADD COLUMN IF NOT EXISTS target_id VARCHAR(80),
    ADD COLUMN IF NOT EXISTS scroll_container_id VARCHAR(80),
    ADD COLUMN IF NOT EXISTS navigation_id UUID,
    ADD COLUMN IF NOT EXISTS interaction_id UUID;

ALTER TABLE analytics_events DROP CONSTRAINT IF EXISTS analytics_events_event_name_check;
ALTER TABLE analytics_events ADD CONSTRAINT analytics_events_event_name_check
CHECK (event_name IN (
    'page_view','navigation','tab_view','tab_change','panel_view','click','feature_view',
    'filter_apply','sort_change','search_submit','export_start','export_complete',
    'scroll','active_time','error_view','empty_state_view','loading_timeout','form_validation_error'
));

DO $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='analytics_events_semantic_keys_valid'
                AND conrelid='analytics_events'::regclass) THEN
  ALTER TABLE analytics_events ADD CONSTRAINT analytics_events_semantic_keys_valid CHECK (
   (page_key IS NULL OR page_key ~ '^[a-z][a-z0-9]*(_[a-z0-9]+)*$')
   AND (tab_key IS NULL OR tab_key ~ '^[a-z][a-z0-9]*(_[a-z0-9]+)*$')
   AND (panel_key IS NULL OR panel_key ~ '^[a-z][a-z0-9]*(_[a-z0-9]+)*$')
   AND (target_id IS NULL OR target_id ~ '^[a-z][a-z0-9]*(_[a-z0-9]+)*$')
   AND (scroll_container_id IS NULL OR scroll_container_id ~ '^[a-z][a-z0-9]*(_[a-z0-9]+)*$')
  );
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='analytics_events_metadata_bounded'
                AND conrelid='analytics_events'::regclass) THEN
  ALTER TABLE analytics_events ADD CONSTRAINT analytics_events_metadata_bounded
  CHECK (jsonb_typeof(metadata)='object' AND octet_length(metadata::text) <= 4096);
 END IF;
END $$;

COMMENT ON COLUMN analytics_events.page_key IS 'Developer-authored semantic page identifier; no visible label or URL.';
COMMENT ON COLUMN analytics_events.tab_key IS 'Developer-authored semantic tab identifier; NULL when not applicable.';
COMMENT ON COLUMN analytics_events.panel_key IS 'Developer-authored semantic panel identifier; NULL when not applicable.';
COMMENT ON COLUMN analytics_events.target_id IS 'Developer-authored semantic interaction target; never DOM text or href.';
COMMENT ON COLUMN analytics_events.scroll_container_id IS 'Registered semantic scroll container identifier.';
COMMENT ON COLUMN analytics_events.navigation_id IS 'SDK-generated UUID for one logical route navigation.';
COMMENT ON COLUMN analytics_events.interaction_id IS 'SDK-generated UUID correlating one user action with its outcomes.';
