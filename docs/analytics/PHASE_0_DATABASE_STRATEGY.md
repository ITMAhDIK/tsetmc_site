# Phase 0 — Database Design and Migration Strategy

## Current dedicated Analytics objects

| Object | Purpose | Key/index observations | Retention |
|---|---|---|---|
| analytics_consents | current consent | user_id PK | active state |
| analytics_consent_history | append-only consent evidence | UUID PK; user/time index | policy review required |
| analytics_events | raw events | UUID PK; unique user/client_event; unique event_order; page/time, user/time, retention, heatmap and path indexes | 365d default |
| analytics_ingestion_limits | per-user rate state | user_id PK; window index | deleted on withdrawal |
| analytics_audit_logs | admin/retention audit | UUID PK; actor/time and time indexes | policy review required |
| analytics_schema_migrations | migration ledger | version PK, checksum | migration evidence |

Event columns include user_id, anonymous_id, Identity session_id, event name/path, semantic component/role, occurred_at, received_at, viewport/scroll/activity, JSONB metadata, client_event_id, click x/y and event_order. Current service assigns occurred_at at ingestion; it is not client occurrence time.

Identity has a separate DB with users, sessions, credentials, verifications, RBAC, MFA, legal acceptance, outbox and audit. No cross-database FK exists.

## Principles

Raw events append-oriented; raw and derived stores separate; schemas and feature definitions versioned; migrations immutable after application and forward-only; migration owner separate from runtime role; workers idempotent/checkpointed; indexes based on measured query plans; partition only when volume/retention justify it; every table declares owner, source, retention, rebuildability and deletion semantics.

## Future logical tables (not created)

| Table | Purpose / key design | Retention / rebuild |
|---|---|---|
| analytics_events v1 | client time, instance, sequence, schema version, semantic IDs; unique subject/client_event | raw policy; highest volume |
| analytics_sessions | behavioral start/last/end, subject, policy | rebuildable |
| analytics_client_instances | random per-tab ID, subject, first/last | expire with raw |
| analytics_navigations | navigation ID, session, page/tab/panel | rebuildable |
| analytics_interactions | interaction ID, action/outcome | rebuildable |
| analytics_processing_outbox | event/job/version/status, unique idempotency key | bounded retries/dead letter |
| analytics_worker_checkpoints | worker/version/watermark | operational |
| analytics_feature_definitions | feature key/version/definition | durable definition |
| analytics_user_features | subject/feature/version/as_of | delete on withdrawal |
| analytics_session_features | session/feature/version | delete with session |
| analytics_daily_aggregates | date/dimension/metric/version | aggregate policy |
| analytics_deletion_requests | minimal tombstone/status | approved evidence retention |

Prefer additive fields if separate table is not justified. This is a logical design, not SQL.

## Migration sequence

1. Inventory source/target schema, ledger and checksums; baseline counts.
2. Add a new forward-only migration; never edit 001_analytics_core.sql or historical SaaS migrations.
3. Apply to disposable Analytics DB and verify with --check.
4. Add nullable/backward-compatible fields/indexes using low-lock strategy.
5. Deploy dual-compatible API/SDK; keep v0 accepted.
6. Backfill only where semantics are knowable; never fabricate browser time/sequence.
7. Compare counts, null rates, duplicates, skew and deterministic aggregates.
8. Enable new producers gradually with flags.
9. Retain rollback compatibility; rollback means disable new reads/writes or forward-fix.
10. Contract old paths only after adoption and reconciliation.

## Recovery

Forward-only schema; no destructive down migration. Pause workers without deleting durable queue/raw events. Rebuild derived data by version/watermark. Restore backups into isolated DB and verify counts/checksums. Reapply deletion tombstones before worker replay to prevent resurrection.
