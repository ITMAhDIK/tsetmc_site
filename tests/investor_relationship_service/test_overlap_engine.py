from datetime import date

import pytest

from investor_relationship_service.overlap_engine import (
    build_co_investment_relationships,
)


def position(
    investor,
    instrument,
    observed,
    *,
    confidence=1.0,
    identity_status="stable_source_share_id",
    shares=100,
    sector="S1",
    change_status="sidecar_missing_or_duplicate",
):
    scheme, raw_id = investor.split(":")
    try:
        shareholder_id = int(raw_id)
    except ValueError:
        shareholder_id = 0
    return {
        "investor_key": investor,
        "id_scheme": scheme,
        "shareholder_id": shareholder_id,
        "ins_code": instrument,
        "as_of_date": observed,
        "shares": shares,
        "identity_status": identity_status,
        "identity_confidence": confidence,
        "shares_change_status": change_status,
        "source_row_id": f"{investor}|{instrument}|{observed}",
        "source_id_scheme": scheme,
        "source_shareholder_id": shareholder_id,
        "sector_code": sector,
    }


def universe(*codes):
    return {
        code: {
            "symbol": code,
            "market": "TSE",
            "kind": "ordinary_equity",
            "decision": "eligible",
        }
        for code in codes
    }


def build(rows, codes, **kwargs):
    return build_co_investment_relationships(
        rows,
        eligible_instruments=universe(*codes),
        as_of_date="2026-03-31",
        **kwargs,
    )


def test_pair_requires_exact_same_date_co_ownership_in_two_companies():
    rows = []
    for investor in ("share_id:1", "share_id:2"):
        for instrument, observed in (
            ("A", "2026-01-01"),
            ("A", "2026-01-10"),
            ("B", "2026-01-01"),
            ("B", "2026-01-10"),
        ):
            rows.append(position(investor, instrument, observed))

    edges, nodes, metrics = build(rows, ("A", "B"))

    assert len(edges) == 1
    edge = edges[0]
    assert (edge["investor_a"], edge["investor_b"]) == ("share_id:1", "share_id:2")
    assert edge["common_company_count"] == 2
    assert edge["shared_company_date_count"] == 4
    assert edge["shared_observation_dates"] == 2
    assert edge["overlap_start_date"] == "2026-01-01"
    assert edge["overlap_end_date"] == "2026-01-10"
    assert edge["overlap_calendar_span_days"] == 9
    assert 0 < edge["score"] <= 100
    assert 0 < edge["evidence_confidence"] <= 1
    assert len(edge["evidence"]) == 2
    witness = edge["evidence"][0]["shared_observations"][0]
    assert witness["date"] == "2026-01-01"
    assert witness["investor_a"]["identity_status"] == "stable_source_share_id"
    assert witness["investor_a"]["source_observations"][0]["source_row_id"] == (
        "share_id:1|A|2026-01-01"
    )
    assert witness["investor_b"]["source_observations"][0]["source_shareholder_id"] == 2
    assert nodes["share_id:1"]["relationship_count"] == 1
    assert metrics["relationships"] == 1


def test_non_observation_on_different_dates_is_not_treated_as_shared_holding():
    rows = [
        position("share_id:1", "A", "2026-01-01"),
        position("share_id:1", "B", "2026-01-02"),
        position("share_id:2", "A", "2026-01-03"),
        position("share_id:2", "B", "2026-01-04"),
    ]
    edges, _, metrics = build(rows, ("A", "B"))

    assert edges == []
    assert metrics["candidate_pairs"] == 1
    assert metrics["relationships"] == 0


def test_same_sector_without_a_shared_company_does_not_create_an_edge():
    rows = [
        position("share_id:1", "A", "2026-01-01", sector="S1"),
        position("share_id:1", "B", "2026-01-02", sector="S2"),
        position("share_id:2", "C", "2026-01-01", sector="S1"),
        position("share_id:2", "D", "2026-01-02", sector="S2"),
    ]
    edges, _, _ = build(rows, ("A", "B", "C", "D"))

    assert edges == []


