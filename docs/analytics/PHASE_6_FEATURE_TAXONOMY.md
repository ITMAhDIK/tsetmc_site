# Phase 6 — Behavioral Feature Taxonomy

## Status and principle
The initial implementation deliberately materializes only measures supported by the Phase 3 projection and the current Phase 2 producer inventory. A registered definition is not proof of available evidence. Unsupported families are returned as unavailable with a reason; they are never coerced to zero.

## Implemented from Phase 3
- Navigation: session_navigation_count, session_unique_page_count, session_unique_tab_count, session_unique_panel_count, session_navigation_transition_count, session_navigation_path_length, session_repeated_state_count.
- Adoption: session_feature_view_count, page_feature_view_count, tab_view_count, panel_view_count.
- Engagement: session_feature_interaction_count.
- Discovery: session_search_submit_count, session_filter_apply_count, session_sort_change_count, session_export_start_count, session_export_complete_count.
- Friction: session_repeated_click_burst_count, session_unique_friction_target_count and target_repeated_click_burst_count, only from a completed current-generation Phase 5 projection with candidate classification.

## Explicitly unavailable or deferred
- Active duration: Phase 3 timeline entries do not retain active_duration_ms. Session elapsed span is not substituted.
- Search success and zero-result counts: no correlated search outcome producer is available.
- Loop features: Phase 4 acceptance is BLOCKED; all loop feature definitions are unavailable with phase4_acceptance_blocked.
- Feature-level feature adoption: no independent stable feature_id is retained in the Phase 3 projection.
- User-level longitudinal features: not materialized in this initial slice; verified user rollups, consent withdrawal deletion and retention integration remain an acceptance blocker.
- Interaction density, time-to-first-interaction and active-time coverage: deferred where required active-time evidence is absent.
- Dead-click, validation, failed-search, filter friction, loading delay and abandonment: not produced by Phase 5 and not synthesized.

## Semantics
- A page view is not feature use; feature_view is a view signal, not successful completion.
- A click or action is not proof of successful completion.
- Repeated-click findings remain candidate / low and do not imply technical failure.
- Counts are based on unique Phase 3 timeline source rows; raw events are not read by this feature engine.
