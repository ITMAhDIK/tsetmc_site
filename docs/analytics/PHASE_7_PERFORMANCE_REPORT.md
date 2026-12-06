# Phase 7 — Performance Report

## Initial baseline — optimization required

The first dashboard-specific PostgreSQL benchmark completed on CI run [47653882776](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47653882776), using PostgreSQL **16.16**, Python **3.12.16**, and an Ubuntu 26.04 Azure x86_64 runner.

| Sessions / distinct users | Query wall time (ms) | EXPLAIN execution (ms) | Shared hit blocks | Shared read blocks | Temp read / written blocks |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 4.149 | 3.498 | 74 | 0 | 0 / 0 |
| 10,000 | 34.655 | 37.655 | 783 | 0 | 0 / 0 |
| 100,000 | 464.501 | 492.687 | 7,182 | 816 | 7,528 / 7,539 |

At 100k, the initial plan included sequential scans, a sort/unique step for query-time materialization deduplication, and substantial temporary-file activity. This is a demonstrated optimization target, not a production-capacity guarantee.

## Optimization status
Migration 015 and a revised aggregate query have been added to enforce the Phase 6 current-materialization invariant, remove query-time `DISTINCT ON`, and use partial reporting-window indexes. The current API/benchmark applies transaction-local `work_mem=24MB` and disables per-query parallel workers to bound memory use across concurrent dashboard sections. A second benchmark run is required before deciding whether the optimization is sufficient.

## Benchmark method
`scripts/benchmark_admin_analytics_dashboard.py` runs the same session Feature Store aggregate query used by the dashboard against disposable PostgreSQL at:
- 1,000 sessions / distinct users;
- 10,000 sessions / distinct users;
- 100,000 sessions / distinct users.

For each size it records:
- aggregate query wall time;
- user-population query wall time;
- `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` planning and execution time;
- plan node types and buffer activity;
- aggregate result and distinct-user count.

The script requires `ANALYTICS_TEST_DATABASE_URL` and `ANALYTICS_TEST_DATABASE_NAME`, verifies that the connected database name matches the expected disposable Analytics database, and rolls back all synthetic data.

## Phase 6 benchmark boundary
The Phase 6 user-rollup benchmark is not a dashboard benchmark. Its pre-seeded contribution workload does not establish Phase 7 API latency, dashboard aggregation latency, query-plan efficiency, or concurrent admin request capacity.

## Acceptance pending
The post-optimization benchmark must record the same environment, timings, query plans, index usage and buffer/temp activity. Do not infer production capacity from CI measurements.