def test_sector_similarity_is_reported_as_secondary_evidence():
    rows = []
    for investor in ("share_id:1", "share_id:2"):
        rows.extend(
            [
                position(investor, "A", "2026-01-01", sector="S1"),
                position(investor, "A", "2026-01-02", sector="S1"),
                position(investor, "B", "2026-01-01", sector="S2"),
                position(investor, "B", "2026-01-02", sector="S2"),
            ]
        )
    edges, _, _ = build(rows, ("A", "B"))

    assert len(edges) == 1
    assert edges[0]["common_sector_codes"] == ["S1", "S2"]
    assert edges[0]["sector_jaccard"] == 1.0


def test_frequent_companies_receive_lower_rarity_weight():
    rows = []
    for investor in ("share_id:1", "share_id:2"):
        rows.extend(
            [
                position(investor, "POPULAR_A", "2026-01-01"),
                position(investor, "POPULAR_A", "2026-01-02"),
                position(investor, "POPULAR_B", "2026-01-01"),
                position(investor, "POPULAR_B", "2026-01-02"),
            ]
        )
    for investor in ("share_id:3", "share_id:4"):
        rows.extend(
            [
                position(investor, "RARE_A", "2026-01-01"),
                position(investor, "RARE_A", "2026-01-02"),
                position(investor, "RARE_B", "2026-01-01"),
                position(investor, "RARE_B", "2026-01-02"),
            ]
        )
    for investor in ("share_id:5", "share_id:6"):
        rows.extend(
            [
                position(investor, "POPULAR_A", "2026-01-01"),
                position(investor, "POPULAR_A", "2026-01-02"),
                position(investor, "POPULAR_B", "2026-01-01"),
                position(investor, "POPULAR_B", "2026-01-02"),
            ]
        )

    edges, _, _ = build(rows, ("POPULAR_A", "POPULAR_B", "RARE_A", "RARE_B"))
    by_pair = {(edge["investor_a"], edge["investor_b"]): edge for edge in edges}

    popular = by_pair[("share_id:1", "share_id:2")]
    rare = by_pair[("share_id:3", "share_id:4")]
    assert popular["common_company_count"] == rare["common_company_count"] == 2
    assert popular["company_rarity_weight"] < rare["company_rarity_weight"]
    assert popular["score"] < rare["score"]


def test_family_share_lines_collapse_to_one_economic_company_witness():
    rows = []
    for investor in ("share_id:1", "share_id:2"):
        rows.extend(
            [
                position(investor, "CLASS_A", "2026-01-01"),
                position(investor, "CLASS_A", "2026-01-02"),
                position(investor, "CLASS_B", "2026-01-01"),
                position(investor, "CLASS_B", "2026-01-02"),
            ]
        )
    families = {
        "CLASS_A": [("FAMILY_X", date(2020, 1, 1), None)],
        "CLASS_B": [("FAMILY_X", date(2020, 1, 1), None)],
    }
    edges, _, metrics = build(
        rows,
        ("CLASS_A", "CLASS_B"),
        family_memberships=families,
        min_common_companies=1,
    )

    assert len(edges) == 1
    assert edges[0]["common_company_count"] == 1
    assert edges[0]["evidence"][0]["company_key"] == "family:FAMILY_X"
    assert metrics["collapsed_family_line_observations"] == 4


def test_family_mapping_is_effective_dated():
    rows = []
    for investor in ("share_id:1", "share_id:2"):
        rows.extend(
            [
                position(investor, "A", "2025-12-01"),
                position(investor, "A", "2026-01-01"),
                position(investor, "B", "2025-12-01"),
                position(investor, "B", "2026-01-01"),
            ]
        )
    families = {
        "A": [("FAMILY_A", date(2026, 1, 1), None)],
        "B": [("FAMILY_B", date(2026, 1, 1), None)],
    }
    edges, _, _ = build(
        rows,
        ("A", "B"),
        family_memberships=families,
        min_common_companies=2,
    )

    assert len(edges) == 1
    evidence = {item["company_key"]: item for item in edges[0]["evidence"]}
    assert "instrument:A" in evidence
    assert "instrument:B" in evidence
    assert "family:FAMILY_A" in evidence
    assert "family:FAMILY_B" in evidence


