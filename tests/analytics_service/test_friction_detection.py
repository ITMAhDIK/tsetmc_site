from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from analytics_service.friction.detector import (
    FrictionLimitExceeded, detect_friction,
)

BASE = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)


def entry(sequence, *, target="market_search", seconds=None, instance="instance-a",
          event="click", source="user_action", status="trusted", gap=False,
          entry_status="observed", event_id=None, page="market"):
    return {
        "id": sequence,
        "source_event_id": event_id or f"event-{sequence}",
        "client_instance_id": instance,
        "client_sequence": sequence,
        "timeline_position": sequence,
        "event_name": event,
        "page_key": page,
        "target_id": target,
        "metadata_source": source,
        "effective_event_time": BASE + timedelta(seconds=seconds if seconds is not None else sequence / 10),
        "chronology_status": status,
        "sequence_gap_before": gap,
        "entry_status": entry_status,
    }


def test_three_user_clicks_same_registered_target_within_two_seconds_are_candidate():
    rows = [entry(i, seconds=(i - 1) * 0.5) for i in range(1, 4)]
    found = detect_friction(rows, analytics_session_id="session-a")
    assert len(found) == 1
    item = found[0]
    assert item.signal_code == "repeated_click_burst"
    assert item.classification == "candidate"
    assert item.severity == "low"
    assert item.occurrence_count == 3
    assert len(item.timeline_entry_ids) == 3
    assert item.evidence_completeness == "trusted_client_claim"


def test_two_clicks_are_below_threshold():
    assert detect_friction([entry(1), entry(2)], analytics_session_id="s") == []


def test_three_clicks_outside_window_are_not_a_burst():
    rows = [entry(1, seconds=0), entry(2, seconds=1.1), entry(3, seconds=2.2)]
    assert detect_friction(rows, analytics_session_id="s") == []


def test_different_semantic_targets_are_not_grouped():
    rows = [entry(1, target="market_search"), entry(2, target="market_table_sort"),
            entry(3, target="market_page_next")]
    assert detect_friction(rows, analytics_session_id="s") == []


def test_different_client_instances_are_never_combined():
    rows = [entry(1, instance="tab-a"), entry(2, instance="tab-b"), entry(3, instance="tab-c")]
    assert detect_friction(rows, analytics_session_id="s") == []


@pytest.mark.parametrize("source", [None, "system_action", "sdk"])
def test_non_user_action_clicks_are_excluded(source):
    rows = [entry(i, source=source) for i in range(1, 4)]
    assert detect_friction(rows, analytics_session_id="s") == []


def test_untrusted_or_incomplete_timeline_never_confirms_or_candidates_a_burst():
    rows = [entry(1), entry(2, status="best_effort"), entry(3)]
    assert detect_friction(rows, analytics_session_id="s") == []
    rows = [entry(1), entry(2, entry_status="incomplete"), entry(3)]
    assert detect_friction(rows, analytics_session_id="s") == []


def test_sequence_gap_breaks_a_click_burst():
    rows = [entry(1), entry(2, gap=True), entry(3), entry(4)]
    assert detect_friction(rows, analytics_session_id="s") == []


def test_missing_or_non_monotonic_timestamps_are_not_used():
    rows = [entry(1), entry(2), entry(3)]
    rows[1]["effective_event_time"] = None
    assert detect_friction(rows, analytics_session_id="s") == []
    rows = [entry(1, seconds=2), entry(2, seconds=1), entry(3, seconds=3)]
    assert detect_friction(rows, analytics_session_id="s") == []


def test_duplicate_delivery_of_same_source_event_is_deduplicated():
    rows = [entry(1, event_id="same"), entry(2, event_id="same"), entry(3, event_id="third")]
    assert detect_friction(rows, analytics_session_id="s") == []


def test_programmatic_navigation_or_visibility_events_are_not_click_signals():
    rows = [entry(i, event="tab_view", source="system_action") for i in range(1, 4)]
    assert detect_friction(rows, analytics_session_id="s") == []


def test_unregistered_target_is_not_used_even_if_repeated():
    rows = [entry(i, target="unknown_private_control") for i in range(1, 4)]
    assert detect_friction(rows, analytics_session_id="s") == []


def test_identical_source_evidence_produces_stable_finding_identity():
    rows = [entry(i) for i in range(1, 4)]
    first = detect_friction(rows, analytics_session_id="stable-session")
    second = detect_friction(rows, analytics_session_id="stable-session")
    assert first == second
    assert first[0].friction_id == second[0].friction_id
    assert first[0].finding_key == second[0].finding_key


def test_valid_phase4_loop_is_context_only_and_does_not_upgrade_classification():
    rows = [entry(i) for i in range(1, 4)]
    loops = [{"loop_id": "loop-1", "client_instance_id": "instance-a",
              "start_sequence": 1, "end_sequence": 5, "source_generation": 7}]
    found = detect_friction(rows, analytics_session_id="s", valid_loop_intervals=loops)
    assert found[0].associated_loop_ids == ("loop-1",)
    assert found[0].source_loop_generation == 7
    assert found[0].classification == "candidate"
    assert found[0].severity == "low"


def test_loop_from_another_client_or_outside_sequence_is_not_associated():
    rows = [entry(i) for i in range(1, 4)]
    loops = [{"loop_id": "loop-1", "client_instance_id": "other-tab",
              "start_sequence": 1, "end_sequence": 5, "source_generation": 7}]
    found = detect_friction(rows, analytics_session_id="s", valid_loop_intervals=loops)
    assert found[0].associated_loop_ids == ()
    assert found[0].source_loop_generation is None


def test_input_and_evidence_limits_fail_visibly():
    with pytest.raises(FrictionLimitExceeded, match="timeline_entry_limit_exceeded"):
        detect_friction([entry(1), entry(2)], analytics_session_id="s", max_entries=1)
    rows = [entry(i, seconds=i / 100) for i in range(1, 5)]
    with pytest.raises(FrictionLimitExceeded, match="finding_evidence_limit_exceeded"):
        detect_friction(rows, analytics_session_id="s", max_evidence_per_finding=3)


def test_configuration_bounds_are_enforced():
    with pytest.raises(ValueError):
        detect_friction([], analytics_session_id="s", min_clicks=2)
    with pytest.raises(ValueError):
        detect_friction([], analytics_session_id="s", window_seconds=99)
    with pytest.raises(ValueError):
        detect_friction([], analytics_session_id="s", max_processing_seconds=999)


def test_finding_count_and_processing_time_limits_fail_visibly(monkeypatch):
    rows = [entry(1, seconds=0), entry(2, seconds=0.1), entry(3, seconds=0.2),
            entry(4, seconds=5), entry(5, seconds=5.1), entry(6, seconds=5.2)]
    with pytest.raises(FrictionLimitExceeded, match="finding_count_limit_exceeded"):
        detect_friction(rows, analytics_session_id="s", max_findings=1)

    ticks = iter([0.0, 1.0])
    monkeypatch.setattr(
        "analytics_service.friction.detector.time.perf_counter",
        lambda: next(ticks),
    )
    with pytest.raises(FrictionLimitExceeded, match="processing_time_limit_exceeded"):
        detect_friction([entry(1), entry(2), entry(3)],
                        analytics_session_id="s", max_processing_seconds=0.5)
