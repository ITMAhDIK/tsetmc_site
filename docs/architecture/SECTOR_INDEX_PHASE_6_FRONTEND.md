# Sector Index Phase 6 — Frontend Integration

## Scope

Phase 6 connects the independent Sector Index API to the existing Tloomberg browser application. It does not move calculation logic into the browser, change the Phase 5 API contract, or create a new source of truth.

The feature is exposed in the existing application navigation as **شاخص‌های صنایع** and rendered in an embedded, independently maintained page at \`docs/sector-indices.html\`.

## UI capabilities

- List sector index series with server-side index-type, return-type, quality-status, sorting and pagination filters.
- Open a sector detail view and inspect the persisted methodology, base date/value, latest value, daily/monthly/yearly returns, constituent count, coverage and validation status.
- Plot the persisted historical series with Lightweight Charts and show the latest observations in a table.
- Inspect historical constituent membership and stored weights as of the selected latest observation.
- Select multiple sectors and compare their series using the Phase 5 comparison endpoint with base-100, percentage-return or raw-value normalization and daily/weekly/monthly display.
- Rank valid series by the supported performance periods and optional minimum completeness.
- Display missing values as unavailable and invalid/missing observations as chart gaps; the client does not synthesize values.

## Integration and security

- The existing application navigation adds route \`sector-indices\` and embeds the page with the existing \`tloomberg:embedded-height\` message contract.
- The Analytics SDK allow-list includes the new route so page navigation is attributed correctly.
- The browser calls the same-origin \`/api/v1/sector-indices\` gateway route and sends \`credentials: include\`; the Sector Index API continues to enforce Identity session authentication and \`analytics.read\`.
- No bearer token, session cookie, service credential, or user identifier is read from browser storage or embedded in the page.
- The existing \`Caddyfile.saas\` already routes \`/api/v1/sector-indices\` to the independent service and applies the Redis-backed gateway rate limiter. No unrelated gateway route was changed.
- GitHub Pages is a static preview and does not provide the same-origin Sector Index API. The page therefore reports that live API configuration is unavailable there instead of silently attempting an insecure cross-origin request.
- All API requests are read-only. The page has no calculation, publication, worker-control or database-write operation.

## Data semantics

- Sector labels are resolved from the existing \`docs/data/instrument_sectors.json\` registry when available. If a code has no registry label, the UI displays its code rather than inventing a name.
- The Sector Index API currently returns \`sector_name: null\`; the frontend does not imply that the API owns a verified display name.
- Market capitalization, price date, volatility, relative strength and other unavailable fields remain absent or displayed as unavailable.
- Price-return and total-return series remain separate options. A total-return series is not described as validated merely because a definition exists.
- For comparison, the client first resolves each selected sector's persisted \`index_id\` for the chosen comparison type, then calls the multi-sector compare endpoint. It does not reuse an index ID from a different index type.
- Raw values are passed through only when the API confirms identical base dates and values. The API remains responsible for rejecting incomparable raw series.
- History requests are bounded to the API's ten-year limit and 5,000-row maximum.

## Files

- \`docs/sector-indices.html\` — responsive standalone dashboard page.
- \`docs/sector-indices.js\` — authenticated API client and UI interactions.
- \`docs/sector-indices-core.js\` — pure query, API-base and chart-data helpers.
- \`docs/index.html\` — navigation and embedded-page integration.
- \`docs/analytics.js\` — allow-list for the new route.
- \`tests/frontend/sector-indices.test.cjs\` — query, data-gap, routing, security and static integration tests.
- \`tests/pages/analytics.test.cjs\` — route analytics regression.
- \`.github/workflows/python-tests.yml\` — runs the new frontend contract tests in CI.

## Validation

The Phase 0–5 prerequisite runs were green before Phase 6 began:
- Sector Index Phases 0–5 workflow: run \`47218919081\`, all five jobs successful.
- Main Python workflow: run \`47064937430\`, PostgreSQL-backed service tests and complete pytest step successful.
- SaaS security workflow: run \`47064937385\`, security analysis, dependency audit and backup/restore drill successful.

Phase 6 adds Node tests to the main Python workflow. The new frontend is not considered tested until that workflow completes successfully for the Phase 6 commits.

## Deployment boundary

No production deployment, merge to \`main\`, production database modification, or frontend release is performed by this phase.
