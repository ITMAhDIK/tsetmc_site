# Phase 5 — Performance Report

## Benchmark design

`scripts/benchmark_analytics_friction.py` creates privacy-safe synthetic Phase 3-shaped timelines at 100, 1,000, 10,000 and 100,000 entries. It runs both low-friction and high-friction scenarios, includes the in-memory input timeline in traced peak memory, and reports detector latency, throughput and finding count.

High-friction data uses many registered semantic targets and bounded three-click clusters; low-friction data contains isolated clicks. No production data is used.

## CI measurement

GitHub Actions run [47567700726](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47567700726), commit `e6079dfa6e1fbe99d9cb59dfbee74fe48eddc504`, completed successfully on the GitHub-hosted Ubuntu 26.04 / CPython 3.12.16 runner.

| Timeline entries | Scenario | Detector elapsed | Approx. throughput |
|---:|---|---:|---:|
| 100 | low friction | 0.000704 s | 142,045 entries/s |
| 100 | high friction | 0.000735 s | 136,054 entries/s |
| 1,000 | low friction | 0.004652 s | 214,961 entries/s |
| 1,000 | high friction | 0.005118 s | 195,389 entries/s |
| 10,000 | low friction | 0.052943 s | 188,880 entries/s |
| 10,000 | high friction | 0.059636 s | 167,684 entries/s |
| 100,000 | low friction | 0.569062 s | 175,727 entries/s |
| 100,000 | high friction | 0.640153 s | 156,213 entries/s |

All eight synthetic cases completed successfully. The 100,000-entry detector-only runs remained below one second in both scenarios.

## Measurement boundaries

The benchmark measures the pure Python detector only. It excludes PostgreSQL retrieval, Phase 4 validation queries, job claiming/leases, evidence persistence, database indexes, network latency and deployment concurrency. It is not end-to-end worker throughput or a production SLO. Peak-memory measurements are emitted by the benchmark; this report does not treat them as production memory sizing.

## Follow-up

A PostgreSQL worker load test with realistic 100,000-entry sessions and production-like concurrency remains an operational gate.