def test_inferred_identity_reduces_score_and_is_reported_separately():
    verified_rows = []
    inferred_rows = []
    for investor in ("share_id:1", "share_id:2"):
        for instrument in ("A", "B"):
            for observed in ("2026-01-01", "2026-01-02"):
                verified_rows.append(position(investor, instrument, observed))
                inferred_rows.append(
                    position(
                        investor,
                        instrument,
                        observed,
                        confidence=0.85,
                        identity_status="inferred_exact_match",
                    )
                )
    verified, _, _ = build(verified_rows, ("A", "B"))
    inferred, _, _ = build(inferred_rows, ("A", "B"))

    assert inferred[0]["score"] < verified[0]["score"]
    # Count both sides of each shared observation from provenance status,
    # not from a confidence threshold (which is a separate signal).
    assert inferred[0]["inferred_identity_evidence_count"] == 8
    assert inferred[0]["verified_or_direct_identity_evidence_count"] == 0


def test_name_only_and_unstable_identity_namespaces_are_never_linked():
    rows = [
        position("name:shared-legal-name", "A", "2026-01-01"),
        position("name:shared-legal-name", "A", "2026-01-02"),
        position("ondate_share_id:77", "A", "2026-01-01"),
        position("ondate_share_id:77", "A", "2026-01-02"),
    ]
    edges, nodes, metrics = build(
        rows,
        ("A",),
        min_common_companies=1,
        min_shared_dates=1,
    )

    assert edges == []
    assert nodes == {}
    assert metrics["excluded_untrusted_identity"] == 4


def test_corporate_action_flags_and_effective_dates_are_excluded():
    rows = []
    for investor in ("share_id:1", "share_id:2"):
        rows.extend(
            [
                position(investor, "A", "2026-01-01"),
                position(investor, "A", "2026-01-02", change_status="corporate_action"),
                position(investor, "B", "2026-01-01"),
                position(investor, "B", "2026-01-02"),
                position(investor, "C", "2026-01-01"),
                position(investor, "C", "2026-01-02"),
            ]
        )
    edges, _, metrics = build(
        rows,
        ("A", "B", "C"),
        corporate_action_dates={"C": {date(2026, 1, 2)}},
        corporate_action_guard_days=0,
        min_shared_dates=1,
    )

    assert len(edges) == 1
    evidence = {item["company_key"]: item for item in edges[0]["evidence"]}
    assert evidence["instrument:A"]["shared_dates"] == ["2026-01-01"]
    assert evidence["instrument:C"]["shared_dates"] == ["2026-01-01"]
    assert metrics["excluded_corporate_action_flag"] == 2
    assert metrics["excluded_corporate_action_window"] == 2


def test_pair_requires_configured_company_and_date_minima():
    rows = [
        position(investor, "A", day)
        for investor in ("share_id:1", "share_id:2")
        for day in ("2026-01-01", "2026-01-02")
    ]
    edges, _, _ = build(
        rows,
        ("A",),
        min_common_companies=2,
        min_shared_dates=2,
    )
    assert edges == []


def test_high_prevalence_company_is_not_a_candidate_seed_and_is_counted():
    rows = [
        position(investor, "A", day)
        for investor in ("share_id:1", "share_id:2", "share_id:3")
        for day in ("2026-01-01", "2026-01-02")
    ]
    edges, _, metrics = build(
        rows,
        ("A",),
        min_common_companies=1,
        min_shared_dates=1,
        max_investors_per_company=2,
    )
    assert edges == []
    assert metrics["skipped_high_prevalence_companies"] == 1
    assert metrics["skipped_high_prevalence_pair_opportunities"] == 3


