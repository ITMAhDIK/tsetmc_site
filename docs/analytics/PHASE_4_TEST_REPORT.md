# Phase 4 — Test Report

## Verified GitHub Actions run

- Workflow run: [47563551996](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47563551996)
- Branch: `database-optimizer`
- Tested commit: `389f695de26c8363859563ccdc69406680cc48dc`
- Conclusion: success.
- Analytics unit + PostgreSQL integration + Analytics architecture tests: **114 passed**.
- Full repository suite: **662 passed, 5 skipped**.
- Fresh Analytics migration path through migration 005: passed.
- Legacy Analytics forward migration path: passed.
- Synthetic detector benchmark at 100, 1,000, 10,000 and 100,000 entries in low/high repetition modes: passed.
- Analytics, Commerce, Identity and the repository's focused microservice integration gates: passed.

## Added Phase 4 coverage

### Unit tests

`tests/analytics_service/test_loop_detection.py` covers:
- registered semantic state normalization and exclusion of URL/metadata;
- stable canonical pattern serialization and SHA-256;
- no-loop and single-revisit behavior;
- exact two-state and three-state repeated cycles;
- two-occurrence candidate versus three-occurrence confirmation;
- page navigation without source provenance remaining ambiguous;
- per-client partitioning and best-effort chronology remaining ambiguous;
- sequence-gap handling;
- automatic tab visibility not becoming explicit user action;
- legacy and clock-skew-suspect exclusion;
- missing timestamp duration nullability;
- candidate/work/input limits;
- cycle rotation identity and nullable tab dimensions.

### PostgreSQL integration

`test_postgres_integration.py` creates a real PostgreSQL fixture with a consented Analytics session, source events, Phase 3 timeline entries, checkpoint and durable Phase 4 job. It executes the real worker, verifies materialized results, deliberately requeues the same generation to check idempotent replacement, verifies self-service retrieval and verifies a second user receives 404. It also verifies retention invalidates stale loop projections while a session remains available for Phase 3 reconstruction.

## Synthetic benchmark results

Runner: GitHub Actions Ubuntu 26.04, Python 3.12.16, PostgreSQL 16.16 available in the CI job. The benchmark is a pure in-process detector benchmark; PostgreSQL query/persistence latency is not included.

| Entries | Low repetition | High repetition |
|---:|---:|---:|
| 100 | 0.0265 s | 0.0081 s |
| 1,000 | 0.0923 s | 0.0678 s |
| 10,000 | 0.8145 s | 0.8486 s |
| 100,000 | 8.5872 s | 9.1374 s |

At 100,000 entries, observed throughput was approximately 11.6k entries/s (low repetition) and 10.9k entries/s (high repetition). The original benchmark measured detector allocation peak; the follow-up benchmark revision includes the input timeline in traced memory and will produce refreshed memory measurements in the next CI run.

These synthetic results are not a production capacity guarantee or SLO.

## Not verified

- Concurrent worker claims and real lease-expiry race.
- Process crash/restart during materialization.
- Consent withdrawal racing a running worker.
- Algorithm-version rebuild and stale-generation races under concurrency.
- PostgreSQL query count, database latency and persistence throughput at 100k entries.
- Real production deployment/supervision and alert delivery.
- Browser-level behavior.

The status is therefore not an unconditional PASS.
