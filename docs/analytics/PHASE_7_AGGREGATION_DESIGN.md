# Phase 7 — Aggregation Design

## Read model
The dashboard reads:
- `analytics_feature_materializations`;
- `analytics_feature_values`;
- `analytics_feature_definitions` through the in-code approved registry;
- `analytics_feature_jobs` and `analytics_user_feature_jobs` for aggregate operational health;
- append-only `analytics_audit_logs` for access and query-window audit.

It does not read raw event payloads or timeline rows and does not execute Phase 3–5 detectors.

## Materialization selection
For the selected UTC period, only current materializations are eligible:
- publication status is `published`;
- freshness status is `fresh`;
- `valid_to IS NULL`;
- observation-window end is inside the reporting window;
- the current `COMPUTATION_VERSION` is selected;
- `valid_to IS NULL` and published/fresh status are required;
- migration 015 enforces one current published row per session/scope/entity/computation version, so the dashboard does not run a query-time `DISTINCT ON` sort.

Feature values are joined by materialization ID and filtered by registered feature key. Numeric aggregation is parameterized and limited to the supported feature registry.

## Scope behavior
- Session metrics aggregate current session-scope feature values.
- Page/tab/panel/target breakdowns aggregate the existing per-session semantic-scope materializations. The session UUID prefix is used only inside SQL grouping and is never returned.
- User-scope rollups are deliberately not used for date-filtered metrics because their time window is consented lifetime and historical user PIT is not implemented.

## Privacy
- Each behavioral aggregate counts distinct `owner_user_id` as its cohort denominator.
- A cohort below five distinct users returns a null value and no exact user/session counts.
- Daily and semantic-dimension outputs apply complementary suppression when exactly one cell is hidden.
- Only fixed 7/30/90-day UTC calendar presets are accepted.
- The query-window ledger uses a transaction-scoped PostgreSQL advisory lock. A different overlapping reporting window within 24 hours is rejected globally; same-window section reads are permitted.
- Every successful section read and suppression attempt is appended to the existing audit log.

## Freshness and provenance
Responses include latest materialization time, observation-window data-as-of and maximum source-generation values where available. Feature definition and algorithm versions are returned with each available metric. Partial producer coverage remains marked partial.

## Performance
Migration 015 adds a partial unique index for the current session/scope/entity/computation-version invariant and partial reporting-window indexes on observation-window end and start. No new aggregation table is introduced. The migration fails safely if pre-existing duplicate current rows are found; it does not silently delete or rewrite data. PostgreSQL integration and EXPLAIN evidence are required before final acceptance; no production capacity claim is made from the Phase 6 benchmark.
