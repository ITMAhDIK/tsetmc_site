# Phase 7 — Performance Report

## Status

**CI concurrency and connection-pool gate passed.** The performance gate is still not a production-capacity sign-off.

## Dashboard SQL benchmark

- CI run: [47655575655](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47655575655)
- PostgreSQL: 16.16
- Python: 3.12.16
- Query settings: transaction-local work_mem=24MB; max_parallel_workers_per_gather=0.
- Synthetic data is inserted in a transaction and rolled back after measurement.

| Sessions / distinct users | Aggregate query (ms) | Population query (ms) | EXPLAIN execution (ms) | Shared hit / read blocks | Temp read / written blocks |
|---:|---:|---:|---:|---:|---:|
| 1,000 | 2.880 | 1.322 | 2.243 | 74 / 0 | 0 / 0 |
| 10,000 | 23.900 | 9.210 | 25.043 | 783 / 0 | 0 / 0 |
| 100,000 | 308.225 | 102.438 | 352.029 | 7,153 / 717 | 0 / 0 |

At 100k the plan used aggregate, sort, hash join and sequential-scan nodes. It performed no temporary-file reads or writes under the bounded per-request memory settings. The current workload did not demonstrate an Index Scan node; partial-index use at larger production cardinalities remains unverified.

## Concurrent dashboard API and pool benchmark

- CI run: [47666961589](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47666961589)
- Requests: 28 across the seven dashboard sections.
- Concurrency: 12 workers.
- PostgreSQL pool maximum: 2 connections.
- Result: all normal requests succeeded; deliberate pool exhaustion returned HTTP 503; requests succeeded again after connection leases were released.

| Metric | Measured latency |
|---|---:|
| API p50 | 44.64 ms |
| API p95 | 58.08 ms |
| API p99 | 61.15 ms |

These measurements use the FastAPI application and real PostgreSQL pool against disposable CI PostgreSQL. They include the API dependency/aggregation path but are not a deployed-network benchmark. Do not interpret them as production SLOs.

## Initial baseline comparison

The pre-optimization 100k run on CI 47653882776 measured:
- aggregate query: 464.501 ms;
- EXPLAIN execution: 492.687 ms;
- temporary blocks: 7,528 read / 7,539 written.

The optimized run measured 308.225 ms and 352.029 ms respectively, with zero temporary blocks. This is an encouraging reduction in the observed workload, but the two runs used different hosted runner platforms, so it is not a controlled hardware A/B comparison.

## What this evidence establishes

- The dashboard aggregate and population queries execute against disposable PostgreSQL at 1k/10k/100k sessions.
- The tested aggregate query completed without temporary-file spill under the transaction-local memory bound.
- 28 dashboard requests completed under 12-way concurrency with a two-connection pool.
- Pool exhaustion fails closed with a bounded 503 and recovers after leases are returned.
- API p50/p95/p99 were measured and recorded.
- Migration 015 enforces the current-materialization invariant; query-time DISTINCT ON deduplication has been removed.

## What it does not establish

- Capacity at production traffic levels or a high-concurrency stress envelope.
- Performance on production-sized Analytics databases or production hardware/configuration.
- All feature/page/tab/panel aggregation combinations at 100k.
- Live production capacity, availability or SLO compliance.
- Production scrape and alert delivery.

## Remaining performance work

1. Repeat the load matrix at higher concurrency and representative production cardinalities.
2. Benchmark representative long-lived databases with 7d/30d/90d reporting windows.
3. Capture relation/index names and detailed index-condition evidence for important plans.
4. Verify memory behavior with several simultaneous dashboard sections under higher concurrency.
5. Repeat measurements against the deployed staging/production-like PostgreSQL configuration before production sign-off.

Do not infer production capacity from these CI measurements.
