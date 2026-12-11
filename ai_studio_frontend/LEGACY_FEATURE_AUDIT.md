# Tloomberg Legacy Capability & UI Audit

This audit maps the previous Tloomberg product to the rebuilt React/TypeScript UI and the existing backend. It is intentionally conservative: a screen is not considered operational merely because it renders or a route exists in source. Runtime hosts, auth, provider credentials, and service data must be configured separately.

## 1. Market Overview (`MarketOverviewPage` — نمای کلی بازار)
- **What it does**: Market summary, market selector, sortable/searchable instrument watch, ownership-change highlights, quick navigation to symbol detail.
- **API endpoints**: `GET /api/v1/market/overview`, `GET /api/v1/market/watch`, `GET /api/v1/stocks/search`.
- **Status**: **Operational when Market and Market Data APIs are reachable**. Search/watch pagination and market filters use backend response data; no market values are generated in the browser.

## 2. Stock Detail (`StockDetailPage` — صفحه نماد)
- **What it does**: Symbol overview, quote/price history, financial KPIs, shareholder ownership, corporate actions, data-quality context, and followed-instrument affordance.
- **API endpoints**: `GET /api/v1/stocks/{symbol}`, `/prices`, `/shareholders`, `/ownership-series`, `/corporate-actions`, `/data-quality`.
- **Status**: **Operational when Market, Market Data and Ownership APIs are reachable**. Missing server fields and price coverage are exposed as missing/unknown rather than inferred.

## 3. Shareholder Intelligence (`ShareholderIntelligencePage` — تحلیل سهام‌داران)
- **What it does**: Shareholder discovery across companies, ownership observations and cross-symbol investigation.
- **API endpoints**: `GET /api/v1/shareholders/search`, `GET /api/v1/shareholders/observation-history`, stock shareholder endpoints.
- **Status**: **Operational when Ownership API is reachable**. Stable identity keys and backend resolution evidence are preserved; display-name deduplication is not performed.

## 4. Advanced Screener (`AdvancedScreenerPanel` — فیلتر پیشرفته)
- **What it does**: Typed AND/OR filter AST, supported financial/ownership conditions, result sorting, paginated query and XLSX export.
- **API endpoints**: `POST /api/v1/screener/query`, `POST /api/v1/screener/export`, saved-filter endpoints where available.
- **Status**: **Operational for backend-supported conditions**. Saved-filter persistence may be blocked in read-only mode and is handled as a backend error, not a local fake save.

## 5. Investor Portfolio Reconstruction (`PortfolioReconstructionPage` — بازسازی پرتفوی)
- **What it does**: Searches investors and reconstructs their reported positions, displaying confirmed/probable/uncertain categories, valuation coverage, historical observations and identity evidence.
- **API endpoints**: `GET /api/v1/portfolios/investors`, `GET /api/v1/portfolios/{investor_id}`, `GET /api/v1/portfolios/{investor_id}/history`.
- **Status**: **Operational when Portfolio API is reachable**. The UI preserves server classification and evidence. It does not treat inferred holdings as confirmed, or claim the reconstructed portfolio is necessarily the investor's complete economic ownership.

## 6. Investor History & Affinity (`InvestorHistoryPage` — تاریخچه و گرایش سرمایه‌گذار)
- **What it does**: Historical portfolio value, reported sector distribution/affinity and chronological disclosure observations.
- **API endpoints**: Portfolio investor/detail/history endpoints.
- **Status**: **Operational when Portfolio API is reachable**. The history tab is independently wired and does not rely on an unconnected placeholder component.

## 7. Investor Network (`InvestorNetworkPage` — شبکه سرمایه‌گذاران)
- **What it does**: Interactive graph of investors connected by observed co-movement in shared stock disclosures, with evidence and methodology context.
- **API endpoints**: `GET /api/v1/investor-network?days=...&limit=...&min_score=...`.
- **Status**: **Operational when Portfolio API/Sidecar is reachable**. The UI displays response-derived nodes and edges and labels co-movement as statistical affinity, not proven control or coordination.

## 8. Legacy Default Watchlist (`WatchlistPage` — دیده‌بان پایه)
- **What it does**: Legacy single default Sidecar watchlist.
- **API endpoints**: `/api/v1/watchlists/default` and symbol mutations.
- **Status**: **Unavailable on public read-only Market deployments**. The UI redirects `/watchlist` to Pro Workspace watchlists instead of repeatedly calling blocked endpoints.

## 9. Pro Workspace (`ProWorkspacePage`, `ProWatchlistPage`)
- **What it does**: User-owned watchlists, followed investors/companies, dossiers, alerts and event inbox.
- **API endpoints**: `/api/v1/workspace/*` using Identity session cookie.
- **Status**: **Requires configured SaaS edge, cookie settings and Pro entitlement**. The Workspace service must enforce authorization. The client uses stable shareholder/instrument identifiers.

## 10. Indices (`IndicesPage` — شاخص‌ها)
- **What it does**: Future sector/group indices interface.
- **API endpoints**: None implemented in the inspected backend.
- **Status**: **Not yet operational**. The page remains an explicit unavailable/integration-ready status screen; no fictional index series are displayed.

## 11. Account, Plans & Payments (`AccountPage` — حساب کاربری)
- **What it does**: Login/session, account preferences, server-driven plans/subscriptions, orders and referral information.
- **API endpoints**: `/api/v1/auth/*`, `/api/v1/account/*`, `/api/v1/plans`, `/api/v1/subscriptions`, `/api/v1/payments/*`, `/api/v1/wallet/referrals`.
- **Status**: **Requires configured Identity/SaaS and Commerce origins**. Phone login requires an active OTP provider; SnapPay/DigiPay checkout must remain unavailable until official provider credentials and verified adapters are installed.

## 12. Admin (`AdminPage` — مدیریت سامانه)
- **What it does**: Operational/admin UI shell.
- **API endpoints**: No baseline unauthenticated admin routes are called by the rebuilt frontend.
- **Status**: **Blocked pending secure server-side admin endpoints and authorization**. The UI does not rely on hiding unprotected admin operations in the browser.

## Cross-cutting production requirements

- Configure actual API host origins; Vite development proxy does not exist in static Pages deployment.
- Ensure exact production origins are in backend CORS allowlists.
- Test HttpOnly session cookies and CSRF behavior from the actual same-site frontend host.
- Do not enable paid features based only on frontend state.
- No secrets belong in client-side `VITE_*` variables.
