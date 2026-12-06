# Phase 7 — Test Report

## Latest CI evidence

- Latest workflow: [47657009212](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47656069654)
- Commit: `80f67bc2468d6d4200f38e1fb3cedb30c658c17f`
- Workflow conclusion: **success**; no failed steps.
- Analytics unit + PostgreSQL integration + Analytics architecture: **217 passed**.
- Full repository suite: **765 passed, 5 skipped**.
- Commerce: 33 passed.
- Identity: 11 passed.
- Market Data + Phases 1–3 integration: 33 passed.
- Ownership: 31 passed.
- Portfolio: 30 passed.
- Screener: 19 passed.
- Focused cross-platform readiness: 64 passed.
- Playwright browser checks: Phase 5 telemetry browser test passed; Phase 7 admin-dashboard browser test passed.

## Phase 7 coverage

### Unit tests
- UTC period presets and invalid reporting-period rejection.
- Admin role and `analytics.read` permission checks.
- Enabled and recent MFA checks, including expired and future timestamps.
- k=5 distinct-user suppression and non-leakage of suppressed counts.
- Complementary suppression for a single hidden category/day.
- Unavailable Phase 4 and active-duration features remain unavailable rather than being represented as zero.
- Feature version and source-generation provenance for available metrics.

### API and security tests
All seven dashboard routes are exercised independently:
- overview;
- engagement;
- features;
- navigation;
- friction;
- data quality;
- metadata.

Each route is tested for aggregate-only success, non-admin denial, and expired-MFA denial. Tests also cover overlapping-window suppression (HTTP 409), authorization-denial audit records, and absence of user/session/source-event identifiers in responses.

### PostgreSQL integration tests
- All seven dashboard API routes execute through FastAPI against real disposable PostgreSQL, not only direct builder calls.
- API-level denial auditing and overlapping-window HTTP 409 behavior are verified against PostgreSQL.
- Real Feature Store session and page-scope materialization reads.
- k=5 enforcement using distinct owner users, not session count.
- Aggregate values and semantic page grouping.
- Session-start daily series.
- All dashboard section builders against PostgreSQL.
- Phase 4 unavailable and Phase 5 candidate-only semantics.
- Append-only audit records for authorization denials.
- Same-window section reads and blocking of overlapping windows.
- Migration 015 current-materialization uniqueness invariant.

### Browser test
`tests/browser/phase7_admin_dashboard.spec.cjs` opens the real `docs/saas/admin.html` page with Playwright and deterministic mocked API responses. It verifies:
- superadmin session and verified-MFA console entry;
- independent endpoint calls for all six visible dashboard panels;
- shared reporting-period selection;
- rendering of available, suppressed and unavailable states;
- visible handling of a 403 API response;
- mobile viewport rendering;
- no rendering of internal user/session identifiers.

This is a browser-level frontend/API-contract test with mocked API responses. It is not a full live-stack test from telemetry ingestion through real Identity and Analytics services.

## Remaining tests
- Full Phase 0–7 end-to-end test against live local Identity and Analytics services, starting from synthetic consent/event ingestion.
- Concurrent dashboard request/load test and connection-pool contention test.
- Broader repeated-query and cross-panel differencing review for all dashboard dimensions.
- Production-like admin session/MFA integration test against the deployed Identity service.
- API p50/p95/p99 latency and frontend performance under concurrent dashboard requests.
