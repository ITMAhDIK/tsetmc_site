# Phase 7 — Performance Report

## Status
**NOT YET MEASURED** — no Phase 7 dashboard-specific PostgreSQL performance result is claimed at this point.

## Planned benchmark
`scripts/benchmark_admin_analytics_dashboard.py` runs the same session Feature Store aggregate query used by the dashboard against disposable PostgreSQL at:
- 1,000 sessions / distinct users;
- 10,000 sessions / distinct users;
- 100,000 sessions / distinct users.

For each size it records:
- aggregate query wall time;
- `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` planning and execution time;
- plan node types and buffer activity;
- aggregate result and distinct-user count.

The script requires `ANALYTICS_TEST_DATABASE_URL` and `ANALYTICS_TEST_DATABASE_NAME`, verifies that the connected database name matches the expected disposable Analytics database, and rolls back all synthetic data.

## Phase 6 benchmark boundary
The Phase 6 user-rollup benchmark is not a dashboard benchmark. Its pre-seeded contribution workload does not establish Phase 7 API latency, dashboard aggregation latency, query-plan efficiency, or concurrent admin request capacity.

## Acceptance pending
Record actual CI PostgreSQL version, Python version, runner environment, query timings and query plans after the dashboard benchmark is executed. Do not infer production capacity from CI measurements.
