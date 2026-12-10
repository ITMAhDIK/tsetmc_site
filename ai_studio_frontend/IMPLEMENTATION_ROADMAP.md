# Tloomberg — Implementation Roadmap & Verification Matrix

## Execution Phases

- **Phase 0 — Audit & Architecture**: Inspect `ITMAhDIK/tsetmc_site`, verify every `/api/v1/*` contract, and write `LEGACY_FEATURE_AUDIT.md`, `API_INTEGRATION_MAP.md`, `PRODUCT_ARCHITECTURE.md`, and `IMPLEMENTATION_ROADMAP.md`.
- **Phase 1 — Design System & App Shell**: Configure `@fontsource/vazirmatn`, dual Light/Dark CSS token system with `@custom-variant dark`, RTL-safe table/numeric utilities, pure formatters + `node:test` unit tests, centralized API client, AppContext, RTL Sidebar Shell, Top Command Bar, Global Symbol Search (`⌘K`), and Account/Preferences Drawer.
- **Phase 2 — Core Market Modules**: Implement `MarketOverviewPage` and `StockDetailPage` with lazy-loaded TradingView Lightweight Charts (Candlestick/Area/Ownership Series + Event Markers), `BASIS_FA` shareholder groups, corporate actions, and data quality panels.
- **Phase 3 — Investor Intelligence Modules**: Implement `ShareholderIntelligencePage`, visual `AdvancedScreenerPanel` (12 validated fields + `AND`/`OR` + XLSX export), `PortfolioReconstructionPage`, `InvestorHistoryPage` (historical value curve + sector affinity & rotation), and `InvestorNetworkPage` (Cytoscape.js interactive graph + evidence panel).
- **Phase 4 — Personal & Pro Workspaces**: Implement `WatchlistPage` (default SQLite), `ProWorkspacePage` (followed entities, investor dossiers, alert rules & events), and `ProWatchlistPage` (multi-list Pro watchlists).
- **Phase 5 — Indices, Account & Admin**: Implement `IndicesPage` (explicit unavailable/development state), `AccountPage` (plans, phone validation, disabled payment gateway disclosure), and `AdminPage` (server-auth gated operational console with 501 actions disabled).
- **Phase 6 — Verification & Polish**: Run `node:test` unit tests, `compile_applet`, `lint_applet`, and headless Chromium Playwright verification across desktop (`1440×900`) and mobile (`390×844`) in both Dark and Light themes.

---

## Feature Verification Matrix

| Legacy Module / Capability | Status | Verification Notes |
|---|---|---|
| Market Overview (`/api/v1/market/overview`, `/market/watch`) | Implemented & Tested | Verified sorting, search, market tabs, pagination, navigation |
| Global Stock Search (`/api/v1/stocks/search`) | Implemented & Tested | Top bar & `⌘K` search with keyboard navigation |
| Stock Detail & OHLCV Charts (`/api/v1/stocks/{symbol}/*`) | Implemented & Tested | TradingView Lightweight Charts, ownership series, markers, corporate actions, data quality |
| Identity-Resolved Shareholder Groups (`group_key`, `BASIS_FA`) | Implemented & Tested | Preserves backend grouping without name-based merging |
| Shareholder Intelligence (`/api/v1/shareholders/search`, `/observation-history`) | Implemented & Tested | Multi-filter search, person portfolio inspector, per-symbol history |
| Advanced Screener (`/api/v1/screener/query`, `/export`) | Implemented & Tested | 12 backend fields, `AND`/`OR` conditions, XLSX export |
| Investor Portfolio Reconstruction (`/api/v1/portfolios/*`) | Implemented & Tested | Confirmed/Probable/Uncertain tiers, as-of date, history ledger, identity evidence |
| Investor History & Sector Affinity | Implemented & Tested | Dedicated analytical workspace with value curve, sector rotation & timeline |
| Investor Network (`/api/v1/investor-network`) | Implemented & Tested | Cytoscape.js graph, `sqlite_sidecar` verification, neighborhood focus & methodology |
| Basic Watchlist (`/api/v1/watchlists/default`) | Implemented & Tested | Autocomplete add, sort, remove, read-only error handling |
| Pro Workspace (`/api/v1/workspace/*`) | Implemented & Tested | Multi-watchlists, follow star, investor dossiers, alerts; company dossier 501 handled |
| Indices (`شاخص‌ها`) | Implemented (Explicit Unavailable State) | No backend API yet; displays transparent development status without fake charts |
| Account & Subscriptions (`/api/v1/auth/*`, `/wallet/referrals`) | Implemented & Tested | Iranian phone validation, SnappPay/DigiPay preview disabled per backend state |
| Administration (`/api/v1/admin/*`) | Implemented & Tested | Server-side auth aware; 501 ingestion & identity-resolve actions remain disabled |
