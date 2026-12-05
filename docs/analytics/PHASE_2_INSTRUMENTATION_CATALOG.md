# Phase 2 Instrumentation Catalog

Authoritative inventory of implemented producers; component existence alone does not imply coverage.

## Implemented
| Page | Area | Events | Trigger / context | Privacy |
|---|---|---|---|---|
| market | SPA route | navigation, page_view, feature_view | logical route activation | static page path; no ticker/query |
| market | top navigation/brand | click | registered navigation target activation | target ID only |
| market | market selector | filter_apply | selector changes | filter code only; selected value excluded |
| market | table sorting | sort_change | sortable column activation | registered sort code/direction |
| market | table search | search_submit | Enter with non-empty input | target + interaction ID; query never read |
| market | pagination | click | previous/next activation | target ID only |
| market | empty/error surface | empty_state_view/error_view | stable state after load/error | fixed reason code; no raw exception |
| market | document | scroll | 25/50/75/100 vertical milestones | page_main |
| stock_detail | route | navigation/page_view/feature_view | logical stock route | ticker removed from new SDK path |
| stock_detail | five tabs | tab_view/tab_change | visible tab vs explicit user selection | stable tab keys |
| stock_detail | tab content | panel_view | selected panel becomes visible | panel key only |
| stock_detail | price-chart event-details popover | scroll | nested vertical milestones; reset on day-key lifecycle | stock_chart_container |
| stock_detail | ownership-chart event-details popover | scroll | nested vertical milestones; reset on day-key lifecycle | stock_ownership_chart_container |
| shareholders | advanced screener | filter_apply | explicit run-filter action | filter code only; conditions excluded |
| shareholders | XLSX export | export_start/export_complete | operation starts and succeeds/fails | same interaction ID; no filename/content |
| all registered routes | SPA lifecycle | navigation/page_view/feature_view | route becomes active | page key only |

## Intentionally limited / not instrumented
| Page/area | Status | Reason |
|---|---|---|
| portfolio | page lifecycle only | detailed filters, sorting, pagination, panels deferred |
| investor_history | page lifecycle only | current search panel is placeholder, not a functioning search |
| watchlist | page lifecycle only | add/remove/search/sort adapters deferred |
| account | page lifecycle only | payment UI is preview; no real submission/validation |
| admin | page lifecycle only | detailed controls not individually instrumented |
| shareholder filters | deferred | values/configurations excluded; only explicit advanced screener apply tracked |
| chart hover/drawing/table contents | intentionally not instrumented | high-volume or content-sensitive |
| loading_timeout | deferred | no documented threshold/presented timeout state |
| form_validation_error | deferred | no actual validation outcome contract found |
| Investor Network/Relationship | not applicable | no mounted route/component in audited frontend |
| standalone Screener | not applicable | advanced screener is embedded under Shareholders |

## Tabs and panels
Stock Detail tabs: overview, holders, events, actions, quality. Panels: stock_overview_panel, stock_holders_panel, stock_events_panel, stock_actions_panel, stock_quality_panel. No other tablist was found.

## Registered targets
nav_market, nav_stock, nav_shareholders, nav_portfolio, nav_investor_history, nav_account, account_menu, stock_tab_overview, stock_tab_holders, stock_tab_events, stock_tab_actions, stock_tab_quality, market_filter_market, market_table_sort, market_search, market_page_previous, market_page_next, market_empty_state, market_error, screener_apply, screener_export.

## Registered scroll containers
page_main; stock_chart_container; stock_ownership_chart_container. Horizontal scroll is not vertical depth.

## Evidence limitation
Node SDK tests and backend/PostgreSQL integration tests run in CI. No real-browser runner was found; real browser interactions are NOT RUN. See PHASE_2_TEST_REPORT.md.
