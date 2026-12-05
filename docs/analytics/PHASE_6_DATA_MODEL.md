# Phase 6 — Data Model

## Migration
Additive migration: analytics_service/schema/007_behavioral_feature_store.sql. Existing migrations 001–006 are not modified.

## Tables
- analytics_feature_definitions: immutable feature key/version and canonical definition payload.
- analytics_feature_jobs: durable session job, Phase 3 generation, Phase 5 generation, computation version, lease, retry and checkpoint.
- analytics_feature_materializations: atomic published snapshot per entity, observation window, knowledge cutoff, source generations/schema versions, computation/materialization versions, quality, freshness status and publication validity.
- analytics_feature_values: typed JSONB value or explicit non-available state, definition version, source references and quality.
- analytics_feature_backfills and analytics_feature_backfill_checkpoints: bounded backfill request and resumable cursor storage; execution API/worker is not yet implemented.

## Ownership
Session and session-scoped page/tab/panel/target materializations retain analytics_session_id and cascade with analytics_sessions. User-scope storage is schema-capable but no user-scope materializer is enabled. Consent withdrawal explicitly deletes all owner_user_id materializations; no Identity database foreign key is introduced.

## Atomicity and indexes
A worker transaction supersedes the previous published snapshot, inserts the new snapshot and all values, and completes the job only after writes and generation checks succeed. Readers query only published/superseded complete snapshots. Indexes cover ready jobs, entity history, point-in-time lookup, session snapshots and feature keys.

## Important limitation
User-scope rows are not yet produced. Consent deletion for session rows is inherited from Phase 3 session cascades; session-level retention invalidates affected materializations before reconstruction; user-level retention remains a blocker before user-level features can be enabled.
