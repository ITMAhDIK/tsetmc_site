# Phase 4 — Pre-Implementation Audit

## Repository and branch verification

- Repository: `ITMAhDIK/tsetmc_site`
- Exclusive branch: `database-optimizer`
- Starting HEAD observed before Phase 4 writes: `490d448f6813dca697c432737d2ab12948c418e6`
- `main` observed independently at: `0ac5eda9ae46b17af239ad4466692a1516779729`
- The branch comparison reported `database-optimizer` ahead of `main` by 38 commits and 0 behind at audit time.
- No local working tree is available through this GitHub connection; therefore no claim is made about uncommitted local changes. All writes below explicitly name `database-optimizer`.

## Phase 0–3 findings

### Existing projection and worker

- Phase 3 migration: `analytics_service/schema/004_journey_timeline_reconstruction.sql`.
- Canonical projection: `analytics_timeline_entries`, scoped by Analytics session and referencing source events by FK.
- Session projection: `analytics_sessions`; source identity session is a verified Identity session, while Analytics session ID is deterministic UUIDv5.
- Reconstruction engine: `analytics_service/timeline.py`.
- Durable reconstruction outbox and worker: `analytics_reconstruction_jobs`, `analytics_service.reconstruction_worker`.
- Reconstruction checkpoint: `analytics_reconstruction_checkpoints`.
- Timeline APIs are self-scoped and return semantic identifiers, fixed descriptions and chronology metadata, not raw event metadata or page paths.
- Consent withdrawal removes source and derived projections; retention deletes source events and cascades timeline entries.

### Semantic event coverage

- Phase 2 registry: `analytics_service/semantic_registry.py`.
- Registered page, tab, panel, target and scroll-container IDs are developer-authored allow-listed values.
- Phase 2 defines `tab_change` as explicit user selection; `tab_view` is visibility and may be automatic.
- Phase 3 does not persist event metadata/source provenance in timeline entries. It also writes navigation source as `unknown`.
- Therefore page-view/navigation/panel visibility transitions cannot safely be promoted to confirmed user-initiated loops. They may only produce ambiguous observations.
- Phase 2 coverage gaps remain: several routes have lifecycle-only instrumentation, and real-browser validation was not performed.

### Chronology and boundaries

- Client sequence is comparable only within one client instance.
- Phase 3 groups one Analytics session per verified Identity session; it does not apply the proposed 30-minute inactivity boundary because that policy remains unapproved.
- Phase 3 timeline ordering across client instances is best-effort or ambiguous. Phase 4 partitions sequences by client instance and never interleaves them.
- Legacy v0 events have no fabricated client instance or sequence and are excluded from confirmed sequence analysis.
- Sequence gaps, clock-skew-suspect and ambiguous entries are not silently repaired.

### Phase 3 limitations retained

The Phase 3 acceptance report is `PASS_WITH_LIMITATIONS`. It records no dedicated 1k/10k/100k reconstruction benchmark, incomplete worker crash/restart/concurrency recovery coverage, and no browser-level verification. Phase 4 does not claim those gates are closed.

## Phase 4 implementation risks and decisions

1. Confirmed loops are restricted to repeated states whose observations are `tab_change` events, the only Phase 2 event explicitly defined as a user selection and retained in Phase 3.
2. Page-level routes without source provenance can be candidates only as `ambiguous`, never confirmed.
3. Different client instances are partitioned and their outputs are `ambiguous`; no cross-instance chronology is inferred.
4. Analysis is within one Analytics session only. Cross-session identity linking is deferred.
5. The detector is bounded to 100,000 timeline entries, pattern length 8, 500 candidates and 1,000,000 work units by default.
6. Phase 4 is an additive projection and never updates Phase 3 timeline rows.
7. No frontend or admin view is added; the self-service API is the only inspection surface in this phase.

## Files introduced

- `analytics_service/loop_detection.py`
- `analytics_service/loop_worker.py`
- `analytics_service/schema/005_behavioral_loop_detection.sql`
- `tests/analytics_service/test_loop_detection.py`
- Phase 4 PostgreSQL integration coverage in `test_postgres_integration.py`
- `scripts/benchmark_analytics_loops.py`
