# Phase 1 Pre-Implementation Audit

- Repository: ITMAhDIK/tsetmc_site
- Branch: database-optimizer
- Audited head: 3ff06a1efc04128342c3978ea7ff75162d0a300d

## Existing behavior
- Analytics uses a dedicated PostgreSQL pool and authenticates through private Identity introspection.
- Legacy POST /analytics/events accepts batches of 1–50 events.
- The SDK creates client_event_id but has no browser timestamp, instance ID, sequence or schema version.
- SDK queue overflow truncates older pending events.
- API returns aggregate received/inserted/duplicates only.
- Database has occurred_at, received_at and event_order. Service sets occurred_at=now() at ingestion; event_order is a DB sequence.
- Unique (user_id, client_event_id) plus ON CONFLICT DO NOTHING does not detect changed-payload conflicts.
- Migration runner uses ordered SQL files, checksums, ledger and an advisory lock.

## Correctness gaps
1. Browser occurrence time is not persisted.
2. Delayed/out-of-order delivery cannot be reconstructed.
3. No client-instance sequence exists.
4. Clock skew is not classified.
5. Changed-payload retries are silently treated as duplicates.
6. Queue overflow silently discards unacknowledged events.
7. SDK cannot process partial acknowledgements.
8. v0 and v1 are not separated.

## Relevant files
analytics_service/api.py, service.py, identity.py, db.py, schema/001_analytics_core.sql, scripts/manage_analytics_migrations.py, docs/analytics.js, docs/analytics-config.js, tests/analytics_service/test_unit.py, test_postgres_integration.py, tests/pages/analytics.test.cjs and .github/workflows/python-tests.yml.

## Existing database schema and migration state
The event table has occurred_at and received_at TIMESTAMPTZ, event_order BIGINT sequence, client_event_id UUID and a unique user/client-event index. Migration 001 is the only Analytics SQL migration. Existing migration history is checksum-protected and immutable.

## Compatibility risks
Existing clients use /analytics/events with the old six-event payload. Keep it as v0. Add /analytics/events/v1 for new SDKs. Keep occurred_at as the effective time for current reports: validated client time when trusted, otherwise server receive time. Store original client time separately; do not fabricate it for v0.

## Implementation plan
Add migration 002; add nullable event-time fields and legacy status; implement configurable skew validation and canonical payload hashing; expose v1 event-level acknowledgement; update SDK retries and bounded queue; add unit, SDK and PostgreSQL integration tests.

## Missing requested source
docs/architecture/USER_JOURNEY_INTELLIGENCE.md does not exist in the audited branch tree. No content was inferred from it.

## Execution limitation
GitHub source inspection and commit creation are available; no local repository checkout or PostgreSQL execution environment was available during authoring. Tests must be evidenced by CI.
