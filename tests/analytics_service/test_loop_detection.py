from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from analytics_service.loop_detection import (
    DetectionLimitExceeded, SemanticState, build_sequence_segments,
    canonical_pattern, detect_loops, normalize_state, pattern_hash,
)


def entry(seq, tab, *, instance="one", status="trusted", event="tab_change",
          gap=False, page="stock_detail", at=None, position=None):
    instant = at or (datetime(2026, 12, 5, tzinfo=timezone.utc) + timedelta(seconds=seq * 10))
    return {
        "id": seq if position is None else position,
        "source_event_id": str(uuid4()),
        "client_instance_id": instance,
        "client_sequence": seq,
        "event_name": event,
        "page_key": page,
        "tab_key": tab,
        "panel_key": None,
        "effective_event_time": instant,
        "timeline_position": seq if position is None else position,
        "chronology_status": status,
        "sequence_gap_before": gap,
        "entry_status": "observed",
    }


def test_normalization_uses_only_registered_semantic_dimensions():
    row = entry(1, "overview")
    row["page_path"] = "/stocks/private-symbol?secret=1"
    row["metadata"] = {"query": "must never be used"}
    assert normalize_state(row) == SemanticState("stock_detail", "overview", None)
    assert "private-symbol" not in canonical_pattern((normalize_state(row),))


def test_pattern_hash_is_stable_and_excludes_session_and_timestamps():
    first = (SemanticState("stock_detail", "overview"), SemanticState("stock_detail", "holders"))
    second = (SemanticState("stock_detail", "overview"), SemanticState("stock_detail", "holders"))
    assert canonical_pattern(first) == canonical_pattern(second)
    assert pattern_hash(first) == pattern_hash(second)
    assert len(pattern_hash(first)) == 64


def test_no_loop_for_simple_navigation_and_single_revisit():
    rows = [entry(1, "overview"), entry(2, "holders"), entry(3, "events")]
    assert detect_loops(rows) == []
    revisit = [entry(1, "overview"), entry(2, "holders"), entry(3, "overview")]
    assert detect_loops(revisit) == []


def test_three_repeated_two_state_cycle_is_confirmed():
    rows = [entry(i + 1, tab) for i, tab in enumerate(
        ["overview", "holders", "overview", "holders", "overview", "holders"]
    )]
    found = detect_loops(rows)
    loop = next(item for item in found if item.pattern == (
        SemanticState("stock_detail", "holders"), SemanticState("stock_detail", "overview")
    ))
    assert loop.classification == "confirmed"
    assert len(loop.occurrences) == 3
    assert [len(occ) for occ in loop.occurrences] == [2, 2, 2]


def test_two_occurrences_are_candidate_not_confirmed():
    rows = [entry(i + 1, tab) for i, tab in enumerate(["overview", "holders"] * 2)]
    found = detect_loops(rows)
    loop = next(item for item in found if len(item.pattern) == 2)
    assert loop.classification == "candidate"
    assert len(loop.occurrences) == 2


def test_three_state_cycle_is_detected_exactly():
    tabs = ["overview", "holders", "events"] * 3
    found = detect_loops([entry(i + 1, tab) for i, tab in enumerate(tabs)])
    loop = next(item for item in found if len(item.pattern) == 3)
    assert loop.classification == "confirmed"
    assert len(loop.occurrences) == 3


def test_unproven_page_navigation_is_ambiguous_not_confirmed():
    rows = [entry(i + 1, None, event="page_view", page=page)
            for i, page in enumerate(["market", "stock_detail"] * 3)]
    found = detect_loops(rows)
    assert found
    assert all(item.classification == "ambiguous" for item in found)


