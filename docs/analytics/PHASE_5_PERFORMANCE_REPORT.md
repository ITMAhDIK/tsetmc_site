# Phase 5 — Performance Report

## Benchmark design

`scripts/benchmark_analytics_friction.py` creates privacy-safe synthetic Phase 3-shaped timelines at 100, 1,000, 10,000 and 100,000 entries. It runs both low-friction and high-friction scenarios, includes the in-memory input timeline in traced peak memory, and reports detector latency, throughput and finding count.

High-friction data uses many registered semantic targets and bounded three-click clusters; low-friction data contains isolated clicks. No production data is used.

## Measurement boundaries

The benchmark measures the pure Python detector only. It excludes PostgreSQL retrieval, Phase 4 validation queries, job claiming/leases, evidence persistence, database indexes, network latency and deployment concurrency. It is not end-to-end worker throughput or a production SLO.

## Results

Pending the first successful CI execution of the Phase 5 benchmark. Record the runner, Python version, per-size timings, throughput, peak traced memory and finding counts here after the run. Do not substitute detector-only measurements for worker/database performance.
