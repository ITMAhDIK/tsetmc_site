# Phase 2 Analytics API Changes

## Endpoint and envelope
No endpoint or event schema version change. Existing POST /analytics/events continues to accept legacy v0 and Phase 1 v1. Phase 2 SDK continues event_schema_version=1 and the Phase 1 client ID/instance/sequence/occurred-at envelope.

## Added events
tab_view, tab_change, panel_view, filter_apply, sort_change, search_submit, export_start, export_complete, error_view, empty_state_view, loading_timeout, form_validation_error. rage_click and dead_click remain unsupported raw events.

## Added v1 fields
Semantic strings: page_key, tab_key, panel_key, target_id, scroll_container_id. Correlation UUIDs: navigation_id, interaction_id. Existing JSONB metadata is reused only for the flat allowlist.

The server rejects unsupported fields, unknown semantic identifiers/codes, malformed UUIDs, missing required fields, invalid outcomes and metadata above 4 KiB.

## Migration
Forward-only 003_semantic_ui_instrumentation.sql adds nullable semantic columns and constraints and updates the raw event-name CHECK. Existing metadata column is reused. No event table recreation, backfill, new event store, new DB or speculative index. Migrations 001/002 remain unchanged.

## Compatibility
- Existing v0 and Phase 1 v1 forms for the six old event types remain accepted.
- Canonical Phase 1 payload hashes remain unchanged when semantic fields are absent; new semantic fields participate in hashes.
- Acknowledgement behavior, rate limits, batch limits, event-time, clock-skew and ordering semantics remain unchanged.
- /ready requires migration 003 before reporting ready.


Metadata keys are restricted per event, not merely by one global list: for example, filter_code is only valid on filter_apply, sort_code only on sort_change, export_type only on export_start, result only on export_complete, and reason_code only on sanitized state events.
