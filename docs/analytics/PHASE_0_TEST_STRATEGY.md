# Phase 0 — Testing Strategy

## Existing coverage

Unit tests cover event allowlist, path redaction, privacy minimization, API route presence, Identity adapter claims, production configuration, MFA, TLS, request-size and retention bounds. PostgreSQL integration tests cover consent, ingestion, idempotency, audit, erasure, cohort suppression, repeated paths, migration/import, consent rotation, retention, rate limit and equal-timestamp ordering. Architecture tests cover service boundary, Caddy route, non-root image, schema isolation and disabled SDK. Node tests cover SDK consent and event queue behavior.

CI provisions separate disposable Analytics and Identity DBs and applies migrations. No tests were executed by this Phase 0 documentation change.

## Test matrix

| Category | Suggested modules | Preconditions / acceptance |
|---|---|---|
| Unit | test_event_contract.py, test_event_ordering.py | schema bounds, versions, delayed/equal/out-of-order events, skew deterministic |
| Unit | test_session_builder.py, test_consent.py | approved inactivity/auth lifecycle; default deny/stale/withdrawal |
| Integration | test_postgres_integration.py | dedicated disposable DB, migrations, uniqueness and conflict semantics |
| Integration | test_identity_integration.py | separate Identity DB; valid/revoked/expired session, timeout, malformed principal |
| Integration | test_processing_workers.py | durable outbox, checkpoint, retry, dead-letter, replay |
| Integration | test_deletion_pipeline.py | raw and derived deletion; no resurrection |
| E2E | analytics.test.cjs + browser automation | opt-in, route/tab/panel, scroll, reload, multi-tab, logout, withdrawal |
| Security | test_analytics_authorization.py | BOLA/IDOR, role/MFA, session isolation, audit |
| Security | fuzz/property tests | payload size/depth/type/rate; no 500 or secret leak |
| Performance | performance/analytics_ingestion.py | 100/500/1000 concurrent; p95/p99 |
| Data quality | test_event_quality.py | missing fields, skew, sequence gaps, duplicates, unknown version |
| Recovery | test_worker_recovery.py | restart and DB outage; checkpoint resume without loss/duplicate |

Use disposable Analytics and Identity DBs only. Never test against production or Market SQLite. Fixtures must cover current/stale/withdrawn consent, valid/revoked sessions, skew boundaries, equal timestamps, delayed batches, sequence gaps, two tabs, reload, semantic IDs and prohibited PII.

## Acceptance

- v0 tests remain green during compatibility window.
- v1 schema has valid and invalid fixtures.
- Client time is preserved but untrusted time is not trusted chronology.
- Same-key/same-payload retry inserts once; same-key/different-payload is explicit conflict.
- Withdrawal racing ingestion leaves no post-withdrawal accepted rows and removes derived subject data.
- Cross-user timeline access denied and audited.
- Cohort suppression remains >=5 with complementary suppression.
- Worker restart resumes idempotently.
- Ingestion latency is independent of loop/feature processing.
- SDK failure never blocks login or core navigation.

Phase 0 is documentation-only; no test is marked PASS. Phase 1 must report exact command, environment, commit SHA, counts, skips and failures.
