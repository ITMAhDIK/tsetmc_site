"""Central, immutable-in-code registry of approved Phase 6 feature definitions."""
from __future__ import annotations

from analytics_service.feature_store.models import FeatureDefinition


def _d(key, group, scope, dtype, description, formula, sources, aggregation,
       *, nullable=False, policy="zero_only_with_complete_source_coverage"):
    return FeatureDefinition(
        feature_key=key, feature_group=group, entity_scope=scope, data_type=dtype,
        description=description, calculation_definition=formula,
        source_requirements=tuple(sources), time_window="identity_session",
        aggregation_method=aggregation, nullable=nullable,
        availability_policy=policy, algorithm_version="behavioral-features-v1",
        definition_version=1, privacy_classification="pseudonymous_behavioral",
        introduced_at="2026-12-06",
    )


_DEFINITIONS = (
    _d("session_navigation_count", "navigation", "session", "integer",
       "Count of observed navigation events in the reconstructed session.",
       "COUNT(timeline.event_name = navigation)", ("phase3.timeline.v1",), "count"),
    _d("session_unique_page_count", "navigation", "session", "integer",
       "Distinct registered page keys observed in the session.",
       "COUNT(DISTINCT timeline.page_key)", ("phase3.timeline.v1", "phase2.page_registry"), "distinct_count"),
    _d("session_unique_tab_count", "navigation", "session", "integer",
       "Distinct registered tab keys observed in the session.",
       "COUNT(DISTINCT timeline.tab_key)", ("phase3.timeline.v1", "phase2.tab_registry"), "distinct_count"),
    _d("session_unique_panel_count", "navigation", "session", "integer",
       "Distinct registered panel keys observed in the session.",
       "COUNT(DISTINCT timeline.panel_key)", ("phase3.timeline.v1", "phase2.panel_registry"), "distinct_count"),
    _d("session_navigation_transition_count", "navigation", "session", "integer",
       "Observed semantic state transitions, partitioned by client instance.",
       "SUM(adjacent semantic states differ within one client instance)", ("phase3.timeline.v1", "phase2.semantic_registry"), "sum"),
    _d("session_navigation_path_length", "navigation", "session", "integer",
       "Number of eligible semantic navigation observations; not an intent measure.",
       "COUNT(eligible page_view/navigation/tab_change/panel_view observations)", ("phase3.timeline.v1", "phase2.semantic_registry"), "count"),
    _d("session_repeated_state_count", "navigation", "session", "integer",
       "Adjacent repeated semantic states within one client instance.",
       "COUNT(adjacent eligible semantic states equal)", ("phase3.timeline.v1", "phase2.semantic_registry"), "count"),
    _d("session_feature_view_count", "adoption", "session", "integer",
       "Count of observed feature_view events; does not prove successful use.",
       "COUNT(timeline.event_name = feature_view)", ("phase3.timeline.v1", "phase2.feature_view_producer"), "count"),
    _d("session_feature_interaction_count", "engagement", "session", "integer",
       "Count of explicit action events retained in the timeline.",
       "COUNT(click/tab_change/filter_apply/sort_change/search_submit/export_start)", ("phase3.timeline.v1", "phase2.action_producers"), "count"),
    _d("session_active_duration_seconds", "engagement", "session", "integer",
       "Active foreground duration derived from trusted active_time source evidence.",
       "SUM(trusted active_time duration_ms) / 1000", ("phase3.timeline.v1", "active_time_duration_projection"),
       "sum", nullable=True, policy="unavailable_without_active_duration_in_phase3_projection"),
    _d("session_repeated_click_burst_count", "friction", "session", "integer",
       "Count of Phase 5 repeated-click candidates; not confirmed failures.",
       "COUNT(valid Phase5 repeated_click_burst findings where classification=candidate)", ("phase5.friction.v1",), "count",
       policy="unavailable_without_current_phase5_generation"),
    _d("session_friction_occurrence_count", "friction", "session", "integer",
       "Total repeated-click candidate occurrences across valid Phase 5 findings.",
       "SUM(finding.occurrence_count) for current-generation repeated_click_burst candidates", ("phase5.friction.v1",), "sum",
       policy="unavailable_without_current_phase5_generation"),
    _d("session_unique_friction_target_count", "friction", "session", "integer",
       "Distinct targets with valid Phase 5 repeated-click candidate findings.",
       "COUNT(DISTINCT finding.target_id)", ("phase5.friction.v1",), "distinct_count",
       policy="unavailable_without_current_phase5_generation"),
    _d("target_repeated_click_burst_count", "friction", "target", "integer",
       "Candidate repeated-click findings for one registered semantic target.",
       "COUNT(valid Phase5 repeated_click_burst findings grouped by target_id)", ("phase5.friction.v1", "phase2.target_registry"), "count",
       policy="unavailable_without_current_phase5_generation"),
    _d("page_feature_view_count", "adoption", "page", "integer",
       "Observed feature_view events grouped by registered page key.",
       "COUNT(feature_view) GROUP BY page_key", ("phase3.timeline.v1", "phase2.page_registry"), "count"),
    _d("tab_view_count", "adoption", "tab", "integer",
       "Observed tab_view events grouped by registered tab key.",
       "COUNT(tab_view) GROUP BY tab_key", ("phase3.timeline.v1", "phase2.tab_registry"), "count"),
    _d("panel_view_count", "adoption", "panel", "integer",
       "Observed panel_view events grouped by registered panel key.",
       "COUNT(panel_view) GROUP BY panel_key", ("phase3.timeline.v1", "phase2.panel_registry"), "count"),
    _d("session_search_submit_count", "discovery", "session", "integer",
       "Observed search submissions; query text is never stored.",
       "COUNT(search_submit)", ("phase3.timeline.v1", "phase2.search_submit_producer"), "count"),
    _d("session_search_success_count", "discovery", "session", "integer",
       "Successful search outcomes; unavailable without a correlated outcome producer.",
       "COUNT(search_submit with explicit correlated successful result)", ("phase2.search_outcome_producer",), "count",
       nullable=True, policy="unavailable_missing_search_outcome_producer"),
    _d("session_search_zero_result_count", "discovery", "session", "integer",
       "Zero-result search outcomes; unavailable without a correlated outcome producer.",
       "COUNT(search_submit with explicit zero-result outcome)", ("phase2.search_outcome_producer",), "count",
       nullable=True, policy="unavailable_missing_search_outcome_producer"),
    _d("session_filter_apply_count", "discovery", "session", "integer",
       "Observed explicit filter applications; values are not collected.",
       "COUNT(filter_apply)", ("phase3.timeline.v1", "phase2.filter_apply_producer"), "count"),
    _d("session_sort_change_count", "discovery", "session", "integer",
       "Observed explicit sort changes.",
       "COUNT(sort_change)", ("phase3.timeline.v1", "phase2.sort_change_producer"), "count"),
    _d("session_export_start_count", "discovery", "session", "integer",
       "Observed export starts; does not imply completion.",
       "COUNT(export_start)", ("phase3.timeline.v1", "phase2.export_start_producer"), "count"),
    _d("session_export_complete_count", "discovery", "session", "integer",
       "Observed export completion events.",
       "COUNT(export_complete)", ("phase3.timeline.v1", "phase2.export_complete_producer"), "count"),
    _d("session_confirmed_loop_count", "loops", "session", "integer",
       "Confirmed loop detections; blocked pending Phase 4 acceptance.",
       "COUNT(valid current-generation Phase 4 confirmed loops)", ("phase4.loop.v1",), "count",
       nullable=True, policy="ambiguous_source_phase4_acceptance_blocked"),
    _d("session_loop_candidate_count", "loops", "session", "integer",
       "Candidate loop detections; blocked pending Phase 4 acceptance.",
       "COUNT(valid current-generation Phase 4 candidate loops)", ("phase4.loop.v1",), "count",
       nullable=True, policy="ambiguous_source_phase4_acceptance_blocked"),
    _d("session_loop_occurrence_count", "loops", "session", "integer",
       "Loop occurrences; blocked pending Phase 4 acceptance.",
       "COUNT(valid current-generation Phase 4 occurrences)", ("phase4.loop.v1",), "count",
       nullable=True, policy="ambiguous_source_phase4_acceptance_blocked"),
    _d("session_unique_loop_pattern_count", "loops", "session", "integer",
       "Distinct loop patterns; blocked pending Phase 4 acceptance.",
       "COUNT(DISTINCT valid Phase 4 pattern_hash)", ("phase4.loop.v1",), "distinct_count",
       nullable=True, policy="ambiguous_source_phase4_acceptance_blocked"),
    _d("session_loop_duration_seconds", "loops", "session", "number",
       "Loop duration; blocked pending Phase 4 acceptance.",
       "SUM(valid Phase 4 loop duration)", ("phase4.loop.v1",), "sum",
       nullable=True, policy="ambiguous_source_phase4_acceptance_blocked"),
    _d("session_repeated_navigation_pattern_count", "loops", "session", "integer",
       "Repeated navigation patterns; blocked pending Phase 4 acceptance.",
       "COUNT(valid Phase 4 repeated navigation patterns)", ("phase4.loop.v1",), "count",
       nullable=True, policy="ambiguous_source_phase4_acceptance_blocked"),
)

FEATURE_DEFINITIONS = {item.feature_key: item for item in _DEFINITIONS}
for _item in _DEFINITIONS:
    _item.validate()
if len(FEATURE_DEFINITIONS) != len(_DEFINITIONS):
    raise RuntimeError("duplicate_feature_key")


def get_definition(feature_key: str) -> FeatureDefinition:
    try:
        return FEATURE_DEFINITIONS[feature_key]
    except KeyError:
        raise KeyError("unknown_feature_key") from None


def list_definitions() -> list[dict]:
    return [
        {
            "feature_key": d.feature_key, "feature_group": d.feature_group,
            "entity_scope": d.entity_scope, "data_type": d.data_type,
            "description": d.description, "calculation_definition": d.calculation_definition,
            "source_requirements": list(d.source_requirements), "time_window": d.time_window,
            "aggregation_method": d.aggregation_method, "nullable": d.nullable,
            "availability_policy": d.availability_policy, "algorithm_version": d.algorithm_version,
            "definition_version": d.definition_version,
            "privacy_classification": d.privacy_classification,
            "introduced_at": d.introduced_at, "deprecated_at": d.deprecated_at,
        } for d in sorted(_DEFINITIONS, key=lambda x: x.feature_key)
    ]
