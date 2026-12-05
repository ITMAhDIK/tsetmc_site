# Phase 5 — Data Model

## Migration

Additive migration: `analytics_service/schema/006_ux_friction_detection.sql`. Migrations 001–005 remain unchanged.

## Tables

- `analytics_friction_jobs`: one durable session job, source timeline generation, optional source loop generation, status, lease, retry and stable error code.
- `analytics_friction_findings`: deterministic versioned signal finding, semantic target, classification, severity, times, count, evidence completeness and source generations.
- `analytics_friction_evidence`: ordered internal references to Phase 3 timeline entries and optional valid Phase 4 loop IDs.

No raw metadata, event payload, page path, query, form value, DOM text or source-event UUID is copied into Phase 5 tables.

## Ownership and deletion

All Phase 5 rows cascade from `analytics_sessions`. Timeline evidence references cascade from `analytics_timeline_entries`; loop references cascade from `analytics_loop_detections`. Consent withdrawal deletes Analytics sessions and therefore Phase 5 jobs/findings/evidence. Retention immediately deletes affected findings and invalidates their job before Phase 3 rebuild.

## Generations

- Phase 3 timeline reconstruction enqueues Phase 5 with `source_timeline_generation` and no loop generation.
- Phase 4 worker re-enqueues Phase 5 when its matching generation completes, setting `source_loop_generation`.
- Phase 5 materializes only when the checkpoint, job generation and loaded loop generation still match under transaction.
- Source changes supersede old findings; results are atomically replaced per session.

## Indexes

Ready-job partial index, session/time finding index, signal/classification index, target/time index and evidence indexes by timeline/loop reference.
