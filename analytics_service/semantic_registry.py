"""Canonical developer-authored semantic identifiers for the current Tloomberg UI."""
import re
SEMANTIC_ID_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")
PAGE_KEYS = frozenset({"market","stock_detail","shareholders","portfolio","investor_history","watchlist","account","admin"})
TAB_KEYS_BY_PAGE = {"stock_detail": frozenset({"overview","holders","events","actions","quality"})}
PANEL_KEYS_BY_PAGE = {"stock_detail": frozenset({"stock_overview_panel","stock_holders_panel","stock_events_panel","stock_actions_panel","stock_quality_panel"})}
TARGET_IDS = frozenset({
 "nav_market","nav_stock","nav_shareholders","nav_portfolio","nav_investor_history","nav_account","account_menu",
 "stock_tab_overview","stock_tab_holders","stock_tab_events","stock_tab_actions","stock_tab_quality",
 "market_filter_market","market_table_sort","market_search","market_page_previous","market_page_next",
 "market_empty_state","market_error","screener_apply","screener_export",
})
SCROLL_CONTAINER_IDS = frozenset({"page_main","stock_chart_container","stock_ownership_chart_container"})
FILTER_CODES = frozenset({"market","advanced_screener"})
SORT_CODES = frozenset({"symbol","market_value","disclosed_shareholder_count","disclosed_ownership_percent_sum"})
EXPORT_TYPES = frozenset({"xlsx"})
SEMANTIC_EVENT_NAMES = frozenset({
 "tab_view","tab_change","panel_view","filter_apply","sort_change","search_submit","export_start",
 "export_complete","error_view","empty_state_view","loading_timeout","form_validation_error",
})
ALLOWED_EVENT_NAMES = frozenset({
 "page_view","click","navigation","scroll","active_time","feature_view",*SEMANTIC_EVENT_NAMES,
})


EVENT_METADATA_KEYS = {
    "click": frozenset({"source"}),
    "tab_change": frozenset({"source"}),
    "filter_apply": frozenset({"filter_code", "count", "source"}),
    "sort_change": frozenset({"sort_code", "direction", "source"}),
    "search_submit": frozenset({"count", "source"}),
    "export_start": frozenset({"export_type", "source"}),
    "export_complete": frozenset({"result"}),
    "error_view": frozenset({"reason_code", "source"}),
    "empty_state_view": frozenset({"reason_code", "source"}),
    "loading_timeout": frozenset({"reason_code", "source"}),
    "form_validation_error": frozenset({"reason_code", "source"}),
}
