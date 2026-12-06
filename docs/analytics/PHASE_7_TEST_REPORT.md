# Phase 7 — Test Report

## Current status
Initial backend/API/dashboard integration tests pass on `database-optimizer`. This is implementation progress, not final Phase 7 acceptance.

## CI evidence
- Workflow: [47653238121](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47653238121)
- Tested commit: `db5055869ea20937c653b8d3fe0260abdede0cb4`
- Analytics unit + PostgreSQL integration + Analytics architecture: **207 passed**.
- Full repository suite: **755 passed, 5 skipped**.
- Commerce: 33 passed.
- Identity: 11 passed.
- Market Data + Phases 1–3 integration: 33 passed.
- Ownership: 31 passed.
- Portfolio: 30 passed.
- Screener: 19 passed.
- Focused cross-platform readiness: 64 passed.
- Workflow conclusion: success; no failed steps.

## Phase 7 coverage added
### Unit tests
- Fixed UTC period boundaries and rejection of arbitrary reporting ranges.
- Admin role and `analytics.read` permission checks.
- Enabled and recent MFA checks, including expired and future timestamps.
- k=5 distinct-user suppression and non-leakage of suppressed counts.
- Complementary suppression for a single hidden category/day.
- Unavailable Phase 4 and active-duration features remain unavailable rather than zero.
- Feature version and source-generation provenance for available metrics.

### API tests
All seven routes are exercised with successful aggregate-only responses:
- overview;
- engagement;
- features;
- navigation;
- friction;
- data quality;
- metadata.

Every route is separately tested for non-admin denial and expired-MFA denial. The suite also checks route registration and overlapping-window suppression (409).

### PostgreSQL integration tests
- Real Feature Store session and page-scope materialization reads.
- k=5 enforcement using distinct owner users, not session count.
- Aggregate values and semantic page grouping.
- Session-start daily series.
- All dashboard section builders against PostgreSQL.
- Phase 4 unavailable and Phase 5 candidate-only semantics.
- Append-only audit records for authorization denials.
- Same-window section reads and blocking of overlapping windows.

### Frontend regression
The full repository suite includes the admin-console route-contract test. The Product Analytics tab now references the new Feature Store dashboard endpoints rather than the legacy report endpoints.

## Not yet executed
- Phase 7 browser end-to-end test from consent/event ingestion through the dashboard UI.
- Dedicated PostgreSQL dashboard performance matrix at 1k/10k/100k sessions (benchmark runner is being added).
- Dashboard query contention/load test and production-like concurrency test.
- Full CSRF/CORS, SQL-injection and query-composition security review beyond the current route/authorization/suppression tests.
- Production admin session/MFA integration test against a deployed Identity service.

These are remaining Phase 7 acceptance tasks. The successful Phase 6 benchmark is not a substitute for dashboard-specific performance evidence.
