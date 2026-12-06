# Phase 7 — Performance Report

## Status
**Initial PostgreSQL performance matrix passed.** The performance gate is partially satisfied; concurrent load and production-capacity validation remain open.

## Final benchmark evidence
- CI run: [47656069654](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47656069654)
- Commit: `21c1620e3079f3bf0977da63424388bb69aa4de4`
- PostgreSQL: **16.16**
- Python: **3.12.16**
- Runner: `Linux-7.0.0-1018-aws-x86_64-with-glibc2.43`
- Query settings: transaction-local `work_mem=24MB`; `max_parallel_workers_per_gather=0`.
- Synthetic data is inserted in a transaction and rolled back after measurement.

| Sessions / distinct users | Aggregate query (ms) | Population query (ms) | EXPLAIN execution (ms) | Shared hit / read blocks | Temp read / written blocks |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 2.880 | 1.322 | 2.243 | 74 / 0 | 0 / 0 |
| 10,000 | 23.900 | 9.210 | 25.043 | 783 / 0 | 0 / 0 |
| 100,000 | 308.225 | 102.438 | 352.029 | 7,153 / 717 | 0 / 0 |

At 100k the plan contained Aggregate, Sort, Hash Join and sequential-scan nodes. It performed no temporary-file reads or writes under the bounded per-request memory settings. The current test workload did not demonstrate an Index Scan node; the new partial indexes are present, but their use at larger production cardinalities remains unverified.

## Initial baseline comparison
The pre-optimization 100k run on CI 47653882776 measured:
- aggregate query: 464.501 ms;
- EXPLAIN execution: 492.687 ms;
- temporary blocks: 7,528 read / 7,539 written.

The optimized run measured 308.225 ms and 352.029 ms respectively, with zero temporary blocks. This is an encouraging reduction in the observed workload, but the two runs used different hosted runner platforms (Azure versus AWS), so it is not a controlled hardware A/B comparison.

## What this benchmark establishes
- The dashboard's session Feature Store aggregate query and population query execute against disposable PostgreSQL at 1k/10k/100k sessions.
- The tested query completed without temporary-file spill under the transaction-local memory bound.
- The current-materialization invariant is enforced by migration 015; query-time `DISTINCT ON` deduplication has been removed.
- The benchmark records actual aggregate values and distinct-user counts, not in-memory synthetic calculations.

## What it does not establish
- End-to-end event ingestion through dashboard rendering.
- Concurrent admin request throughput, lock contention or queue impact.
- Performance on production-sized Analytics databases or production hardware/configuration.
- All feature/page/tab/panel aggregation combinations at 100k.
- Live production capacity or SLOs.

## Remaining performance work
1. Run concurrent dashboard API load tests.
2. Benchmark representative long-lived databases with a larger historical population and shorter 7d/30d/90d windows.
3. Capture relation/index names and detailed index-condition evidence for the important plans.
4. Verify memory behavior with several simultaneous dashboard sections.
5. Record production PostgreSQL version/configuration and repeat measurements before production sign-off.

Do not infer production capacity from these CI measurements.
