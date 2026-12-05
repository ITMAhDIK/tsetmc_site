from datetime import datetime, timedelta, timezone

import pytest

from analytics_service.feature_store.availability import availability
from analytics_service.feature_store.backfill import validate_backfill_bounds
from analytics_service.feature_store.calculator import (
    calculate_session_features, calculate_semantic_scope_features,
)
from analytics_service.feature_store.models import FeatureDefinition
from analytics_service.feature_store.registry import FEATURE_DEFINITIONS, get_definition, list_definitions

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def row(i, **kwargs):
    base = {
        "id": i, "event_order": i, "client_instance_id": "instance-a",
        "client_sequence": i, "event_name": "page_view", "page_key": "market",
        "tab_key": None, "panel_key": None, "target_id": None,
        "effective_event_time": T0 + timedelta(seconds=i),
        "received_at": T0 + timedelta(seconds=i),
        "entry_status": "observed", "chronology_status": "trusted",
    }
    return {**base, **kwargs}


def test_registry_keys_are_unique_and_versioned():
    assert len(FEATURE_DEFINITIONS) == len(list_definitions())
    assert all(item.definition_version >= 1 for item in FEATURE_DEFINITIONS.values())
    assert get_definition("session_navigation_count").algorithm_version == "behavioral-features-v1"


def test_invalid_definition_rejected():
    definition = FeatureDefinition(
        "Not Snake", "engagement", "session", "integer", "d", "f",
        ("phase3.timeline.v1",), "identity_session", "count", False,
        "zero_only_with_complete_source_coverage", "v1", 1, "pseudonymous",
        "2026-12-06",
    )
    with pytest.raises(ValueError):
        definition.validate()


def test_session_counts_and_unique_semantic_dimensions():
    rows = [
        row(1, event_name="page_view"),
        row(2, event_name="tab_view", page_key="stock_detail", tab_key="overview"),
        row(3, event_name="panel_view", page_key="stock_detail", tab_key="overview", panel_key="stock_overview_panel"),
        row(4, event_name="navigation", page_key="shareholders", tab_key=None),
        row(5, event_name="feature_view"),
        row(6, event_name="click", target_id="nav_market"),
    ]
    values = calculate_session_features(rows, session_id="s1", session_status="ended_observed")
    assert values["session_navigation_count"]["value"] == 1
    assert values["session_unique_page_count"]["value"] == 3
    assert values["session_unique_tab_count"]["value"] == 1
    assert values["session_unique_panel_count"]["value"] == 1
    assert values["session_feature_view_count"]["value"] == 1
    assert values["session_feature_interaction_count"]["value"] == 1
    assert values["session_feature_interaction_count"]["quality"]["status"] == "partial"


def test_point_in_time_excludes_future_occurrences():
    rows = [row(1), row(2), row(3)]
    result = calculate_session_features(
        rows, session_id="s1", as_of=T0 + timedelta(seconds=2),
        session_status="open_unknown",
    )
    assert result["session_navigation_path_length"]["value"] == 2


def test_knowledge_cutoff_excludes_late_arriving_events():
    rows = [
        row(1),
        row(2, effective_event_time=T0 + timedelta(seconds=2),
            received_at=T0 + timedelta(hours=2)),
    ]
    result = calculate_session_features(
        rows, session_id="s1", as_of=T0 + timedelta(minutes=5),
        known_at=T0 + timedelta(minutes=5),
    )
    assert result["session_navigation_path_length"]["value"] == 1


def test_sequence_gaps_break_navigation_adjacency():
    rows = [
        row(1, page_key="market"),
        row(2, client_sequence=4, page_key="market"),
        row(3, client_sequence=5, page_key="shareholders"),
    ]
    result = calculate_session_features(rows, session_id="s1")
    assert result["session_navigation_transition_count"]["value"] == 1
    assert result["session_repeated_state_count"]["value"] == 0
    assert result["session_repeated_state_count"]["quality"]["status"] == "partial"
    assert "client_sequence_gaps_detected" in result["session_repeated_state_count"]["quality"]["notes"]


def test_instances_are_never_interleaved():
    rows = [
        row(1, client_instance_id="a", client_sequence=1, page_key="market"),
        row(2, client_instance_id="b", client_sequence=1, page_key="shareholders"),
        row(3, client_instance_id="a", client_sequence=2, page_key="portfolio"),
        row(4, client_instance_id="b", client_sequence=2, page_key="account"),
    ]
    result = calculate_session_features(rows, session_id="s1")
    assert result["session_navigation_transition_count"]["value"] == 2


def test_untrusted_and_unregistered_rows_are_excluded():
    rows = [
        row(1),
        row(2, chronology_status="ambiguous"),
        row(3, page_key="invented_page"),
    ]
    result = calculate_session_features(rows, session_id="s1")
    assert result["session_navigation_path_length"]["value"] == 1
    assert result["session_navigation_path_length"]["quality"]["excluded_observation_count"] == 2


def test_scoped_semantic_views_use_registered_keys_only():
    rows = [
        row(1, event_name="feature_view"),
        row(2, event_name="tab_view", page_key="stock_detail", tab_key="overview"),
        row(3, event_name="panel_view", page_key="stock_detail", tab_key="overview", panel_key="stock_overview_panel"),
        row(4, event_name="tab_view", tab_key="not_registered"),
    ]
    result = calculate_semantic_scope_features(rows)
    assert {(x["entity_scope"], x["entity_id"], x["value"]) for x in result} == {
        ("page", "market", 1), ("tab", "overview", 1),
        ("panel", "stock_overview_panel", 1),
    }


def test_active_duration_is_unavailable_not_elapsed_span():
    result = calculate_session_features([row(1), row(2)], session_id="s1")
    assert result["session_active_duration_seconds"]["availability_status"] == "unavailable"
    assert result["session_confirmed_loop_count"]["availability_status"] == "unavailable"
    assert result["session_search_success_count"]["availability_status"] == "unavailable"
    assert result["session_active_duration_seconds"]["value"] is None


def test_zero_is_not_reported_when_every_source_observation_is_excluded():
    result = calculate_session_features(
        [row(1, chronology_status="ambiguous")], session_id="s1"
    )
    assert result["session_navigation_count"]["availability_status"] == "incomplete_observation"
    assert result["session_navigation_count"]["value"] is None


def test_unknown_availability_is_not_zero():
    assert availability("unavailable", "producer_missing") == {
        "availability_status": "unavailable", "reason_code": "producer_missing"
    }
    with pytest.raises(ValueError):
        availability("available", "some_reason")


def test_registry_includes_lifetime_scoped_user_rollups():
    user_definitions={key:item for key,item in FEATURE_DEFINITIONS.items() if item.entity_scope=="user"}
    assert {
        "user_observed_session_count","user_observed_event_count","user_unique_page_count",
        "user_unique_tab_count","user_unique_panel_count","user_feature_view_count",
        "user_feature_interaction_count","user_repeated_click_candidate_count",
        "user_session_start_days_count",
    } <= set(user_definitions)
    assert all(item.time_window=="consented_observation_lifetime" for item in user_definitions.values())
