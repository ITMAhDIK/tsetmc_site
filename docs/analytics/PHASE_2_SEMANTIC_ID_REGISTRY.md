# Phase 2 Semantic Identifier Registry

All identifiers are developer-authored, stable lowercase snake_case, maximum 80 characters. No ID is derived from labels, DOM text, selectors, URLs or user input.

## Page keys
- market — MarketDashboardPage
- stock_detail — StockDetailPage
- shareholders — ShareholderIntelligencePage (includes Advanced Screener)
- portfolio — PortfolioReconstructionPage
- investor_history — InvestorHistoryPage
- watchlist — WatchlistPage
- account — AccountAndPlansPage
- admin — AdminDashboardPage

No investor_network key is registered because the root frontend does not mount that page.

## Tabs and panels
- stock_detail tabs: overview, holders, events, actions, quality.
- panels: stock_overview_panel, stock_holders_panel, stock_events_panel, stock_actions_panel, stock_quality_panel.

## Target IDs
- Navigation: nav_market, nav_stock, nav_shareholders, nav_portfolio, nav_investor_history, nav_account, account_menu.
- Stock tabs: stock_tab_overview, stock_tab_holders, stock_tab_events, stock_tab_actions, stock_tab_quality.
- Market: market_filter_market, market_table_sort, market_search, market_page_previous, market_page_next, market_empty_state, market_error.
- Advanced screener: screener_apply, screener_export.

## Scroll containers
page_main; stock_chart_container; stock_ownership_chart_container.

## Metadata codes
- filter_code: market, advanced_screener
- sort_code: symbol, market_value, disclosed_shareholder_count, disclosed_ownership_percent_sum
- export_type: xlsx
- direction: asc, desc
- source: user_action, system_action, sdk
- result: success, failure, cancelled

Unknown page/tab/panel/target/container IDs and unknown metadata codes are rejected server-side.
