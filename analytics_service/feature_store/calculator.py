"""Deterministic calculations over the Phase 3 timeline projection only."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from analytics_service.feature_store.registry import FEATURE_DEFINITIONS
from analytics_service.semantic_registry import (
    PAGE_KEYS, TAB_KEYS_BY_PAGE, PANEL_KEYS_BY_PAGE, TARGET_IDS,
)

ACTION_EVENTS = frozenset({
    "click", "tab_change", "filter_apply", "sort_change", "search_submit", "export_start",
})
NAVIGATION_EVENTS = frozenset({"page_view", "navigation", "tab_change", "panel_view"})


class FeatureInputError(ValueError):
    pass


def _trusted_rows(rows, as_of, known_at):
    eligible, excluded = [], 0
    for row in rows:
        at = row.get("effective_event_time")
        received = row.get("received_at")
        if not isinstance(at, datetime) or at.tzinfo is None:
            excluded += 1
            continue
        if as_of is not None and at > as_of:
            continue
        if known_at is not None:
            if not isinstance(received, datetime) or received.tzinfo is None or received > known_at:
                continue
        if row.get("entry_status") != "observed" or row.get("chronology_status") in {
            "ambiguous", "incomplete", "clock_skew_suspect", "legacy_unavailable",
        }:
            excluded += 1
            continue
        eligible.append(row)
    return eligible, excluded


def _registered(row):
    page, tab, panel, target = (
        row.get("page_key"), row.get("tab_key"), row.get("panel_key"), row.get("target_id")
    )
    if page is not None and page not in PAGE_KEYS:
        return False
    if tab is not None and (page is None or tab not in TAB_KEYS_BY_PAGE.get(page, frozenset())):
        return False
    if panel is not None and (page is None or panel not in PANEL_KEYS_BY_PAGE.get(page, frozenset())):
        return False
    if target is not None and target not in TARGET_IDS:
        return False
    return True


def _state(row):
    return (row.get("page_key"), row.get("tab_key"), row.get("panel_key"))


def _value(value, key, *, status="available", reason=None, quality_status="valid",
           eligible=0, excluded=0, missing_sources=0, generations=None, notes=()):
    definition = FEATURE_DEFINITIONS[key]
    return {
        "value": value, "value_type": definition.data_type if status == "available" else "null",
        "availability_status": status, "reason_code": reason,
        "quality": {
            "status": quality_status,
            "eligible_observation_count": eligible,
            "excluded_observation_count": excluded,
            "missing_source_count": missing_sources,
            "coverage_ratio": None, "coverage_denominator": None,
            "notes": list(notes),
        },
        "source_generations": dict(sorted((generations or {}).items())),
        "definition_version": definition.definition_version,
        "algorithm_version": definition.algorithm_version,
    }


def calculate_session_features(rows, *, session_id: str, as_of: datetime | None = None,
                               known_at: datetime | None = None,
                               source_generations: dict[str, int] | None = None,
                               session_status: str = "open_unknown",
                               reconstruction_status: str = "trusted") -> dict:
    """Calculate a point-in-time session snapshot without inventing session end or active time.

    as_of limits occurrence time. known_at additionally limits server receive time,
    distinguishing what happened from what had arrived and could have been known.
    """
    for cutoff in (as_of, known_at):
        if cutoff is not None and cutoff.tzinfo is None:
            raise FeatureInputError("point_in_time_cutoff_must_be_timezone_aware")
    ordered = sorted(rows, key=lambda r: (
        str(r.get("client_instance_id") or ""),
        r.get("client_sequence") if r.get("client_sequence") is not None else 2**63,
        r.get("event_order", 0), r.get("id", 0),
    ))
    time_eligible, excluded = _trusted_rows(ordered, as_of, known_at)
    eligible = [r for r in time_eligible if _registered(r)]
    excluded += len(time_eligible) - len(eligible)
    by_instance = defaultdict(list)
    for row in eligible:
        if row.get("client_instance_id") is not None:
            by_instance[str(row["client_instance_id"])].append(row)
    page_keys = {r["page_key"] for r in eligible if r.get("page_key")}
    tab_keys = {r["tab_key"] for r in eligible if r.get("tab_key")}
    panel_keys = {r["panel_key"] for r in eligible if r.get("panel_key")}
    nav_rows = [r for r in eligible if r.get("event_name") in NAVIGATION_EVENTS]
    transitions = repeated = sequence_gap_count = 0
    for instance_rows in by_instance.values():
        previous = previous_seq = None
        for row in instance_rows:
            state, seq = _state(row), row.get("client_sequence")
            contiguous = previous_seq is not None and seq is not None and seq == previous_seq + 1
            if previous_seq is not None and not contiguous:
                sequence_gap_count += 1
            if previous is not None and contiguous:
                transitions += int(state != previous)
                repeated += int(state == previous)
            previous, previous_seq = state, seq
    values = {
        "session_navigation_count": sum(r.get("event_name") == "navigation" for r in eligible),
        "session_unique_page_count": len(page_keys),
        "session_unique_tab_count": len(tab_keys),
        "session_unique_panel_count": len(panel_keys),
        "session_navigation_transition_count": transitions,
        "session_navigation_path_length": len(nav_rows),
        "session_repeated_state_count": repeated,
        "session_feature_view_count": sum(r.get("event_name") == "feature_view" for r in eligible),
        "session_feature_interaction_count": sum(r.get("event_name") in ACTION_EVENTS for r in eligible),
        "session_search_submit_count": sum(r.get("event_name") == "search_submit" for r in eligible),
        "session_filter_apply_count": sum(r.get("event_name") == "filter_apply" for r in eligible),
        "session_sort_change_count": sum(r.get("event_name") == "sort_change" for r in eligible),
        "session_export_start_count": sum(r.get("event_name") == "export_start" for r in eligible),
        "session_export_complete_count": sum(r.get("event_name") == "export_complete" for r in eligible),
    }
    generations = source_generations or {}
    incomplete = (session_status != "ended_observed" or reconstruction_status != "trusted"
                  or excluded > 0 or sequence_gap_count > 0
                  or any(r.get("chronology_status") == "best_effort" for r in eligible))
    quality_status = "partial" if incomplete else "valid"
    notes = []
    if session_status != "ended_observed":
        notes.append("session_end_unknown")
    if reconstruction_status != "trusted" or any(r.get("chronology_status") == "best_effort" for r in eligible):
        notes.append("best_effort_chronology")
    if sequence_gap_count:
        notes.append("client_sequence_gaps_detected")
    partial_producer_keys = {
        "session_feature_view_count", "session_feature_interaction_count",
        "session_search_submit_count", "session_filter_apply_count",
        "session_sort_change_count", "session_export_start_count",
        "session_export_complete_count",
    }
    result = {}
    for key, value in values.items():
        local_status = "partial" if key in partial_producer_keys else quality_status
        local_notes = [*notes]
        if key in partial_producer_keys:
            local_notes.append("producer_coverage_surface_limited")
        result[key] = _value(
            int(value), key, quality_status=local_status,
            eligible=len(eligible), excluded=excluded,
            generations=generations, notes=local_notes,
        )
    if not eligible and excluded:
        for key in values:
            result[key] = _value(
                None, key, status="incomplete_observation",
                reason="no_eligible_source_observations",
                quality_status="unknown", eligible=0, excluded=excluded,
                generations=generations,
            )
    # The timeline does not retain active_duration_ms; elapsed session span is not a substitute.
    for unavailable_key, reason in (
        ("session_search_success_count", "search_outcome_producer_missing"),
        ("session_search_zero_result_count", "search_outcome_producer_missing"),
        ("session_confirmed_loop_count", "phase4_acceptance_blocked"),
        ("session_loop_candidate_count", "phase4_acceptance_blocked"),
        ("session_loop_occurrence_count", "phase4_acceptance_blocked"),
        ("session_unique_loop_pattern_count", "phase4_acceptance_blocked"),
        ("session_loop_duration_seconds", "phase4_acceptance_blocked"),
        ("session_repeated_navigation_pattern_count", "phase4_acceptance_blocked"),
    ):
        result[unavailable_key] = _value(
            None, unavailable_key, status="unavailable", reason=reason,
            quality_status="unknown", eligible=0, excluded=0, missing_sources=1, generations=generations,
        )
    result["session_active_duration_seconds"] = _value(
        None, "session_active_duration_seconds", status="unavailable",
        reason="timeline_projection_does_not_retain_active_duration",
        quality_status=quality_status, eligible=len(eligible), excluded=excluded, missing_sources=1,
        generations=generations, notes=notes,
    )
    return result


def calculate_semantic_scope_features(rows, *, as_of=None, known_at=None, source_generations=None):
    """Return bounded page/tab/panel aggregates from registered Phase 3 semantic IDs."""
    time_eligible, excluded = _trusted_rows(rows, as_of, known_at)
    eligible = [r for r in time_eligible if _registered(r)]
    excluded += len(time_eligible) - len(eligible)
    groups = {"page": defaultdict(int), "tab": defaultdict(int), "panel": defaultdict(int)}
    for row in eligible:
        if row.get("event_name") == "feature_view" and row.get("page_key"):
            groups["page"][row["page_key"]] += 1
        if row.get("event_name") == "tab_view" and row.get("tab_key"):
            groups["tab"][row["tab_key"]] += 1
        if row.get("event_name") == "panel_view" and row.get("panel_key"):
            groups["panel"][row["panel_key"]] += 1
    keys = {"page": "page_feature_view_count", "tab": "tab_view_count", "panel": "panel_view_count"}
    output = []
    for scope, counts in groups.items():
        for entity_id, count in sorted(counts.items()):
            output.append({
                "entity_scope": scope, "entity_id": entity_id,
                "feature_key": keys[scope],
                **_value(count, keys[scope], quality_status="partial",
                         eligible=len(eligible), excluded=excluded,
                         generations=source_generations,
                         notes=("registered_surface_coverage_only",)),
            })
    return output
