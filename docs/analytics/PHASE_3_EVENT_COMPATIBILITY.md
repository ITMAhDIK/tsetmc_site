# Phase 3 — Event Compatibility

## Phase 1

The existing client_occurred_at, received_at, occurred_at, event_order, client_sequence and timestamp_validation_status semantics are preserved. No raw timestamp, event ID or sequence is rewritten. The provisional clock-skew policy remains unchanged.

## Phase 2

The reconstruction reads Phase 2 event names and registered semantic fields. It uses only actual navigation_id and interaction_id values. Metadata is never returned by timeline APIs; only the allow-listed export_complete result is used to classify export outcome. rage_click and dead_click remain derived-only.

## Legacy and incomplete coverage

v0 events are included with legacy_unavailable chronology and NULL client/navigation/interaction IDs where absent. No synthetic instance, sequence, navigation, interaction or logout is created.

Phase 2 coverage gaps remain: several pages have route lifecycle instrumentation only; loading_timeout and form_validation_error have no producer; browser automation and actual UI performance were not verified. Missing events and outcomes remain incomplete rather than inferred.
