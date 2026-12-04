from __future__ import annotations

import pytest

from sector_index_service.engine.index_calculator import PriceObservation, calculate_price_indices
from sector_index_service.models.constituent import Constituent
from sector_index_service.validation.independent import (
    ValidationInputError,
    audit_index_rows,
    compare_index_series,
    calculate_member_price_index,
    independent_equal_weight_return,
    independent_weighted_return,
)
from sector_index_service.validation.methodology import (
    METHODOLOGY_FIELDS,
    assess_methodology_alignment,
)


def test_independent_market_cap_and_equal_weight_reference_returns():
    returns = {"large": 0.10, "small": 0.0}
    market_values = {"large": 900.0, "small": 100.0}
    assert independent_weighted_return(returns, market_values) == pytest.approx(0.09)
    assert independent_equal_weight_return(returns) == pytest.approx(0.05)


def test_small_company_has_larger_equal_weight_effect_than_cap_weight_effect():
    small_company_move = {"large": 0.0, "small": 0.10}
    large_company_move = {"large": 0.10, "small": 0.0}
    cap_values = {"large": 900.0, "small": 100.0}
    assert independent_equal_weight_return(small_company_move) == pytest.approx(0.05)
    assert independent_weighted_return(small_company_move, cap_values) == pytest.approx(0.01)
    assert independent_equal_weight_return(large_company_move) == pytest.approx(0.05)
    assert independent_weighted_return(large_company_move, cap_values) == pytest.approx(0.09)


def test_all_constituents_same_return_produces_same_weighted_return():
    returns = {"A": 0.037, "B": 0.037, "C": 0.037}
    assert independent_equal_weight_return(returns) == pytest.approx(0.037)
    assert independent_weighted_return(returns, {"A": 1, "B": 500, "C": 9000}) == pytest.approx(0.037)


def test_independent_index_row_audit_reconciles_levels_and_returns():
    result = audit_index_rows([
        {"date": "2026-01-01", "value": 1000.0, "daily_return": None, "divisor": 1.0, "constituent_count": 2},
        {"date": "2026-01-02", "value": 1050.0, "daily_return": 0.05, "divisor": 1.0, "constituent_count": 2},
    ])
    assert result["passed"] is True
    assert result["error_count"] == 0


def test_index_row_audit_detects_bad_return_and_duplicate_date():
    with pytest.raises(ValidationInputError, match="duplicate"):
        audit_index_rows([
            {"date": "2026-01-01", "value": 1000, "daily_return": None},
            {"date": "2026-01-01", "value": 1001, "daily_return": 0.001},
        ])
    result = audit_index_rows([
        {"date": "2026-01-01", "value": 1000, "daily_return": None},
        {"date": "2026-01-02", "value": 1100, "daily_return": 0.05},
    ])
    assert result["passed"] is False
    assert result["errors"][0]["code"] == "level_return_reconciliation"


def test_benchmark_comparison_rebases_series_and_calculates_error_metrics():
    report = compare_index_series(
        {"2026-01-01": 2000, "2026-01-02": 2100, "2026-01-03": 2058, "2026-01-04": 2263.8},
        {"2026-01-01": 100, "2026-01-02": 105, "2026-01-03": 102.9, "2026-01-04": 113.19},
    )
    assert report["matching_sessions"] == 4
    assert report["daily_return_mae"] == pytest.approx(0.0)
    assert report["daily_return_rmse"] == pytest.approx(0.0)
    assert report["daily_return_correlation"] == pytest.approx(1.0)
    assert report["maximum_absolute_cumulative_return_divergence"] == pytest.approx(0.0)


def test_benchmark_comparison_reports_unmatched_dates():
    report = compare_index_series(
        {"2026-01-01": 100, "2026-01-02": 110, "2026-01-04": 121},
        {"2026-01-01": 500, "2026-01-02": 550, "2026-01-03": 600, "2026-01-04": 660},
    )
    assert report["matching_sessions"] == 3
    assert report["calculated_only_sessions"] == 0
    assert report["reference_only_sessions"] == 1
    assert report["daily_return_mae"] > 0


def test_benchmark_comparison_rejects_nonpositive_levels():
    with pytest.raises(ValidationInputError, match="invalid value"):
        compare_index_series({"2026-01-01": 0, "2026-01-02": 1}, {"2026-01-01": 1, "2026-01-02": 2})


