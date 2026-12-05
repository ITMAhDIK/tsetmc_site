# Phase 0 — Event Taxonomy and Naming

## Naming

Use lowercase snake_case, stable semantic names and explicit schema versions. Event names describe what happened, not visible page labels. Distinguish human action from system consequence with source metadata or producer identity. Never infer a human action from an automatic route update.

| Event | Meaning / trigger | Producer | Required semantic data | Never collect |
|---|---|---|---|---|
| page_view | route/page becomes active | SDK/router | page_key, navigation_id | URL query/title |
| navigation | logical route navigation starts/commits | router | page_key, navigation_id | history contents |
| tab_view | tab becomes visible, regardless of cause | UI adapter | page_key, tab_key | visible label |
| tab_change | user explicitly selects another tab | UI adapter | tab_key, target_id, interaction_id | auto-selected tab as user action |
| panel_view | semantic panel becomes visible | UI adapter | panel_key | panel text |
| click | user activates instrumented control | SDK/UI | target_id | text, href, form value |
| feature_view | named feature surface shown | UI adapter | feature key/page key | user content |
| filter_apply | user applies supported filter | feature adapter | target_id, allowlisted filter code | free-text filter |
| sort_change | user changes sort | feature adapter | target_id, sort code | cell contents |
| search_submit | user submits search | search adapter | target_id, result code/count | typed query |
| export_start | user starts export | export adapter | target_id, export type | export content |
| export_complete | export succeeds/fails | export adapter | interaction_id, result | filename/content |
| scroll | threshold crossed in named container | SDK/UI | container ID, depth | raw high-frequency stream |
| active_time | bounded foreground duration | SDK | duration_ms | background dwell/keystrokes |
| error_view | sanitized error shown | UI adapter | reason_code | raw stack/secrets |
| empty_state_view | semantic empty state rendered | UI adapter | target_id, reason_code | private record data |
| loading_timeout | loading exceeds threshold | UI adapter | target_id, reason_code | request URL/payload |
| form_validation_error | validation fails | UI adapter | target_id, reason_code | field value/body |
| rage_click | derived repeated clicks on same target | worker | target_id, algorithm version | raw pointer stream |
| dead_click | derived click without defined outcome | worker | target_id, algorithm version | arbitrary DOM inspection |

## Legacy compatibility

Current code accepts only page_view, click, navigation, scroll, active_time and feature_view. Preserve these names. New events are target additions and must not be emitted before API/schema/test support. Do not silently map tab_change to click.

## Human vs system

Human tab selection emits tab_change with source=user_action. Default tab initialization emits tab_view/system_action, not tab_change. Automatic refresh, background worker, delayed rendering or personalization must not masquerade as a click. rage_click and dead_click are worker classifications, not raw browser events.

## Metadata

Initial safe common codes: source, result, reason_code and bounded numeric count. Each event has a strict metadata schema. No arbitrary objects, text, URL, selector, field value or label.
