# Phase 0 — Performance and Scalability

## Current configured bounds (not capacity claims)

- HTTP body 64 KiB; event batch 1–50.
- Default 600 events/user/minute; configurable 60–10,000.
- Analytics DB pool default min 1/max 8; max <=100; timeout 5s.
- Identity introspection timeout 3s and response cap 64 KiB.
- Retention default 365 days, configurable 30–730; poll default 3600s.
- Aggregate cohort minimum 5.

These are code/configuration bounds, not measured throughput.

## Workload separation

Ingestion performs Identity auth, consent check, schema validation, bounded rate limit and transactional append only. It must not synchronously build journeys, loops, features or heavy reports. Use durable queue/outbox and independent workers. Reports use bounded aggregate projections; timelines use cursor pagination and statement timeout.

## Measure

Track events/sec and payload bytes, active users, batch distribution, concurrency, transaction latency, pool wait, lock time, WAL/index write amplification, queue depth/oldest age, worker throughput/retries, timeline rows scanned, report freshness, retention duration and vacuum impact.

## Benchmark matrix

| Scenario | Load | Measurements |
|---|---|---|
| Baseline | 100 concurrent users | p50/p95/p99 latency, throughput, errors, DB CPU/IO |
| Medium | 500 concurrent users | pool wait, lock time, backlog growth |
| Stress | 1000 concurrent users | saturation, rejected requests, recovery |
| Large batches | 50 events / near body cap | parse/insert time, memory, WAL |
| Large timelines | high-event session | rows scanned, p95/p99, cursor stability |
| Repeated paths | high cardinality and long sequences | CPU, memory, worker duration |
| Worker recovery | restart mid-batch | duplicate outputs, checkpoint loss, backlog drain |
| DB interruption | temporary outage | errors, queue behavior, recovery lag |
| Retention | large expired dataset | lock/WAL/vacuum/deletion verification |

Run only on disposable production-like staging. Define numeric acceptance/SLOs after baseline and business review; no capacity is guaranteed without benchmark.

## Optimization policy

Batch writes; bounded transactions; calculate total connections as process count × pool max; add indexes only after EXPLAIN (ANALYZE, BUFFERS); consider partitioning only after measured retention cost and global idempotency design; precompute common aggregates; use cursor pagination, max time range and query timeout; bounded worker concurrency; backpressure instead of unbounded memory.
