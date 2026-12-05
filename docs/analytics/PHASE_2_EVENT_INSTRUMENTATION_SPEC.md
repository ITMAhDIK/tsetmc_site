# Phase 2 — Semantic UI Event Instrumentation Specification

## Contract
Additive extension of Phase 1 `event_schema_version=1`; no endpoint or event-time envelope change. Client continues to send event ID, client-instance UUID, monotonic sequence and client occurrence time. Server still assigns received time, event order, verified identity and effective occurrence time. Legacy v0 and existing Phase 1 v1 forms for the six legacy event types remain accepted. New semantic event types require their event-specific fields.

## Raw event vocabulary
Existing: `page_view`, `navigation`, `click`, `scroll`, `active_time`, `feature_view`.
Added: `tab_view`, `tab_change`, `panel_view`, `filter_apply`, `sort_change`, `search_submit`, `export_start`, `export_complete`, `error_view`, `empty_state_view`, `loading_timeout`, `form_validation_error`.
`rage_click` and `dead_click` are derived-only and rejected as raw browser events.

## Semantic fields
- `page_key`, `tab_key`, `panel_key`, `target_id`, `scroll_container_id`: registered lowercase snake_case IDs, maximum 80 characters.
- `navigation_id`: UUID for one logical route navigation, shared by navigation and page_view.
- `interaction_id`: UUID for one meaningful user action and correlated outcomes.

## Event-specific contract
| Event | Required fields | Metadata |
|---|---|---|
| page_view/navigation | page_key + navigation_id for Phase 2 producer | none |
| tab_view | page_key, tab_key | optional interaction context |
| tab_change | page_key, tab_key, target_id, interaction_id | source=user_action |
| panel_view | page_key, panel_key | optional interaction context |
| click | page_key + target_id for semantic click | none |
| filter_apply | page_key, target_id | optional filter_code/source |
| sort_change | page_key, target_id | sort_code/direction/source |
| search_submit | page_key, target_id, interaction_id | source only; never query text |
| export_start | page_key, target_id, interaction_id | export_type |
| export_complete | page_key, target_id, same interaction_id | result=success/failure/cancelled |
| scroll | page_key, scroll_container_id, milestone depth | 25/50/75/100 only |
| error_view/empty_state_view | page_key, target_id | optional reason_code |
| loading_timeout/form_validation_error | page_key, target_id | optional reason_code; no producer until a real UI state exists |

Legacy active_time, feature_view and legacy click retain their existing semantics.

## Metadata allowlist
Flat scalar fields only: source `user_action|system_action|sdk`; result `success|failure|cancelled`; reason_code lowercase semantic code max 40; count integer 0..1,000,000; filter_code `market|advanced_screener`; sort_code `symbol|market_value|disclosed_shareholder_count|disclosed_ownership_percent_sum`; direction `asc|desc`; export_type `xlsx`. Maximum 12 properties and 4 KiB. Nested objects, unknown keys/codes and free text are rejected.

## Lifecycle
Default tab emits tab_view, never tab_change. Explicit selection emits tab_change with user_action source; subsequent tab_view and panel_view share interaction ID. Search submission creates an interaction ID without reading the query. Export start and actual result share one interaction ID. Automatic refresh/background work is not a user action. State events deduplicate per navigation. Scroll is vertical, container-relative and milestone-only.

## Privacy and persistence
No arbitrary DOM text, innerText, textContent, labels, href, full URL, query/fragment, form/input values, search terms, clipboard, private record identifiers, filenames, exported content, credentials, cookies, tokens or identity claims. Semantic fields are nullable relational columns; existing JSONB metadata is reused and bounded. No new event store or Identity DB dependency.


## Per-event metadata key restrictions

The server and SDK additionally enforce the event-specific key matrix: tab_change accepts source; filter_apply accepts filter_code/count/source; sort_change accepts sort_code/direction/source; search_submit accepts count/source; export_start accepts export_type/source; export_complete accepts result; sanitized state-view events accept reason_code/source. Other events accept no metadata keys. Values remain subject to the enum, type, and size constraints above.