def test_best_effort_multi_instance_order_is_partitioned_and_ambiguous():
    rows = [
        entry(1, "overview", instance="tab-a", status="best_effort", position=1),
        entry(1, "overview", instance="tab-b", status="best_effort", position=2),
        entry(2, "holders", instance="tab-a", status="best_effort", position=3),
        entry(2, "holders", instance="tab-b", status="best_effort", position=4),
        entry(3, "overview", instance="tab-a", status="best_effort", position=5),
        entry(3, "overview", instance="tab-b", status="best_effort", position=6),
        entry(4, "holders", instance="tab-a", status="best_effort", position=7),
        entry(4, "holders", instance="tab-b", status="best_effort", position=8),
    ]
    segments = build_sequence_segments(rows)
    assert len(segments) == 2
    found = detect_loops(rows)
    assert found
    assert all(item.classification == "ambiguous" for item in found)


def test_sequence_gap_breaks_a_candidate_and_marks_prior_segment_incomplete():
    rows = [entry(1, "overview"), entry(2, "holders"), entry(4, "overview", gap=True),
            entry(5, "holders"), entry(6, "overview"), entry(7, "holders")]
    segments = build_sequence_segments(rows)
    assert len(segments) >= 1
    assert all(item.classification != "confirmed" for item in detect_loops(rows))


def test_automatic_tab_initialization_is_not_a_navigation_loop():
    rows = [entry(i + 1, tab, event="tab_view") for i, tab in enumerate(["overview", "holders"] * 3)]
    assert detect_loops(rows) == []


def test_clock_skew_and_legacy_rows_are_not_confirmed():
    rows = [entry(i + 1, tab, status="clock_skew_suspect") for i, tab in enumerate(["overview", "holders"] * 3)]
    assert detect_loops(rows) == []
    legacy = [entry(i + 1, tab, status="legacy_unavailable") for i, tab in enumerate(["overview", "holders"] * 3)]
    assert detect_loops(legacy) == []


def test_timestamps_missing_returns_null_duration_with_reason():
    rows = [entry(i + 1, tab, at=None) for i, tab in enumerate(["overview", "holders"] * 3)]
    for row in rows:
        row["effective_event_time"] = None
    loop = next(item for item in detect_loops(rows) if len(item.pattern) == 2)
    assert loop.total_elapsed_seconds is None
    assert loop.average_cycle_duration_seconds is None
    assert loop.duration_unavailable_reason == "missing_boundary_timestamp"


def test_candidate_and_work_limits_fail_visibly():
    rows = [entry(i + 1, ["overview", "holders"][i % 2]) for i in range(20)]
    with pytest.raises(DetectionLimitExceeded, match="candidate_work_limit_exceeded"):
        detect_loops(rows, max_work_units=1)
    repeated = [entry(i + 1, tab) for i, tab in enumerate(["overview", "holders", "events"] * 3)]
    with pytest.raises(DetectionLimitExceeded, match="candidate_pattern_limit_exceeded"):
        detect_loops(repeated, max_candidates=1)


def test_entry_limit_fails_instead_of_truncating():
    rows = [entry(i + 1, "overview") for i in range(4)]
    with pytest.raises(DetectionLimitExceeded, match="timeline_entry_limit_exceeded"):
        detect_loops(rows, max_entries=3)


def test_cycle_starting_at_different_state_has_one_canonical_pattern():
    rows = [entry(i + 1, tab) for i, tab in enumerate(
        ["holders", "overview"] * 3
    )]
    found = detect_loops(rows)
    two_state = [item for item in found if len(item.pattern) == 2]
    assert len(two_state) == 1
    assert two_state[0].pattern == (
        SemanticState("stock_detail", "holders"),
        SemanticState("stock_detail", "overview"),
    ) or two_state[0].pattern == (
        SemanticState("stock_detail", "overview"),
        SemanticState("stock_detail", "holders"),
    )


def test_rotation_canonicalization_handles_null_and_non_null_tab_dimensions():
    rows = [
        entry(1, None, event="page_view"), entry(2, "overview"),
        entry(3, None, event="page_view"), entry(4, "overview"),
        entry(5, None, event="page_view"), entry(6, "overview"),
    ]
    found = detect_loops(rows)
    assert found
    assert all(item.classification == "ambiguous" for item in found)
