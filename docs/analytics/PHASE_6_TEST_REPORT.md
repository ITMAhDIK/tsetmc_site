# Phase 6 — Test Report

## Coverage added and verified

### User-level Feature Store and incremental rollups

PostgreSQL coverage verifies:

- Session publication creates/replaces the user's session contribution and enqueues a generation-aware user rollup.
- User rollup waits for current Phase 3 timeline and Phase 5 friction source generations.
- Incremental aggregate state updates on contribution insert, replacement, and deletion.
- Reference-counted page/tab/panel/session-start-day membership remains correct when contributions are replaced or removed.
- Maximum timeline and friction source generations are recomputed when a contribution carrying the prior maximum is replaced or deleted.
- Consent withdrawal removes user-level derived materializations, jobs, and dependent session projections.

### Point-in-time and late-arrival behavior

- `calculate_session_features` excludes occurrences after `as_of`.
- `known_at` excludes events whose server receive time is later than the knowledge cutoff.
- `test_phase3_late_event_requeues_and_rebuilds_same_projection_idempotently` verifies delayed event delivery rebuilds the same projection idempotently.
- `test_phase0_to_phase6_real_event_to_feature_store_pipeline` verifies the user rollup becomes stale on a new Phase 3 generation, waits for the replacement session contribution, and publishes a fresh rollup.
- The same end-to-end test verifies that a late-arriving click is excluded before its receive time and included after the receive-time cutoff. The point-in-time response is ephemeral and does not mutate the published materialization.

### Concurrency, lease loss, crash recovery, and backfill

PostgreSQL integration tests cover:

- Concurrent session and user job claims with `FOR UPDATE SKIP LOCKED`.
- Reclaiming expired session and user worker leases.
- Rejecting session feature publication after lease loss.
- Rejecting user rollup publication after its lease expires.
- Injected user-rollup publication failure: the transaction leaves no partial materialization; a replacement worker reclaims the expired lease and successfully publishes.
- Backfill interruption/resume from its durable cursor checkpoint.

### Metrics and alerting

- The metrics endpoint requires its dedicated bearer token and exports only aggregate worker/backlog/staleness gauges; it does not expose user or session identifiers.
- Prometheus scrapes `analytics-api:8000` independently from `saas-api:8000`, using a separate Analytics metrics credential file.
- Dedicated alerts cover target-down, queue backlog/age, failed jobs, expired leases, and stale materializations.
- CI runs `promtool check config` against the production Prometheus config and both mounted rule files, with temporary CI-only credential files.

## PostgreSQL performance matrix

CI run 47641018179 executed `scripts/benchmark_analytics_user_rollups.py` against disposable PostgreSQL with 100, 1,000, 10,000, and 100,000 pre-seeded session contributions. Times below are the measured user-rollup processing time; they are not full raw-event ingestion-to-feature times.

| Session contributions | Seed time (s) | User rollup (ms) | Aggregate query (ms) | Distinct-dimension query (ms) |
|---:|---:|---:|---:|---:|
| 100 | 0.012366 | 12.399 | 0.014 | 0.036 |
| 1,000 | 0.021665 | 56.772 | 0.022 | 0.032 |
| 10,000 | 0.168228 | 34.342 | 0.021 | 0.040 |
| 100,000 | 1.745098 | 213.463 | 0.021 | 0.038 |

The aggregate state lookup used an **Index Scan** and the distinct-dimension lookup used an **Index Only Scan** at all four sizes. Query plans were captured using `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)`. These are CI disposable-database measurements, not production capacity guarantees.

## CI execution

- Repository: `ITMAhDIK/tsetmc_site`
- Branch: `database-optimizer`
- Tested commit: `3e2961ddb5c80bc2aea094128e3d0529769acf6b`
- Workflow: [Python tests — run 47641018179](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47641018179)
- Analytics unit + PostgreSQL integration + Analytics architecture: **163 passed**.
- Full repository suite: **711 passed, 5 skipped**.
- Independent Analytics migrations and legacy migration compatibility: passed.
- Phase 6 PostgreSQL user-rollup benchmark: passed.
- Prometheus configuration/rule validation: passed.
- No failed CI steps.

## Remaining scope limitations

- User-level historical `as_of`/`known_at` snapshots are not implemented; user-level reads return the current consented-lifetime rollup.
- Phase 4 loop-derived features remain unavailable while its upstream methodology/acceptance gate is blocked.
- Phase 5 currently contributes only limited repeated-click candidate evidence; this is not a confirmed failure classification.
- Producer-dependent active-time and interaction measures retain partial/unavailable quality where telemetry coverage is incomplete.
- The performance matrix is synthetic and focused on the user-rollup stage, not a full end-to-end 100k raw-event workload.
- Live production Prometheus scrape and alert delivery remain to be verified after production secret and network configuration.

These limitations are reflected in the Phase 6 acceptance report; they are not hidden by the passing test suite.
