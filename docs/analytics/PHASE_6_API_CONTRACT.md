# Phase 6 — API Contract

## Endpoints
- GET /api/analytics/features/definitions — central feature definitions and versions.
- GET /api/analytics/features/me/sessions/{session_id} — authenticated user's own session materialization.

## Authorization and bounds
The session endpoint resolves the authenticated Identity principal via the existing adapter and constrains both session_id and owner_user_id. Cross-user session IDs return 404. No arbitrary user_id query parameter is accepted. Definition discovery is public metadata and contains no user data.

## Response
Includes entity scope/id, observation window, as_of/known_at, knowledge cutoff, computation/materialization versions, source generations/schema versions, quality, computation/publication timestamps, and per-feature value/type/availability/reason/definition version/algorithm version/source refs.

## Point-in-time
as_of and known_at must be supplied together and timezone-aware. A result is returned only if the materialized observation window ends by as_of and publication occurred by known_at. Missing historical snapshots return 404; current values are not substituted.

## Deferred
No user history list, usage endpoint, availability endpoint, administrative inspection or backfill API is exposed in this slice.
