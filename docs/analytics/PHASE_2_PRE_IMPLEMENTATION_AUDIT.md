# Phase 2 Pre-Implementation Audit

- Repository: `ITMAhDIK/tsetmc_site`
- Exclusive branch: `database-optimizer`
- Audited starting HEAD: `2aca3edb5da9b999d755b45820064c8223af80e0`
- Phase 1 acceptance: `PASS_WITH_LIMITATIONS`

## Source availability
The branch contains Phase 0 architecture, event contract, event taxonomy, journey model, security/privacy and event schema documents, plus the Phase 1 pre-audit, implementation, event-time semantics, API contract, migration notes, test report and acceptance report. The requested `docs/architecture/USER_JOURNEY_INTELLIGENCE.md` does **not** exist in this branch; no content was inferred from its name.

## Existing frontend architecture
- Main frontend is a React 18 SPA embedded in `docs/index.html` with React UMD and Babel standalone.
- Analytics SDK: `docs/analytics.js`; config: `docs/analytics-config.js`.
- Root App owns route state and calls `TloombergAnalytics.trackPage`.
- Top navigation: Market, Stock, Shareholders, Portfolio, Investor History, Account. Root also has Watchlist and Admin render paths.
- Advanced Screener is embedded in Shareholder Intelligence, not a standalone route.
- No Investor Network or Investor Relationship page is mounted in the audited root app; Investor History is a placeholder, not the Investor Network service.

## Existing SDK
- Phase 1 v1 event IDs, random client-instance UUID, monotonic sequence, client occurrence time, bounded memory queue, stable retry IDs and partial acknowledgements.
- Explicit opt-in; withdrawal disables collectors and clears queue.
- Existing page lifecycle emits navigation, page_view and feature_view.
- Delegated click capture uses developer-authored component/role attributes and tag/role; it does not read text, href or input values.
- Existing scroll capture is document-only at 25/50/75/100.
- Before Phase 2, the SDK route path included the active ticker in `page_path`; backend redacted dynamic segments, but client still transmitted it. Phase 2 changes new stock paths to static `/stock`.

## Existing backend and persistence
- Active endpoint: `POST /analytics/events`, registered through `analytics_service/event_time_api.py`.
- Phase 1 ingestion validates v0/v1 and delegates event-name/field validation to `analytics_service/service.py`.
- Before Phase 2, only `page_view`, `click`, `navigation`, `scroll`, `active_time`, `feature_view` were accepted.
- Migration 001 already has JSONB metadata; migration 002 adds Phase 1 event-time/idempotency fields. Phase 2 reuses the event table and metadata.
- Identity is server-verified; no Identity DB or client-supplied identity is added.

## Actual page inventory
| Page key | Component | Inspected interactive areas | Phase 2 coverage |
|---|---|---|---|
| `market` | `MarketDashboardPage` | market selector, table search/sort/pagination, empty/error states | filter, sort, search submit, pagination click, empty/error, page scroll |
| `stock_detail` | `StockDetailPage` | overview/holders/events/actions/quality tabs; chart event popover | tab view/change, panels, nested scroll |
| `shareholders` | `ShareholderIntelligencePage` | advanced screener, apply, XLSX export | filter apply, export start/outcome |
| `portfolio` | `PortfolioReconstructionPage` | filters, tables, charts, pagination | page lifecycle only |
| `investor_history` | `InvestorHistoryPage` | placeholder panels/search placeholder | page lifecycle only |
| `watchlist` | `WatchlistPage` | symbol input, add/remove, sort | page lifecycle only |
| `account` | `AccountAndPlansPage` | plan/payment preview, phone input | page lifecycle only |
| `admin` | `AdminDashboardPage` | admin summary UI | page lifecycle only |

No Investor Network/Relationship component or standalone Screener route is mounted. The advanced screener is nested under Shareholders.

## Tabs, panels and scroll containers
- Only inspected tablist is Stock Detail: `overview`, `holders`, `events`, `actions`, `quality`.
- Its five conditional tab contents are the panels instrumented here.
- Main document scroll is `page_main`.
- Stock Detail price-chart and ownership-chart event-details popovers are independently scrollable and registered as `stock_chart_container` and `stock_ownership_chart_container`.
- Horizontal scrolling is not vertical scroll depth.

## Gaps and risks
1. Backend allowlist and database event-name CHECK need additive extension.
2. Semantic fields were not previously validated/persisted.
3. Generic click delegation must not infer tabs, filters, searches or exports.
4. Ticker must not be sent in path or semantic ID.
5. Search/form values, visible labels, DOM text, href, filenames and export data remain excluded.
6. Default tab view must not become tab_change.
7. Dynamic rendering and consent withdrawal must not duplicate listeners or continue capture.

## Required changes
- Central semantic registry and strict per-event metadata validation.
- Extend Phase 1 ingestion without changing its envelope, event time, retry or idempotency behavior.
- Add forward-only migration 003; reuse metadata JSONB.
- SDK methods for semantic events, interaction/navigation correlation, nested scroll and state deduplication.
- Instrument only catalogued controls.
- Defer loading_timeout and form_validation_error because no explicit timeout/validation state was found.

## Tests and compatibility
- SDK tests for stable route paths, event IDs, semantic correlation, nested scroll, consent and retry regression.
- Backend tests for event allowlist, required fields, IDs, metadata and private data rejection.
- PostgreSQL tests for migration, persistence, idempotency and API acknowledgement.
- Keep v0 and Phase 1 v1 legacy forms for six existing events accepted; no changes to Phase 1 clock skew or ordering.
- CI has Node tests and disposable PostgreSQL integration; no real-browser runner was found, so real browser tests must be reported NOT RUN.

## Conclusion
Phase 2 can be additive on Phase 1. Coverage is intentionally partial and documented. No Journey Timeline, loop detection, friction scoring, feature store, Investor Network, Ownership, Portfolio, Market Data or index logic is part of this phase.
