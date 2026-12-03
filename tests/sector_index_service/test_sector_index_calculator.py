from __future__ import annotations

import random
from decimal import Decimal

import pytest

from sector_index_service.engine.corporate_actions import UnsupportedCorporateAction
from sector_index_service.engine.index_calculator import (
    CorporateActionCoverage,
    IndexCalculationError,
    PriceObservation,
    TotalReturnDataUnavailable,
    calculate_price_indices,
    calculate_sector_indices,
)
from sector_index_service.engine.divisor_adjustment import adjust_divisor
from sector_index_service.models.constituent import Constituent
from sector_index_service.models.corporate_action import CorporateAction, CorporateActionType


def obs(day, code, close, shares, group="G1"):
    return PriceObservation(day, code, close, shares, group)


def members(*codes):
    return [Constituent(code, "G1", "2026-01-01") for code in codes]


def coverage(start="2026-01-01", end="2026-01-31"):
    return CorporateActionCoverage(
        start, end, True, True, "synthetic://validated-dividend-ledger"
    )


def test_four_distinct_series_share_one_base_date_and_base_value():
    rows = [
        obs("2026-01-01", "A", 90, 10), obs("2026-01-01", "B", 10, 10),
        obs("2026-01-02", "A", 99, 10), obs("2026-01-02", "B", 10, 10),
    ]
    result = calculate_sector_indices(
        "G1", rows, members("A", "B"), base_date="2026-01-01",
        coverage=coverage(end="2026-01-02"),
    )
    assert set(result) == {
        "G1:sector_cap_price", "G1:sector_equal_price",
        "G1:sector_cap_total_return", "G1:sector_equal_total_return",
    }
    assert {series[0].value for series in result.values()} == {1000.0}
    assert result["G1:sector_cap_price"][-1].value == pytest.approx(1090)
    assert result["G1:sector_equal_price"][-1].value == pytest.approx(1050)
    assert len({id(series) for series in result.values()}) == 4


def test_large_versus_small_company_cap_weighted_9_percent_equal_weighted_5_percent():
    rows = [
        obs("2026-01-01", "A", 90, 10), obs("2026-01-01", "B", 10, 10),
        obs("2026-01-02", "A", 99, 10), obs("2026-01-02", "B", 10, 10),
    ]
    result = calculate_price_indices("G1", rows, members("A", "B"), base_date="2026-01-01")
    assert result["G1:sector_cap_price"][-1].daily_return == pytest.approx(0.09)
    assert result["G1:sector_equal_price"][-1].daily_return == pytest.approx(0.05)


def test_equal_weight_opposite_moves_return_five_percent():
    rows = [
        obs("2026-01-01", "A", 100, 10), obs("2026-01-01", "B", 100, 10),
        obs("2026-01-02", "A", 120, 10), obs("2026-01-02", "B", 90, 10),
    ]
    result = calculate_price_indices("G1", rows, members("A", "B"), base_date="2026-01-01")
    assert result["G1:sector_equal_price"][-1].daily_return == pytest.approx(0.05)


def test_equal_weights_drift_between_monthly_rebalances():
    rows = [
        obs("2026-01-30", "A", 100, 10), obs("2026-01-30", "B", 100, 10),
        obs("2026-01-31", "A", 200, 10), obs("2026-01-31", "B", 100, 10),
        obs("2026-02-02", "A", 200, 10), obs("2026-02-02", "B", 200, 10),
        obs("2026-02-03", "A", 200, 10), obs("2026-02-03", "B", 400, 10),
    ]
    result = calculate_price_indices("G1", rows, members("A", "B"), base_date="2026-01-30")
    series = result["G1:sector_equal_price"]
    assert series[1].value == pytest.approx(1500)
    assert series[2].daily_return == pytest.approx(1 / 3)
    assert series[3].daily_return == pytest.approx(0.5)


def test_quarterly_rebalance_frequency_is_configurable():
    rows = [
        obs("2026-01-30", "A", 100, 10), obs("2026-01-30", "B", 100, 10),
        obs("2026-01-31", "A", 200, 10), obs("2026-01-31", "B", 100, 10),
        obs("2026-02-02", "A", 200, 10), obs("2026-02-02", "B", 100, 10),
        obs("2026-02-03", "A", 200, 10), obs("2026-02-03", "B", 200, 10),
    ]
    monthly = calculate_price_indices(
        "G1", rows, members("A", "B"), base_date="2026-01-30",
        rebalance_frequency="monthly",
    )
    quarterly = calculate_price_indices(
        "G1", rows, members("A", "B"), base_date="2026-01-30",
        rebalance_frequency="quarterly",
    )
    assert monthly["G1:sector_equal_price"][-1].daily_return == pytest.approx(0.5)
    assert quarterly["G1:sector_equal_price"][-1].daily_return == pytest.approx(1 / 3)


