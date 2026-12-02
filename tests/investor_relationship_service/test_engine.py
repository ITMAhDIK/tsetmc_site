from datetime import date

import pytest

from investor_relationship_service.engine import (
    InvestorEvent, build_events, compute_relationships, merge_episodes, normalized_score,
)


def event(key, ins, direction, start, end, sector="G1", confidence=1.0):
    scheme, raw_id = key.split(":")
    return InvestorEvent(
        investor_key=key, id_scheme=scheme, shareholder_id=int(raw_id),
        ins_code=ins, symbol=ins, sector_code=sector,
        sector_name="گروه یک" if sector else None, direction=direction,
        start_date=date.fromisoformat(start), end_date=date.fromisoformat(end),
        identity_confidence=confidence, source_confidence=1.0,
    )


def test_episode_merges_adjacent_observations_but_keeps_separate_periods():
    rows = [
        event("share_id:1", "X", "increase", "2026-01-01", "2026-01-02"),
        event("share_id:1", "X", "increase", "2026-01-02", "2026-01-03"),
        event("share_id:1", "X", "increase", "2026-01-20", "2026-01-21"),
    ]
    result = merge_episodes(rows, episode_gap_days=5)
    assert len(result) == 2
    assert result[0].observation_count == 2
    assert result[0].start_date == date(2026, 1, 1)
    assert result[0].end_date == date(2026, 1, 3)


def test_same_instrument_buying_creates_one_strong_witness_not_double_counted_sector():
    events = [
        event("share_id:1", "X", "increase", "2026-01-01", "2026-01-02"),
        event("share_id:2", "X", "increase", "2026-01-02", "2026-01-03"),
    ]
    edges = compute_relationships(events, as_of_date="2026-01-03")
    assert len(edges) == 1
    assert edges[0]["same_instrument_count"] == 1
    assert edges[0]["same_sector_count"] == 0
    assert edges[0]["buy_buy_count"] == 1
    assert 0 < edges[0]["normalized_score"] < 100


def test_same_sector_different_instruments_creates_weaker_witness():
    events = [
        event("share_id:1", "X", "increase", "2026-01-01", "2026-01-02"),
        event("share_id:2", "Y", "increase", "2026-01-02", "2026-01-03"),
    ]
    edge = compute_relationships(events, as_of_date="2026-01-03")[0]
    assert edge["same_instrument_count"] == 0
    assert edge["same_sector_count"] == 1
    assert edge["raw_score"] < 0.25


def test_simultaneous_sell_is_positive_but_weaker_than_buy():
    buy = [
        event("share_id:1", "X", "increase", "2026-01-01", "2026-01-02"),
        event("share_id:2", "X", "increase", "2026-01-02", "2026-01-03"),
    ]
    sell = [
        event("share_id:1", "X", "decrease", "2026-01-01", "2026-01-02"),
        event("share_id:2", "X", "decrease", "2026-01-02", "2026-01-03"),
    ]
    buy_score = compute_relationships(buy, as_of_date="2026-01-03")[0]["raw_score"]
    sell_score = compute_relationships(sell, as_of_date="2026-01-03")[0]["raw_score"]
    assert 0 < sell_score < buy_score


def test_opposing_buy_and_sell_is_negative_evidence_not_positive_affinity():
    events = [
        event("share_id:1", "X", "increase", "2026-01-01", "2026-01-02"),
        event("share_id:2", "X", "decrease", "2026-01-02", "2026-01-03"),
    ]
    assert compute_relationships(events, as_of_date="2026-01-03") == []


def test_temporal_proximity_and_recency_decay_reduce_score():
    near = [
        event("share_id:1", "X", "increase", "2026-01-01", "2026-01-02"),
        event("share_id:2", "X", "increase", "2026-01-02", "2026-01-03"),
    ]
    far = [
        event("share_id:1", "X", "increase", "2026-01-01", "2026-01-02"),
        event("share_id:2", "X", "increase", "2026-01-20", "2026-01-21"),
    ]
    near_score = compute_relationships(near, as_of_date="2026-01-03")[0]["raw_score"]
    far_score = compute_relationships(far, as_of_date="2026-01-21")[0]["raw_score"]
    old_score = compute_relationships(near, as_of_date="2026-06-03")[0]["raw_score"]
    assert near_score > far_score
    assert near_score > old_score


def test_unbounded_raw_score_is_mapped_to_bounded_display_score():
    assert normalized_score(0) == 0
    assert normalized_score(1000) < 100
    assert normalized_score(1000) > 99
    with pytest.raises(ValueError):
        normalized_score(1, scale=0)


def test_build_events_excludes_first_observation_unknown_unlinked_and_corporate_action():
    base = {
        "id_scheme": "share_id", "shareholder_id": 10, "identity_status": "inferred_exact_match",
        "ins_code": "X", "symbol": "نماد", "previous_date": "2026-01-01",
        "date": "2026-01-02", "shares_change": 100, "change_type": "increase",
        "change_calculation_status": "consecutive_observations", "data_available": 1,
    }
    rows = [
        dict(base),
        {**base, "shareholder_id": 11, "change_type": "new", "change_calculation_status": "first_observation_no_previous"},
        {**base, "shareholder_id": 12, "id_scheme": "ondate_share_id", "identity_status": "unlinked_record_id"},
        {**base, "shareholder_id": 13, "corporate_action": "capital_increase"},
        {**base, "shareholder_id": 14, "change_calculation_status": "spans_gap"},
    ]
    events, nodes, counts = build_events(rows, {"X": {"cSecVal": "G1"}}, as_of_date="2026-01-03")
    assert len(events) == 1
    assert list(nodes) == ["share_id:10"]
    assert counts["excluded_first_or_unknown"] == 1
    assert counts["excluded_identity"] == 1
    assert counts["excluded_corporate_action"] == 1
    assert counts["excluded_gap_or_anomaly"] == 1


def test_anomaly_flags_and_inconsistent_sign_are_excluded():
    base = {
        "id_scheme": "share_id", "shareholder_id": 10, "identity_status": "inferred_exact_match",
        "ins_code": "X", "previous_date": "2026-01-01", "date": "2026-01-02",
        "shares_change": 100, "change_type": "increase",
        "change_calculation_status": "consecutive_observations", "data_available": 1,
    }
    events, _, counts = build_events([
        dict(base, anomaly_flags="capital_mismatch"),
        dict(base, shareholder_id=11, shares_change=-10),
    ])
    assert events == []
    assert counts["excluded_gap_or_anomaly"] == 1
    assert counts["excluded_invalid"] == 1


def test_identity_confidence_is_reflected_in_edge_confidence():
    high = [
        event("share_id:1", "X", "increase", "2026-01-01", "2026-01-02", confidence=1),
        event("share_id:2", "X", "increase", "2026-01-02", "2026-01-03", confidence=1),
    ]
    low = [
        event("share_id:1", "X", "increase", "2026-01-01", "2026-01-02", confidence=.5),
        event("share_id:2", "X", "increase", "2026-01-02", "2026-01-03", confidence=.5),
    ]
    assert compute_relationships(high, as_of_date="2026-01-03")[0]["confidence_score"] > compute_relationships(low, as_of_date="2026-01-03")[0]["confidence_score"]


def test_candidate_expansion_is_bounded_for_large_sector_buckets():
    events = [
        event(f"share_id:{i}", f"SEC{i}", "increase", "2026-01-01", "2026-01-02")
        for i in range(1, 6)
    ]
    edges = compute_relationships(
        events, as_of_date="2026-01-03",
        max_sector_candidates_per_event=1, max_instrument_candidates_per_event=1,
    )
    assert len(edges) == 4
