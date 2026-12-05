# Phase 3 — Reconstruction Algorithm

## Source and ordering

Raw `analytics_events` remain authoritative. The loader is scoped to one user + Identity session and bounded by `ANALYTICS_RECONSTRUCTION_MAX_SESSION_EVENTS` (default 10,000; range 1–100,000). Events are ordered by effective occurred_at, client instance, client_sequence where available, then received_at, event_order and source ID. Sequences are never compared across instances.

Sequence gaps are detected within each instance and not renumbered. v0 is legacy_unavailable. Clock-skew-suspect events use the Phase 1 effective receive time and preserve the original raw timestamp. Multiple client instances produce best-effort ordering; equal trusted instants across instances are ambiguous.

## Session, navigation and interaction

One Analytics session is provisionally grouped per verified Identity session. Its end remains unknown. Only actual navigation_id and interaction_id values are grouped. Navigation source remains unknown because current producer signals do not reliably distinguish initial activation, restoration, programmatic and user navigation.

An export outcome is read only from correlated export_complete metadata.result. A tab_change is successful only if a tab_view for the same interaction and tab is observed. Other missing outcomes remain incomplete.

## Incremental jobs and rebuilds

A durable job is coalesced per user + Identity session. Each newly inserted raw event increments its generation in the ingestion transaction. Workers claim jobs with SKIP LOCKED and leases. Projection replacement is transactional and deterministic. A worker only marks its claimed generation complete; a newer generation remains pending. Repeated processing replaces the same projection. A session exceeding its configured bound fails visibly instead of being silently truncated.

## Confidence states

- trusted: v1 trusted event, one client instance and no cross-instance ambiguity.
- best_effort: cross-instance ordering relies on effective time and server evidence.
- ambiguous: equal trusted effective instants occur across different client instances.
- clock_skew_suspect: Phase 1 rejected client time for chronology.
- legacy_unavailable: v0 lacks client chronology.
- incomplete: a relationship or outcome lacks sufficient evidence.

No numeric confidence score is emitted. Event descriptions use fixed codes, never browser text.