def test_cash_dividend_separates_price_and_total_return():
    rows = [obs("2026-01-01", "A", 100, 100), obs("2026-01-02", "A", 95, 100)]
    action = CorporateAction(
        "D1", "A", "2026-01-02", CorporateActionType.CASH_DIVIDEND,
        cash_dividend_per_share=5,
    )
    result = calculate_sector_indices(
        "G1", rows, members("A"), [action], base_date="2026-01-01",
        coverage=coverage(end="2026-01-02"),
    )
    assert result["G1:sector_cap_price"][-1].value == pytest.approx(950)
    assert result["G1:sector_cap_total_return"][-1].value == pytest.approx(1000)
    assert result["G1:sector_equal_total_return"][-1].value == pytest.approx(1000)


def test_total_return_fails_closed_without_validated_coverage():
    rows = [obs("2026-01-01", "A", 100, 100), obs("2026-01-02", "A", 101, 100)]
    with pytest.raises(TotalReturnDataUnavailable, match="validated CorporateActionCoverage"):
        calculate_sector_indices("G1", rows, members("A"), base_date="2026-01-01")
    incomplete = CorporateActionCoverage(
        "2026-01-01", "2026-01-02", False, False, "synthetic://incomplete"
    )
    with pytest.raises(TotalReturnDataUnavailable, match="not complete and validated"):
        calculate_sector_indices(
            "G1", rows, members("A"), base_date="2026-01-01", coverage=incomplete
        )


def test_total_return_coverage_must_span_entire_period():
    rows = [obs("2026-01-01", "A", 100, 100), obs("2026-01-02", "A", 101, 100)]
    with pytest.raises(TotalReturnDataUnavailable, match="must span"):
        calculate_sector_indices(
            "G1", rows, members("A"), base_date="2026-01-01",
            coverage=coverage(end="2026-01-01"),
        )


@pytest.mark.parametrize("event_type", [
    CorporateActionType.STOCK_SPLIT, CorporateActionType.STOCK_DIVIDEND,
])
def test_split_and_stock_dividend_do_not_create_artificial_return(event_type):
    rows = [obs("2026-01-01", "A", 100, 1000), obs("2026-01-02", "A", 50, 2000)]
    action = CorporateAction(
        "S1", "A", "2026-01-02", event_type, share_ratio_new_over_old=2,
    )
    result = calculate_sector_indices(
        "G1", rows, members("A"), [action], base_date="2026-01-01",
        coverage=coverage(end="2026-01-02"),
    )
    assert all(series[-1].value == pytest.approx(1000) for series in result.values())


def test_non_split_share_count_change_is_neutralized_by_cap_divisor():
    rows = [obs("2026-01-01", "A", 100, 1000), obs("2026-01-02", "A", 100, 1100)]
    result = calculate_price_indices("G1", rows, members("A"), base_date="2026-01-01")
    assert result["G1:sector_cap_price"][-1].value == pytest.approx(1000)
    assert result["G1:sector_cap_price"][-1].divisor == pytest.approx(110)


def test_constituent_addition_and_removal_preserve_continuity():
    rows = [
        obs("2026-01-01", "A", 100, 10),
        obs("2026-01-02", "A", 100, 10), obs("2026-01-02", "B", 50, 10),
        obs("2026-01-03", "A", 110, 10), obs("2026-01-03", "B", 50, 10),
        obs("2026-01-04", "A", 110, 10), obs("2026-01-04", "B", 50, 10),
    ]
    membership = [
        Constituent("A", "G1", "2026-01-01"),
        Constituent("B", "G1", "2026-01-02", "2026-01-04"),
    ]
    result = calculate_price_indices("G1", rows, membership, base_date="2026-01-01")
    assert result["G1:sector_cap_price"][1].value == pytest.approx(1000)
    assert result["G1:sector_equal_price"][1].value == pytest.approx(1000)
    assert result["G1:sector_cap_price"][2].daily_return == pytest.approx(1 / 15)
    assert result["G1:sector_equal_price"][2].daily_return == pytest.approx(0.05)
    assert result["G1:sector_cap_price"][3].daily_return == pytest.approx(0)