def test_suspended_member_carry_forward_close_preserves_prior_weights():
    # The A row represents the last official close carried forward while the
    # instrument is halted. PriceObservation currently has no explicit trading
    # state, so this validates the numeric carry-forward policy, not halt-state
    # provenance or stale-price detection.
    observations = [
        PriceObservation("2026-01-01", "A", 100, 9, "G1"),
        PriceObservation("2026-01-01", "B", 100, 1, "G1"),
        PriceObservation(
            "2026-01-02", "A", 100, 9, "G1",
            trading_status="suspended",
            trading_status_source_ref="synthetic://official-suspension",
        ),
        PriceObservation("2026-01-02", "B", 110, 1, "G1"),
    ]
    constituents = [
        Constituent("A", "G1", "2026-01-01"),
        Constituent("B", "G1", "2026-01-01"),
    ]
    actual = calculate_price_indices(
        "G1", observations, constituents, base_date="2026-01-01"
    )
    returns = {"A": 0.0, "B": 0.10}
    expected_cap = independent_weighted_return(
        returns, {"A": 900.0, "B": 100.0}
    )
    expected_equal = independent_equal_weight_return(returns)
    assert actual["G1:sector_cap_price"][-1].daily_return == pytest.approx(expected_cap)
    assert actual["G1:sector_equal_price"][-1].daily_return == pytest.approx(expected_equal)
    assert expected_cap == pytest.approx(0.01)
    assert expected_equal == pytest.approx(0.05)

def test_phase4_independent_benchmark_never_forward_fills_unverified_member_prices():
    history = [
        {"insCode": "A", "dEven": "20260101", "pClosing": 100},
        {"insCode": "A", "dEven": "20260102", "pClosing": 110},
        {"insCode": "A", "dEven": "20260103", "pClosing": 121},
        {"insCode": "B", "dEven": "20260101", "pClosing": 200},
        {"insCode": "B", "dEven": "20260103", "pClosing": 220},
    ]
    report = calculate_member_price_index(
        history, ["A", "B"], shares_outstanding={"A": 1, "B": 1}
    )
    assert report["first_date"] == "2026-01-01"
    assert report["last_date"] == "2026-01-03"
    assert report["observation_count"] == 2
    assert report["stale_member_day_count"] == 0
    assert report["observed_member_day_count"] == 2


def test_phase4_independent_benchmark_requires_two_synchronous_member_sessions():
    history = [
        {"insCode": "A", "dEven": "20260101", "pClosing": 100},
        {"insCode": "A", "dEven": "20260102", "pClosing": 110},
        {"insCode": "B", "dEven": "20260101", "pClosing": 200},
        {"insCode": "B", "dEven": "20260103", "pClosing": 220},
    ]
    with pytest.raises(ValidationInputError, match="common member-price dates"):
        calculate_member_price_index(
            history, ["A", "B"], shares_outstanding={"A": 1, "B": 1}
        )



def _methodology_manifest(**overrides):
    values = {
        "index_type": "industry_price",
        "base_date": "2020-01-01",
        "base_value": 1000,
        "return_basis": "price_return",
        "dividend_policy": "excluded",
        "member_universe": "effective_dated_official_members",
        "shares_basis": "issued_shares",
        "weighting_method": "market_cap",
        "adjustment_method": "official_divisor",
        "corporate_action_policy": "verified_exchange_actions",
        "suspension_policy": "official_previous_close_carry_forward",
        "price_basis": "official_exchange_close",
        "trading_calendar": "official_exchange_sessions",
        "source_reference": "https://official.example/methodology",
        "verified": True,
    }
    values.update(overrides)
    return values


def test_phase4_methodology_gate_accepts_only_complete_verified_identical_manifests():
    calculated = _methodology_manifest(source_reference="internal://engine/method-v1")
    official = _methodology_manifest()
    report = assess_methodology_alignment(calculated, official)
    assert report["status"] == "aligned"
    assert report["mismatches"] == []
    assert set(METHODOLOGY_FIELDS).issubset(calculated)


def test_phase4_methodology_gate_reports_type_base_dividend_member_and_adjustment_mismatches():
    calculated = _methodology_manifest(source_reference="internal://engine/method-v1")
    official = _methodology_manifest(
        index_type="industry_total_return",
        base_date="2010-01-01",
        dividend_policy="reinvested_net",
        member_universe="current_snapshot",
        adjustment_method="no_divisor",
    )
    report = assess_methodology_alignment(calculated, official)
    assert report["status"] == "mismatch"
    assert {item["field"] for item in report["mismatches"]} == {
        "index_type", "base_date", "dividend_policy", "member_universe", "adjustment_method"
    }


def test_phase4_methodology_gate_never_treats_missing_or_unverified_official_data_as_aligned():
    calculated = _methodology_manifest(source_reference="internal://engine/method-v1")
    official = _methodology_manifest(verified=False, source_reference="")
    official.pop("base_date")
    report = assess_methodology_alignment(calculated, official)
    assert report["status"] == "unverified"
    assert "base_date" in report["official_missing_fields"]
    assert report["official_evidence_verified"] is False
