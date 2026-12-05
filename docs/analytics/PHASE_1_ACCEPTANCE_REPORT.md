# Phase 1 Acceptance Report

## Execution identity

- Repository: ITMAhDIK/tsetmc_site
- Required branch: database-optimizer
- Starting commit: 3ff06a1efc04128342c3978ea7ff75162d0a300d
- Implementation commit: 00ec3d35f72e959cff583424325a2d7d953de65a
- CI run: 47545866388
- CI URL: https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47545866388
- Final CI conclusion: SUCCESS

All implementation, test, migration, workflow and documentation changes were committed directly to database-optimizer. No other branch was targeted, no new branch was created, and no pull request or merge was created.

## Acceptance evidence

| Criterion | Evidence | Result |
|---|---|---|
| Stable client_event_id across retries | SDK retry test compares exact serialized event bodies | PASS |
| Random client_instance_id stable within runtime | SDK tests | PASS |
| Monotonic client_sequence, starting at 1 | SDK tests and PostgreSQL sequence tests | PASS |
| Occurrence timestamp captured at event creation | SDK payload and retry-preservation tests | PASS |
| Server received_at independent from client time | PostgreSQL integration tests | PASS |
| event_order remains database insertion order | Out-of-order PostgreSQL test confirms delivery order differs from reconstructed order | PASS |
| Delayed/out-of-order event reconstruction | Real PostgreSQL test inserts C, A, B and reconstructs A, B, C | PASS |
| Equal timestamps within one instance | Funnel integration test verifies client_sequence tie-break | PASS |
| Clock-skew detection and preservation | Unit tests for past/future skew and timestamp parsing | PASS |
| Same-payload duplicate retry | PostgreSQL integration test | PASS |
| Changed-payload retry conflict | PostgreSQL integration and v1 API tests | PASS |
| Concurrent duplicate requests | Two concurrent PostgreSQL requests create one row | PASS |
| Idempotency scoped to authenticated user | PostgreSQL integration test with two users | PASS |
| Legacy v0 compatibility | v0 API and legacy event tests | PASS |
| v1 event-level acknowledgement | PostgreSQL API integration test | PASS |
| Partial batch acknowledgement | Browser SDK Node test | PASS |
| Queue bound and retry exhaustion | Browser SDK Node tests | PASS |
| Consent and Identity protections | Existing consent/auth tests and v1 route dependencies | PASS |
| Forward-only migration on fresh database | Migration runner --apply and --check | PASS |
| Migration preserves existing legacy rows | Dedicated second PostgreSQL database migration test | PASS |
| PostgreSQL integration actually executed | PostgreSQL 16.16 CI service | PASS |
| Performance benchmark | Five synthetic ingestion scenarios; zero failed requests | PASS |
| Documentation | Phase 1 audit, implementation, semantics, API, migration, test and acceptance documents | PASS |
| Branch restriction | Branch head and commit ancestry verified on database-optimizer | PASS |

## Test totals

- Browser SDK / SaaS Node tests: 25 passed.
- Analytics unit, PostgreSQL integration and Analytics architecture tests: 80 passed.
- Full repository suite: 625 passed, 5 skipped.
- Failed tests in final CI run: 0.
- Benchmark requests failed: 0.
- Fresh migration and legacy-data migration: both passed.

See PHASE_1_TEST_REPORT.md for commands and benchmark measurements.

## Implemented behavior

- v0 and v1 are accepted at the existing Analytics events API path. v0 remains compatible; v1 carries client_event_id, client_instance_id, client_sequence, client_occurred_at and event_schema_version.
- The server creates received_at and the database creates event_order.
- occurred_at remains the effective analytical timestamp: validated client time when trusted, otherwise received_at.
- The original client time is preserved even when flagged clock_skew_suspect.
- Canonical payload hashing distinguishes duplicate retries from changed-payload conflicts.
- Per-user transaction locking and database uniqueness protect concurrent retries.
- The SDK preserves event identity and time across retries, processes per-event acknowledgements, uses bounded memory and stops automatic retry after eight consecutive failures.
- Existing funnel, repeated-path and individual event-history queries use effective event time and client sequence only within a trusted matching client instance; server receive/insertion order remains the fallback.
- The migration is additive. Existing rows are not assigned invented client times or sequences.

## Remaining limitations

1. The default ±300-second clock-skew threshold is provisional and configurable. Production offset distributions should be reviewed before changing it.
2. Cross-instance chronology remains best-effort; sequence numbers are not globally comparable.
3. The browser queue is memory-only. pagehide attempts a keepalive flush, but unacknowledged events can be lost on reload or close. Persistent storage was deliberately not introduced without a separate privacy/retention review.
4. The benchmark is a 1,000-event-per-scenario synthetic CI baseline. It is not a production capacity guarantee, a soak test or an SLO.
5. The concurrent benchmark uses one user and therefore measures same-user advisory-lock contention. Multi-user concurrency and deployment-network latency still need operational measurement.
6. v0 support remains enabled. Deprecation requires evidence of client adoption and explicit approval.

## Phase 1 status

PASS_WITH_LIMITATIONS

The required implementation, PostgreSQL integration, legacy migration, SDK, idempotency and synthetic performance gates passed in the final CI run. The limitations above are documented and do not invalidate the Phase 1 event-time ingestion foundation.

## Phase 2 readiness

The Phase 1 foundation is ready for Phase 2 development on the same Analytics architecture. Keep the v0 compatibility path, do not introduce guest tracking, and preserve the event-time trust rules. Before production rollout, review the observed clock-offset distribution and decide whether a durable browser queue is justified by reliability requirements and privacy policy.
