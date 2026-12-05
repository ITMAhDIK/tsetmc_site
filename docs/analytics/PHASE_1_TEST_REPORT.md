# Phase 1 Test Report

## Verified CI execution

- Repository: ITMAhDIK/tsetmc_site
- Branch: database-optimizer
- Implementation commit under test: 00ec3d35f72e959cff583424325a2d7d953de65a
- GitHub Actions run: 47545866388
- Run URL: https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47545866388
- PostgreSQL: 16.16
- Python: 3.12.16
- Runner: Linux x86_64 GitHub-hosted runner

## Test results

| Test group | Result |
|---|---:|
| Browser SDK and SaaS page Node tests | 25 passed, 0 failed, 0 skipped |
| Analytics unit + real PostgreSQL integration + Analytics architecture tests | 80 passed |
| Full repository test suite | 625 passed, 5 skipped |
| Benchmark source compilation | Passed |
| Fresh Analytics database migrations (--apply and --check) | Passed |
| Migration 002 against an existing database with a pre-existing legacy event | Passed |
| Full GitHub Actions job | SUCCESS |

The Analytics PostgreSQL integration suite includes delayed/out-of-order delivery, same-payload duplicate retry, changed-payload conflict, concurrent duplicate requests, user-scoped idempotency, sequence collision, partial batch acceptance, legacy v0 chronology, event-level v1 API acknowledgements, and equal-timestamp funnel ordering by client sequence.

The legacy migration test creates a database with migration 001 and an existing event row, applies migration 002, and verifies that the original occurred_at and received_at remain unchanged while client_occurred_at, client_instance_id and client_sequence remain NULL and the row is marked legacy_unavailable.

## Synthetic PostgreSQL ingestion benchmark

Command:

    python scripts/benchmark_analytics_ingestion.py --events 1000 --workers 4

Each scenario used 1,000 synthetic events. No production user data was used. All scenarios reported zero failed requests.

| Scenario | Requests | Inserted | Duplicates | Rejected | Throughput events/s | Request P50/P95/P99 ms |
|---|---:|---:|---:|---:|---:|---:|
| Single event | 1,000 | 1,000 | 0 | 0 | 60.15 | 16.401 / 17.827 / 20.267 |
| Full batch (50) | 20 | 1,000 | 0 | 0 | 703.79 | 71.095 / 72.942 / 73.130 |
| Duplicate-heavy | 20 | 0 | 1,000 | 0 | 1,656.30 | 29.812 / 32.770 / 35.592 |
| Mixed valid/invalid | 20 | 900 | 0 | 100 | 751.44 | 66.511 / 68.865 / 72.362 |
| Concurrent (4 workers) | 20 | 1,000 | 0 | 0 | 745.94 | 263.373 / 274.557 / 293.206 |

Database transaction latency P50/P95/P99 (ms):

| Scenario | P50 | P95 | P99 |
|---|---:|---:|---:|
| Single event | 8.28 | 9.22 | 10.65 |
| Full batch (50) | 60.99 | 62.48 | 63.03 |
| Duplicate-heavy | 19.46 | 21.92 | 24.33 |
| Mixed valid/invalid | 56.40 | 58.35 | 61.89 |
| Concurrent (4 workers) | 251.53 | 263.23 | 272.91 |

Maximum Python RSS reported by the benchmark: 46,592 KB.

### Benchmark interpretation and limits

- These measurements describe the GitHub-hosted Linux runner and PostgreSQL 16.16 test container only.
- The concurrent scenario intentionally used one authenticated user and therefore includes contention on the per-user transaction advisory lock.
- This is a repeatable synthetic baseline, not a production SLO or proof of production-scale capacity.
- A longer soak test, larger event volume, multi-user concurrency and deployment-network latency remain future operational validation.

## Commands executed

- node --test tests/pages/analytics.test.cjs tests/pages/analytics_phase1.test.cjs tests/pages/saas_pages.test.cjs
- python -m py_compile scripts/benchmark_analytics_ingestion.py
- python scripts/manage_analytics_migrations.py --apply
- python scripts/manage_analytics_migrations.py --check
- python scripts/benchmark_analytics_ingestion.py --events 1000 --workers 4
- python -m pytest -q tests/analytics_service tests/architecture/test_analytics_microservice.py
- Full repository CI test suite, including PostgreSQL integration tests

An earlier CI attempt exposed a Python syntax issue in ingestion.py; it was corrected. A later benchmark attempt exposed a script import-path issue; it was corrected. The final run listed above passed all steps.

## Final test status

No failures remain in the final CI run. The five skips reported by the full repository suite are retained as skips; they are not counted as passing tests. No production-scale performance claim is made.
