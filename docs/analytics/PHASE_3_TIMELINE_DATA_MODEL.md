# Phase 3 — Timeline Data Model

## Identity ownership

`analytics_events.session_id` remains the verified Identity session UUID. Phase 3 introduces a separate Analytics session UUID generated server-side as UUIDv5 over the authenticated user UUID and Identity session UUID. It is stable across deterministic rebuilds and is not a browser or fingerprint identity.

The initial policy groups one Analytics session per Identity session. No inactivity timeout is applied because the Phase 0 30-minute proposal is marked NEEDS_REVIEW and the current event stream has no authoritative logout event. Session end remains unknown.

## Physical projections

- `analytics_reconstruction_jobs`: durable outbox, unique by user + Identity session, with generation, lease, retry and failure state.
- `analytics_sessions`: Analytics-owned session summary and policy/algorithm versions.
- `analytics_client_instances`: ephemeral SDK runtime UUID per session; legacy NULL IDs are not synthesized.
- `analytics_navigations`: only producer-supplied navigation_id values.
- `analytics_interactions`: only producer-supplied interaction_id values.
- `analytics_timeline_entries`: privacy-minimized rows referencing source event IDs; no raw metadata or page_path copy.
- `analytics_reconstruction_checkpoints`: processed generation, event-order watermark and algorithm version.

## Indexes

Migration 004 adds indexes for worker job polling, user session listing, session-position pagination, user event-time lookup and navigation/interaction grouping. Existing raw event indexes are unchanged.

## Deletion and rollback

Session-owned projections cascade when their Analytics session is deleted. Timeline entries reference raw events with ON DELETE CASCADE. Consent withdrawal deletes jobs, checkpoints and sessions before deleting raw events. Retention requeues affected still-live slices and deletes empty projections.

Migration 004 is additive; migrations 001–003 remain immutable. A down migration would discard derived projections and is therefore a controlled operational action, not an automatic rollback. Raw events remain intact.