def test_candidate_pair_limit_fails_closed_instead_of_truncating():
    rows = [
        position(investor, "A", day)
        for investor in ("share_id:1", "share_id:2", "share_id:3", "share_id:4")
        for day in ("2026-01-01", "2026-01-02")
    ]
    with pytest.raises(RuntimeError, match="refusing to publish"):
        build(
            rows,
            ("A",),
            min_common_companies=1,
            min_shared_dates=1,
            max_candidate_pairs=2,
        )


def test_non_observed_days_are_not_filled_or_reported_as_continuous_ownership():
    rows = [
        position("share_id:1", "A", "2026-01-01"),
        position("share_id:1", "A", "2026-01-30"),
        position("share_id:2", "A", "2026-01-01"),
        position("share_id:2", "A", "2026-01-30"),
        position("share_id:1", "B", "2026-01-01"),
        position("share_id:1", "B", "2026-01-30"),
        position("share_id:2", "B", "2026-01-01"),
        position("share_id:2", "B", "2026-01-30"),
    ]
    edges, _, _ = build(rows, ("A", "B"))

    assert len(edges) == 1
    assert edges[0]["shared_observation_dates"] == 2
    assert edges[0]["overlap_calendar_span_days"] == 29
    # The span is a first-to-last observation envelope, not 30 days of continuous proof.
    assert edges[0]["evidence"][0]["shared_dates"] == ["2026-01-01", "2026-01-30"]



def test_1000_company_co_investment_universe_remains_sparse_and_bounded():
    investors = ("share_id:1", "share_id:2", "share_id:3", "share_id:4")
    rows = []
    codes = []
    for index in range(1000):
        code = f"INS{index:04d}"
        codes.append(code)
        for investor in investors:
            rows.append(position(investor, code, "2026-01-01", sector=f"S{index % 20}"))
            rows.append(position(investor, code, "2026-01-30", sector=f"S{index % 20}"))

    edges, nodes, metrics = build(
        rows,
        tuple(codes),
        max_investors_per_company=10,
        max_candidate_pairs=100,
    )

    assert len(rows) == 8000
    assert len(nodes) == 4
    assert metrics["distinct_economic_companies"] == 1000
    assert metrics["candidate_pairs"] == 6
    assert metrics["relationships"] == 6
    assert len(edges) == 6
    assert all(edge["common_company_count"] == 1000 for edge in edges)
    assert all(edge["shared_observation_dates"] == 2 for edge in edges)



def test_family_witness_confidence_uses_weakest_line_and_retains_each_line_status():
    rows = []
    for investor in ("share_id:1", "share_id:2"):
        for observed in ("2026-01-01", "2026-01-02"):
            rows.extend(
                [
                    position(investor, "CLASS_A", observed),
                    position(
                        investor,
                        "CLASS_B",
                        observed,
                        confidence=0.85,
                        identity_status="inferred_exact_match",
                    ),
                    position(investor, "OTHER", observed),
                ]
            )
    families = {
        "CLASS_A": [("FAMILY_X", date(2020, 1, 1), None)],
        "CLASS_B": [("FAMILY_X", date(2020, 1, 1), None)],
    }
    edges, nodes, _ = build(
        rows,
        ("CLASS_A", "CLASS_B", "OTHER"),
        family_memberships=families,
        min_common_companies=2,
    )

    assert len(edges) == 1
    assert edges[0]["identity_confidence"] == pytest.approx(0.925)
    assert nodes["share_id:1"]["identity_confidence_mean"] == pytest.approx(0.925)
    family_evidence = next(
        item for item in edges[0]["evidence"] if item["company_key"] == "family:FAMILY_X"
    )
    witness = family_evidence["shared_observations"][0]
    statuses = {
        item["ins_code"]: item["identity_status"]
        for item in witness["investor_a"]["source_observations"]
    }
    assert statuses == {
        "CLASS_A": "stable_source_share_id",
        "CLASS_B": "inferred_exact_match",
    }
    assert witness["investor_a"]["identity_confidence"] == pytest.approx(0.85)
    assert edges[0]["inferred_identity_evidence_count"] == 4
    assert edges[0]["verified_or_direct_identity_evidence_count"] == 4
