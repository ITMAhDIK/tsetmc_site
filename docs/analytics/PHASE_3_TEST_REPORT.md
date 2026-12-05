# Phase 3 — Test Report

## Verified source and CI

- Tested implementation commit: `f1caff3e6730a1572119be939ea6db917306b2f3`
- Branch: `database-optimizer`
- GitHub Actions run: [#2164 — Python tests](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47559336951)
- Run ID: `47559336951`
- Conclusion: SUCCESS; every workflow step completed successfully.

## Test results

| Test group | Result |
|---|---:|
| Analytics unit + PostgreSQL integration + Analytics architecture tests | 96 passed |
| Frontend Analytics SDK Node tests | 27 passed, 0 failed |
| Commerce PostgreSQL/API tests | 33 passed |
| Identity service tests | 11 passed |
| Market Data + Phases 1–3 integration | 33 passed |
| Ownership/shareholder tests | 31 passed |
| Portfolio/valuation tests | 30 passed |
| Screener/analytics tests | 19 passed |
| Phase 9 readiness/cross-platform tests | 64 passed |
| Full repository suite | **644 passed, 5 skipped** in 31.25s |

The focused groups are separate invocations and must not be added to the full-suite count.

## Migration verification

- Fresh disposable Analytics PostgreSQL database: migrations 001–004 applied and migration history check passed.
- Legacy database initialized at migration 001 with an existing v0 event: forward migration through 004 and migration history check passed; the original event-time fields remained compatible and were not fabricated.
- PostgreSQL version: 16.16.

## Phase 3 behavior covered

- Ingestion enqueues reconstruction work transactionally; it does not call the reconstruction engine.
- Worker claims durable jobs and materializes session, client, navigation, interaction and timeline projections.
- Export start without a correlated completion remains incomplete.
- Timeline retrieval is bounded and paginated; a second user cannot retrieve another user's session.
- Raw metadata and page_path are absent from timeline responses.
- Consent withdrawal removes raw events, pending jobs and derived projections.
- A late-arriving earlier sequence event triggers reprocessing and is inserted into the correct chronological position without duplicate timeline entries.
- Sequence gaps, legacy chronology, clock-skew and cross-instance uncertainty have unit coverage.

## Existing ingestion benchmark (not a timeline benchmark)

The workflow also ran the pre-existing synthetic ingestion benchmark with 1,000 events per scenario and four workers. It is included only as ingestion-path context; it does **not** measure timeline reconstruction throughput or retrieval latency.

| Scenario | Throughput (events/s) | Request P95 (ms) | Request P99 (ms) |
|---|---:|---:|---:|
| Single event | 65.05 | 19.213 | 23.613 |
| Full batch | 898.83 | 58.847 | 59.657 |
| Duplicate-heavy | 2,597.05 | 19.905 | 23.623 |
| Mixed valid/invalid | 849.38 | 60.310 | 154.971 |
| Concurrent ingestion | 954.94 | 215.624 | 216.856 |

These are synthetic CI measurements, not production capacity guarantees.

## Not executed / remaining test gaps

- No Phase 3 reconstruction benchmark was run for 1,000, 10,000 or 100,000 events.
- No dedicated memory/query-count benchmark, concurrent-worker race test or worker process-kill/restart test was run.
- No real-browser test or actual UI performance measurement was run; this limitation was already present in Phase 2.
- The worker's production deployment/supervision is not configured by this repository change; operators must run `python -m analytics_service.reconstruction_worker` with the dedicated Analytics database environment variables.
- No test can validate an inactivity timeout because no product-approved timeout policy exists; the implementation leaves session ends unknown.

## Result

Automated CI is green. Phase 3 is **PASS_WITH_LIMITATIONS**, not an unconditional PASS, because reconstruction-scale performance, operational worker deployment, crash/concurrency behavior and browser-level coverage remain unverified.
