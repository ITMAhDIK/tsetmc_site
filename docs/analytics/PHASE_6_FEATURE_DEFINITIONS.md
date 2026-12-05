# Phase 6 — Feature Definitions

Definitions are centralized in analytics_service/feature_store/registry.py. Keys use lowercase snake_case. Current definition version is 1 and algorithm version is behavioral-features-v1. Database rows are immutable for a given key/version; formula changes require a new version.

| Feature key | Scope | Formula / semantics | Source |
|---|---|---|---|
| session_navigation_count | session | Count navigation events | Phase 3 timeline |
| session_unique_page_count | session | Count distinct registered page_key | Phase 3 + page registry |
| session_unique_tab_count | session | Count distinct registered tab_key | Phase 3 + tab registry |
| session_unique_panel_count | session | Count distinct registered panel_key | Phase 3 + panel registry |
| session_navigation_transition_count | session | Adjacent semantic state changes within one client instance and contiguous sequence | Phase 3 |
| session_navigation_path_length | session | Eligible page_view/navigation/tab_change/panel_view observations | Phase 3 |
| session_repeated_state_count | session | Adjacent equal semantic states within one client instance and contiguous sequence | Phase 3 |
| session_feature_view_count | session | Count feature_view events; view is not usage/completion | Phase 3 |
| session_feature_interaction_count | session | Count click/tab_change/filter_apply/sort_change/search_submit/export_start | Phase 3 |
| session_search_submit_count | session | Count search_submit; query text is never stored | Phase 3 |
| session_filter_apply_count | session | Count filter_apply; filter values are not stored | Phase 3 |
| session_sort_change_count | session | Count sort_change | Phase 3 |
| session_export_start_count | session | Count export_start | Phase 3 |
| session_export_complete_count | session | Count export_complete | Phase 3 |
| page_feature_view_count | page | Count feature_view by registered page_key | Phase 3 |
| tab_view_count | tab | Count tab_view by registered tab_key | Phase 3 |
| panel_view_count | panel | Count panel_view by registered panel_key | Phase 3 |
| session_repeated_click_burst_count | session | Count current-generation Phase 5 repeated_click_burst candidate findings | Phase 5 |
| session_friction_occurrence_count | session | Sum occurrence_count across those candidate findings | Phase 5 |
| session_unique_friction_target_count | session | Distinct target_id among those candidate findings | Phase 5 |
| target_repeated_click_burst_count | target | Candidate findings grouped by target_id within the session | Phase 5 |

The following definitions are intentionally unavailable: session_active_duration_seconds (missing duration in Phase 3 projection), session_search_success_count and session_search_zero_result_count (missing correlated outcome producer), and six Phase 4 loop measures (Phase 4 acceptance BLOCKED). Their availability and reason codes are emitted explicitly.

The full registry contains source requirements, aggregation method, nullability, availability policy, privacy classification, introduction date and versions. No arbitrary SQL or user-defined formulas are accepted.
