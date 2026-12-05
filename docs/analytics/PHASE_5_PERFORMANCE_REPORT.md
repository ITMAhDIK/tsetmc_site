# Phase 5 — Performance Report

## Benchmark design

`scripts/benchmark_analytics_friction.py` creates privacy-safe synthetic Phase 3-shaped timelines at 100, 1,000, 10,000 and 100,000 entries. It runs both low-friction and high-friction scenarios, includes the in-memory input timeline in traced peak memory, and reports detector latency, throughput and finding count.

High-friction data uses many registered semantic targets and bounded three-click clusters; low-friction data contains isolated clicks. No production data is used.

## CI measurement

GitHub Actions run [47573205839](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47573205839), commit `6399f70a5dc36774281b7daa897c493da03d3a6f`, completed successfully on the GitHub-hosted CPython 3.12.16 runner (4 reported CPUs).

| Timeline entries | Scenario | Detector elapsed | Approx. throughput |
|---:|---|---:|---:|
| 100 | low friction | 0.000367 s | 272,633 entries/s |
| 100 | high friction | 0.000452 s | 221,213 entries/s |
| 1,000 | low friction | 0.004268 s | 234,327 entries/s |
| 1,000 | high friction | 0.004704 s | 212,571 entries/s |
| 10,000 | low friction | 0.048526 s | 206,074 entries/s |
| 10,000 | high friction | 0.057339 s | 174,403 entries/s |
| 100,000 | low friction | 0.554276 s | 180,415 entries/s |
| 100,000 | high friction | 0.588942 s | 169,796 entries/s |

All eight synthetic cases completed successfully. The 100,000-entry detector-only runs remained below one second in both scenarios. Peak traced memory including the generated input was 75,162,391 bytes (about 71.7 MiB) for low friction and 75,050,159 bytes (about 71.6 MiB) for high friction.

## Measurement boundaries

The benchmark measures the pure Python detector only. It excludes PostgreSQL retrieval, Phase 4 validation queries, job claiming/leases, evidence persistence, database indexes, network latency and deployment concurrency. It is not end-to-end worker throughput or a production SLO. Peak-memory measurements are emitted by the benchmark; this report does not treat them as production memory sizing.

## Follow-up

A PostgreSQL worker load test with realistic 100,000-entry sessions and production-like concurrency remains an operational gate.
