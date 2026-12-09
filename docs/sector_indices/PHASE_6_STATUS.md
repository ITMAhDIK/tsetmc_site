# Phase 6 — Sector Indices dashboard

Branch: `own_index`

## Scope delivered
- Added the Persian `شاخص‌ها` navigation entry to the existing single-page application and registered the route with privacy-minimized page analytics.
- Added an API-backed overview using `GET /api/v1/sector-indices` and `GET /api/v1/sector-indices/rankings`.
- Added summary KPIs, a group table, trading-observation heatmap periods (1/5/20/60/120/240), per-group detail, capitalization/equal-weight price charts, six return windows, and constituent list.
- Added a four-quadrant rotation classification and an interactive SVG RRG-style scatter plot. At Phase 6 it used a cross-sectional proxy; Phase 7 supersedes that proxy with official market-relative strength and suppresses the quadrants until a compatible official benchmark is imported.
- Added empty/error/loading states. No sample values are rendered when the API has no published indices.
- Added responsive dark/light-theme styling and pure data-transform tests.

## Contract and limitations
- All values are read from the Phase 5 API and the existing instrument classification reference file for display labels only.
- Monthly/weekly/quarterly/semiannual/annual heatmap windows use 20/5/60/120/240 trading observations (daily uses 1), not calendar-day arithmetic.
- The current Phase 5 API does not expose a compatible overall market-index series, so a market-index comparison is deliberately not fabricated; the detail view states this.
- The current API read model does not expose a full instrument symbol/name catalogue in its constituent response, so the member list displays instrument codes and stored weights.
- The four-quadrant model is analytical and descriptive, not an official benchmark or a buy/sell signal. Phase 7 replaces the earlier cross-sectional proxy with market-relative classification.
- This phase does not implement Phase 7 advanced metrics (market breadth ranking, concentration, volatility, drawdown, full market-relative strength, or official sector-rotation signals).
- UI integration tests and Phase 0–5 regression tests run in the Phase 6 GitHub Actions workflow. Browser visual QA against a live deployed API and production-data acceptance remain separate gates.

## Acceptance checks
- UI never substitutes illustrative numbers for missing API data.
- Route navigation is internal SPA navigation; no external-domain redirect.
- Empty histories return no heatmap/rotation values rather than fabricated returns.
- Index calculations and Phase 0–5 storage/API contracts remain unchanged.

## CI evidence (2026-12-05)

- GitHub Actions run: https://github.com/ITMAhDIK/tsetmc_site/actions/runs/47526614377
- Branch: `own_index`
- Node tests (dashboard transforms + analytics routing): 18 passed.
- Embedded React JSX parser: passed.
- Frontend integration marker check: passed.
- Phase 0–5 targeted regression suite: 92 passed.
- Total automated assertions across the two test commands: 110 passed, 0 failed.
- This is a controlled CI regression run; it is not browser QA against the deployed production API or full-dataset/live-database acceptance.


## Current readiness-status UI (2026-12-09)

The group overview now carries the status field from the API and displays it in Persian. The API request does not restrict results to legacy `active` rows. Provisional current-snapshot values are explicitly labelled `موقت · نیازمند تأیید`; blocked, unavailable and pending methodology states have separate labels. This is a frontend contract change and still requires current Node/JSX CI plus browser smoke against the deployed API. No production browser session was available during this task.
