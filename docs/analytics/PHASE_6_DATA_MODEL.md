# Phase 6 — Data Model

## Migration policy and applied schema sequence

Phase 6 extends the Analytics database additively. Migrations 001–006 remain the upstream event, timeline, loop and friction foundations; Phase 6 is implemented by migrations 007–014:

| Migration | Responsibility |
|---|---|
| 007 `behavioral_feature_store` | Versioned feature definitions, durable session jobs, materializations, typed feature values, backfill requests and durable backfill checkpoints |
| 008 `user_feature_rollups` | User rollup jobs and replaceable per-session user contributions |
| 009 `user_feature_job_completion` | User job completion/generation bookkeeping |
| 010 `feature_store_metrics_indexes` | Index support for Feature Store operational metrics |
| 011 `incremental_user_feature_rollups` | Incremental aggregate state, reference-counted dimension membership, session-start-day dimension and contribution-maintenance trigger |
| 012 `user_feature_rollup_trigger_safety` | Trigger safety corrections for incremental contribution updates |
| 013 `correct_user_rollup_generation_maxima` | Correct maximum source-generation maintenance after contribution replacement/deletion |
| 014 `reconcile_user_rollup_generation_state` | Reconcile existing maximum-generation state before the corrected trigger maintains it |

These migrations are applied and verified on disposable PostgreSQL in the cited Phase 6 CI run. They are not a claim that a production database has been migrated.

## Core Feature Store tables

### Definitions and values

- `analytics_feature_definitions`: immutable feature key/version, feature group, entity scope, data type, canonical JSON definition, algorithm version, source schema versions and lifecycle timestamps.
- `analytics_feature_materializations`: published/superseded/invalidated snapshot metadata, owner, entity scope/id, optional session reference, observation window, knowledge cutoff, source generations/schema versions, computation/materialization versions, quality, freshness, computation/publication timestamps and validity interval.
- `analytics_feature_values`: one typed JSONB value or explicit non-available state per materialization/feature/version, including availability status, reason code, quality and source-generation references.

Availability is explicit. Unavailable, insufficient, incomplete, ambiguous, stale, suppressed and invalid values are not silently represented as numeric zero.

### Session computation and backfill

- `analytics_feature_jobs`: durable per-session/per-source-generation computation jobs, with attempts, availability, lease owner/expiry, checkpoint and error code.
- `analytics_feature_backfills`: bounded backfill request window, dry-run flag, computation version, status and progress.
- `analytics_feature_backfill_checkpoints`: durable cursor and processed count for resumable backfill.

Session materializations reference `analytics_sessions` and cascade with their session. The worker validates source generations, consent and lease ownership before transactional publication.

## User-level longitudinal rollup tables

User-level materialization is implemented; it is not merely schema-capable.

- `analytics_user_feature_jobs`: one generation-aware job per user, with requested/completed generation, status, attempts, availability, lease and error state.
- `analytics_user_feature_contributions`: replaceable contribution per Analytics session. Stores user/session timing, Phase 3 timeline and Phase 5 friction source generations, event count, page/tab/panel keys, feature-view and interaction counts, repeated-click candidate count, friction coverage and quality status.
- `analytics_user_feature_rollup_state`: incrementally maintained totals for sessions, events, feature views/interactions, repeated-click candidates, friction-covered and partial sessions, plus maximum source generations.
- `analytics_user_feature_dimension_members`: reference-counted distinct page, tab, panel and session-start-day membership per user.

Migrations 011–014 maintain aggregate totals and dimension reference counts when a contribution is inserted, replaced or deleted, and correct source-generation maxima when a removed contribution supplied the previous maximum.

## Processing and publication lifecycle

1. A completed session Feature Store publication upserts that session's user contribution and enqueues/increments the user's requested rollup generation.
2. The user worker waits until required current Phase 3 timeline and applicable Phase 5 friction generations have matching session contributions and reconstruction is no longer pending.
3. Incremental aggregate state and dimension membership provide the rollup inputs; the worker does not rebuild the Phase 3/5 pipelines.
4. The worker checks consent, requested generation and unexpired lease before publishing.
5. Publication supersedes the prior user materialization and inserts the new materialization and feature values transactionally.
6. A changed source generation invalidates/stales the downstream user materialization until matching contributions are ready.
7. Consent withdrawal removes user-level derived materializations, contributions and jobs through the Analytics lifecycle.

The user rollup is limited to 100,000 contributed sessions per processing operation. Session timeline reads are separately bounded at 100,000 entries.

## Ownership, database boundaries and privacy

- Analytics data remains in the dedicated Analytics PostgreSQL database.
- Identity is resolved through the existing Identity adapter; no cross-database foreign key or join is introduced.
- User-level data is keyed by the Identity principal UUID in Analytics tables.
- Product Analytics consent is checked during processing/publication and self-scoped reads.
- User-level derived data is removed when consent is withdrawn.
- Raw event retention and derived-data lifecycle are handled within the Analytics service; do not infer that every aggregate has the same retention window without checking the configured policy.

## Known model limitations

- User-level historical `as_of`/`known_at` snapshots are not implemented. The user endpoint returns the current consented-lifetime rollup.
- Session-level point-in-time reads are supported separately; they do not imply historical user-level snapshots.
- Phase 4 loop-derived user features remain unavailable while the upstream methodology/acceptance gate is blocked.
- Phase 5 friction evidence included in the user rollup is limited to repeated-click candidates and is not a confirmed failure classification.
- Producer-dependent active-time measures remain unavailable or partial when telemetry coverage is insufficient.

## Verification references

See `PHASE_6_TEST_REPORT.md` for PostgreSQL integration, concurrency/recovery, migration and user-rollup benchmark evidence. See `PHASE_6_ACCEPTANCE_REPORT.md` for the accepted scope and release limitations.