def test_new_constituent_is_not_backfilled_before_effective_date():
    rows = [
        obs("2026-01-01", "A", 100, 10),
        obs("2026-01-02", "A", 100, 10), obs("2026-01-02", "B", 50, 10),
    ]
    result = calculate_price_indices(
        "G1", rows,
        [Constituent("A", "G1", "2026-01-01"), Constituent("B", "G1", "2026-01-02")],
        base_date="2026-01-01",
    )
    assert result["G1:sector_cap_price"][0].constituent_count == 1
    assert result["G1:sector_cap_price"][1].constituent_count == 2


def test_missing_active_or_removal_date_price_fails_closed():
    rows = [
        obs("2026-01-01", "A", 100, 10), obs("2026-01-01", "B", 50, 10),
        obs("2026-01-02", "A", 101, 10),
    ]
    with pytest.raises(IndexCalculationError, match="missing active or removal-date"):
        calculate_price_indices("G1", rows, members("A", "B"), base_date="2026-01-01")


def test_duplicate_observation_and_overlapping_membership_fail():
    rows = [obs("2026-01-01", "A", 100, 10), obs("2026-01-01", "A", 100, 10)]
    with pytest.raises(IndexCalculationError, match="duplicate observation"):
        calculate_price_indices("G1", rows, members("A"), base_date="2026-01-01")
    overlapping = [
        Constituent("A", "G1", "2026-01-01"),
        Constituent("A", "G1", "2026-01-02"),
    ]
    with pytest.raises(ValueError, match="overlapping membership"):
        calculate_price_indices("G1", [obs("2026-01-01", "A", 100, 10)], overlapping)


def test_unverified_and_unknown_actions_fail_closed():
    rows = [obs("2026-01-01", "A", 100, 10), obs("2026-01-02", "A", 100, 10)]
    action = CorporateAction(
        "U1", "A", "2026-01-02", CorporateActionType.SHARE_CHANGE, verified=False
    )
    with pytest.raises(ValueError, match="unverified corporate action"):
        calculate_price_indices("G1", rows, members("A"), [action], base_date="2026-01-01")


def test_generic_share_change_is_not_accepted_as_total_return_entitlement():
    rows = [obs("2026-01-01", "A", 100, 1000), obs("2026-01-02", "A", 100, 1100)]
    action = CorporateAction(
        "SC1", "A", "2026-01-02", CorporateActionType.SHARE_CHANGE
    )
    with pytest.raises(UnsupportedCorporateAction, match="no verified total-return entitlement"):
        calculate_sector_indices(
            "G1", rows, members("A"), [action], base_date="2026-01-01",
            coverage=coverage(end="2026-01-02"),
        )


def test_divisor_adjustment_is_continuity_preserving():
    assert adjust_divisor(100, 110000, 1000) == Decimal("110")


def test_same_input_produces_identical_fingerprint_and_values():
    rows = [obs("2026-01-01", "A", 100, 10), obs("2026-01-02", "A", 105, 10)]
    first = calculate_price_indices("G1", rows, members("A"), base_date="2026-01-01")
    second = calculate_price_indices("G1", rows, members("A"), base_date="2026-01-01")
    left = first["G1:sector_cap_price"]
    right = second["G1:sector_cap_price"]
    assert [row.value for row in left] == [row.value for row in right]
    assert {row.input_fingerprint for row in left} == {row.input_fingerprint for row in right}
    assert len(left[0].input_fingerprint) == 64
    quarterly = calculate_price_indices(
        "G1", rows, members("A"), base_date="2026-01-01",
        rebalance_frequency="quarterly",
    )
    assert quarterly["G1:sector_cap_price"][0].input_fingerprint != left[0].input_fingerprint


def test_randomized_returns_keep_levels_finite_and_weights_mathematically_consistent():
    rng = random.Random(20261203)
    for size in (2, 5, 20, 100):
        codes = [f"I{i:04d}" for i in range(size)]
        membership = [Constituent(code, "G1", "2026-01-01") for code in codes]
        first = [obs("2026-01-01", code, 100 + i, 1000) for i, code in enumerate(codes)]
        second = [
            obs("2026-01-02", code, (100 + i) * (1 + rng.uniform(-0.2, 0.2)), 1000)
            for i, code in enumerate(codes)
        ]
        result = calculate_price_indices(
            "G1", first + second, membership, base_date="2026-01-01"
        )
        for series in result.values():
            assert all(row.value > 0 for row in series)
            assert all(row.value == pytest.approx(
                series[index - 1].value * (1 + row.daily_return)
            ) for index, row in enumerate(series[1:], 1))


def test_decimal_inputs_reject_non_finite_values():
    with pytest.raises(ValueError, match="finite"):
        obs("2026-01-01", "A", float("nan"), 100)
