# Phase 7 — Test Report

## Latest CI evidence

- Workflow: [47666961589](https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47666961589)
- Commit: 5524ae0db577b7bcf79f6ad4d18c7753062bd4c8
- Workflow conclusion: **success**; no failed steps.
- Analytics unit + PostgreSQL integration + architecture: **219 passed, 2 skipped**.
- Full repository suite: **767 passed, 7 skipped**.
- Commerce: 33 passed.
- Identity: 11 passed.
- Market Data + Phases 1–3 integration: 33 passed.
- Ownership: 31 passed.
- Portfolio: 30 passed.
- Screener: 19 passed.
- Focused cross-platform readiness: 64 passed.
- Concurrent dashboard load acceptance: **1 passed**.
- Live Identity-to-dashboard end-to-end acceptance: **1 passed in 16.42s**.

## Live end-to-end path

The dedicated acceptance test starts the actual Identity and Analytics FastAPI applications as separate HTTP services against separate disposable PostgreSQL databases. It does not replace the Identity dependency with a mocked principal.

The test performs:

1. Creates disposable superadmin and visitor accounts in the test Identity database.
2. Authenticates the admin and visitors through the real Identity login endpoint.
3. Enrolls and verifies TOTP through the actual MFA setup, confirmation and verification endpoints.
4. Confirms the Identity introspection response contains the superadmin role, analytics.read permission, enabled MFA and a recent session verification.
5. Sends consent and versioned page_view / feature_view events through the real Analytics HTTP API for four distinct users.
6. Runs the actual timeline reconstruction and Feature Store workers against PostgreSQL.
7. Calls all seven dashboard API sections. For the four-user cohort, metric and metadata side channels are suppressed.
8. Adds the fifth user and verifies the aggregate becomes available at k=5.
9. Verifies an overlapping 7d query after the 30d view is rejected with HTTP 409.
10. Opens the actual admin HTML in Chromium. All six visible dashboard panels fetch their data from the live Identity and Analytics services; no Phase 7 panel response is mocked.
11. Ages the admin session's MFA verification by 20 minutes and verifies HTTP 403; revokes the session and verifies HTTP 401.

The unrelated top-level admin summary shell endpoint is stubbed for the browser test; the six Phase 7 dashboard panel endpoints are live.

## Privacy and differencing coverage

- k=5 is based on distinct owner users, not session count.
- Four-user cohorts suppress metric values, data timestamps, latest publication timestamps, availability state and source-generation metadata.
- Complementary suppression is tested across page, tab, panel and target dimensions. When one small group is suppressed and only one peer would otherwise remain visible, that peer is suppressed too.
- The same-window dashboard sections are independently exercised.
- An overlapping reporting window is denied with HTTP 409.
- Responses are checked for owner, session and source-event identifiers.

## Concurrent API and connection-pool test

The dedicated load test sends 28 requests across all seven dashboard sections with 12 concurrent workers and a PostgreSQL connection pool capped at two connections. It measures API p50/p95/p99, deliberately exhausts the pool, verifies a bounded 503 response, releases the leases and verifies recovery.

Measured latency is recorded in PHASE_7_PERFORMANCE_REPORT.md.

## Browser coverage

The live browser test uses Chromium against the real docs/saas/admin.html page and live Phase 7 API responses. It verifies all six visible panels, successful API responses, dashboard rendering, mobile viewport visibility and the absence of internal identifiers/session tokens in rendered content.

The existing deterministic mocked browser-contract test remains in place for 403 and unavailable/suppressed-state rendering.

## Phase 6 boundary

Accepted Phase 6 limitations remain unchanged. Phase 7 does not reimplement or reinterpret Phase 3–6 behavior, and unavailable Phase 4 / Phase 5 / telemetry-dependent features remain unavailable or partial as previously accepted.
