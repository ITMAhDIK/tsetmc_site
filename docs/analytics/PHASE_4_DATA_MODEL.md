# Phase 4 — Data Model

## Migration

Additive migration: `analytics_service/schema/005_behavioral_loop_detection.sql`. Migrations 001–004 are not modified.

## Tables

- `analytics_loop_detection_jobs`: one coalesced job per Analytics session; source generation, status, lease, retry and stable error code. It cascades when the owning Analytics session is deleted.
- `analytics_loop_detections`: one versioned result per session/pattern/algorithm/policy/source-timeline version. Stores canonical semantic pattern, hash, classification, chronology and objective metrics.
- `analytics_loop_occurrences`: ordered complete occurrences with start/end timeline-entry references and optional boundary timestamps.
- `analytics_loop_occurrence_entries`: exact supporting Phase 3 timeline-entry references in occurrence order.

## Identity and uniqueness

The pattern SHA-256 is derived from the normalization version and canonical semantic state sequence only. A deterministic UUIDv5 loop ID is derived from Analytics session ID, pattern hash, algorithm version and policy version. Database uniqueness prevents duplicate logical result rows for the same source timeline version.

## Version fields

Each detection records:
- detection algorithm version;
- normalization version;
- policy version;
- source timeline reconstruction version;
- source reconstruction generation.

Historical algorithm versions remain distinguishable. A new source generation is materialized by transactional replacement for the affected session.

## Deletion

Loop jobs reference Analytics sessions with `ON DELETE CASCADE`. Detections also cascade from the session. Occurrences cascade from detections; evidence references cascade from timeline entries. Therefore consent withdrawal/session deletion and source event deletion cannot leave orphaned loop evidence.

## Indexes

- Ready-job partial index on status/available_at/id.
- Session/classification/time index for bounded retrieval.
- Evidence index by timeline entry.
- Unique occurrence order and unique evidence position constraints.
