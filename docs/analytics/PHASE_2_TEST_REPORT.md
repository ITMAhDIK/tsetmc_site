# Phase 2 Test Report

## Verified GitHub Actions result

- Repository: `ITMAhDIK/tsetmc_site`
- Branch: `database-optimizer`
- Source commit tested: `3972405fe9bd8d2c6a08447e134e07a3ba80ca08`
- Workflow: **Python tests**, run #2142
- Run: https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47551890364
- Job: `pytest` — **SUCCESS**
- Full repository suite: **634 passed, 5 skipped in 32.71s**

## Focused test evidence

| Test group | Result |
|---|---:|
| Browser Analytics SDK / SaaS Node test suite | 27 passed, 0 failed, 0 skipped |
| Node syntax validation for `docs/analytics.js` and `docs/analytics-config.js` | PASS |
| Analytics service + Analytics architecture tests | 89 passed |
| Commerce tests | 33 passed |
| Identity tests | 11 passed |
| Market Data + Phases 1–3 integration | 33 passed |
| Ownership + shareholder contracts | 31 passed |
| Portfolio + valuation contracts | 30 passed |
| Analytics/Screener contracts | 19 passed |
| Phase 9 readiness and cross-platform integration | 64 passed |
| Complete repository suite, including PostgreSQL integration | 634 passed, 5 skipped |

The focused groups above are separate CI commands and are not additive to the full-suite count.

## PostgreSQL migration and compatibility

- Fresh disposable Analytics database: migrations `001_analytics_core`, `002_event_time_ingestion` and `003_semantic_ui_instrumentation` were applied successfully; the migration manager reported three migrations recorded.
- Existing legacy Analytics database: seeded an existing legacy `page_view`, then applied migrations 002 and 003; migration manager again reported three migrations recorded. The legacy event remained present and retained legacy-unavailable event-time semantics rather than receiving fabricated client timestamps.
- Migration history and checksums passed.
- CI PostgreSQL version: 16.16.

## Synthetic ingestion benchmark

The CI benchmark used a disposable PostgreSQL database and 1,000 synthetic events per scenario. All scenarios reported zero failed requests.

| Scenario | Throughput (events/s) | Request P50 (ms) | Request P95 (ms) | Request P99 (ms) |
|---|---:|---:|---:|---:|
| Single event | 66.99 | 13.474 | 16.120 | 39.080 |
| Full batch | 857.32 | 58.891 | 60.454 | 63.379 |
| Duplicate-heavy | 2,281.94 | 22.384 | 23.457 | 23.767 |
| Mixed valid/invalid | 848.17 | 54.275 | 59.617 | 140.888 |
| Concurrent, 4 workers | 920.18 | 212.938 | 228.375 | 241.716 |

The mixed scenario inserted 900 events and rejected 100 intentionally invalid events. The duplicate-heavy scenario acknowledged 1,000 duplicates. Environment: Python 3.12.16, PostgreSQL 16.16, GitHub-hosted Linux runner. These numbers are a synthetic CI baseline only, not a production-capacity guarantee or a browser/UI performance benchmark.

## Coverage limitations not covered by the green CI result

| Area | Status |
|---|---|
| Real-browser route/tab/nested-scroll tests | NOT RUN — no browser automation runner in the inspected workflow |
| Actual frontend interaction performance | NOT RUN |
| Production-scale / soak benchmark | NOT RUN |
| Portfolio, Investor History, Watchlist, Account and Admin semantic interactions | Lifecycle-only coverage |
| Investor Network route | Not present in the inspected frontend |
| `loading_timeout` and `form_validation_error` producers | Deferred |

Expected append-only guard errors appeared in negative PostgreSQL tests; the CI job itself completed successfully. GitHub also emitted a Node.js 20 action deprecation warning; it did not fail the job.

## Conclusion

The full automated repository CI suite passed on source commit `3972405fe9bd8d2c6a08447e134e07a3ba80ca08`. This confirms the tested SDK, Analytics/PostgreSQL integration, migrations, legacy-data upgrade path and the listed repository integration gates. It does **not** establish real-browser behavior, production UI performance, or production-scale capacity.
