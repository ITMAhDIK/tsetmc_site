# Phase 6 — Performance Report

## Scope and evidence source

The verified Phase 6 performance run is a **PostgreSQL user-rollup stage benchmark**, not a raw-event-to-feature end-to-end benchmark.

- Benchmark: `scripts/benchmark_analytics_user_rollups.py`
- CI run: [47641018179](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47641018179)
- Tested commit: `3e2961ddb5c80bc2aea094128e3d0529769acf6b`
- Database: disposable PostgreSQL test database; the script refuses to run unless the configured database name matches the expected test database.
- Workload: 100, 1,000, 10,000, and 100,000 pre-seeded session contributions for one synthetic user.
- Timed operation: claim and process one user-rollup job after the contribution and aggregate state have been seeded.
- Query plans: `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` for the aggregate-state lookup and distinct-page-dimension lookup.

The CI report does not record benchmark host hardware, PostgreSQL version, memory peak, concurrent-worker throughput, or raw-event ingestion timings. No claim is made for those dimensions.

## Measured results

| Session contributions | Seed time (s) | User rollup (ms) | Aggregate query (ms) | Distinct-dimension query (ms) |
|---:|---:|---:|---:|---:|
| 100 | 0.012366 | 12.399 | 0.014 | 0.036 |
| 1,000 | 0.021665 | 56.772 | 0.022 | 0.032 |
| 10,000 | 0.168228 | 34.342 | 0.021 | 0.040 |
| 100,000 | 1.745098 | 213.463 | 0.021 | 0.038 |

The aggregate-state lookup used an **Index Scan** and the distinct-dimension lookup used an **Index Only Scan** at all four sizes. The values above are the recorded CI measurements; the non-monotonic 1k/10k rollup timings are retained as measured and are not smoothed or extrapolated.

## What this benchmark establishes

- The incremental user-rollup worker completed for each tested contribution count.
- Aggregate state and distinct-page dimension queries used indexed plans in the captured runs.
- The tested workload exercised pre-seeded contribution/state tables and the user-rollup publication path.

It does **not** establish end-to-end event ingestion throughput, timeline reconstruction cost, session materialization cost, peak memory, multi-worker contention, production capacity, or latency under production traffic.

## Operational bounds visible in implementation

- Session timeline reads are bounded at 100,000 rows; exceeding the bound fails the job rather than silently truncating the source.
- User rollup processing is bounded at 100,000 contributed sessions.
- Session job enqueue batches are bounded to 1–1,000 jobs per call.
- User rollup publication waits for required current-generation session contributions and pending reconstruction to complete.
- Generation checks, lease ownership, consent checks, and transactional publication protect the result from stale-source or partial publication.

## Remaining performance work

The following measurements have **not** been demonstrated by this CI matrix and remain separate future validation work:

1. Raw event ingestion through reconstruction, session features, user contribution and final user rollup at 100/1k/10k/100k scale.
2. Dense and sparse session distributions and sessions near the 100,000 timeline-row bound.
3. Concurrent worker throughput, lock contention, lease expiry under load and crash/restart behavior at scale.
4. Peak process/database memory and query-count profiling.
5. Representative production-sized data, production PostgreSQL version/configuration and repeatable hardware metadata.
6. Live production Prometheus scraping and alert delivery.

## Acceptance interpretation

Phase 6 has passed the documented CI PostgreSQL user-rollup benchmark. This report does not convert that result into an end-to-end or production-capacity claim. The accepted limitations and production activation requirements remain recorded in `PHASE_6_ACCEPTANCE_REPORT.md`.
