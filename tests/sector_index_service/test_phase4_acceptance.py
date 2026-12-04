from __future__ import annotations

import pytest

from sector_index_service.engine.index_calculator import (
    CorporateActionCoverage,
    IndexCalculationError,
    PriceObservation,
    calculate_price_indices,
    calculate_sector_indices,
)
from sector_index_service.models.constituent import Constituent
from sector_index_service.models.corporate_action import CorporateAction, CorporateActionType
from sector_index_service.models.index import IndexDefinition, IndexVariant
from sector_index_service.repositories.index_repository import IndexRepository


def _obs(day, code, close, shares, *, trading_status="trading", source_ref=""):
    return PriceObservation(
        day, code, close, shares, "G1",
        trading_status=trading_status,
        trading_status_source_ref=source_ref,
    )


def _members(*codes):
    return [Constituent(code, "G1", "2026-01-01") for code in codes]


def _coverage():
    return CorporateActionCoverage(
        "2026-01-01", "2026-01-02", True, True,
        "synthetic://phase4-verified-actions",
    )


def test_phase4_same_return_for_every_constituent_matches_both_index_types():
    rows = [
        _obs("2026-01-01", "A", 100, 900),
        _obs("2026-01-01", "B", 100, 100),
        _obs("2026-01-02", "A", 105, 900),
        _obs("2026-01-02", "B", 105, 100),
    ]
    result = calculate_price_indices("G1", rows, _members("A", "B"), base_date="2026-01-01")

    cap_return = result["G1:sector_cap_price"][-1].daily_return
    equal_return = result["G1:sector_equal_price"][-1].daily_return
    assert cap_return == pytest.approx(0.05)
    assert equal_return == pytest.approx(0.05)


def test_phase4_small_and_large_constituent_impacts_match_weighting_method():
    small_moves = [
        _obs("2026-01-01", "LARGE", 100, 900),
        _obs("2026-01-01", "SMALL", 100, 100),
        _obs("2026-01-02", "LARGE", 100, 900),
        _obs("2026-01-02", "SMALL", 110, 100),
    ]
    small_result = calculate_price_indices(
        "G1", small_moves, _members("LARGE", "SMALL"), base_date="2026-01-01"
    )
    assert small_result["G1:sector_equal_price"][-1].daily_return == pytest.approx(0.05)
    assert small_result["G1:sector_cap_price"][-1].daily_return == pytest.approx(0.01)

    large_moves = [
        _obs("2026-01-01", "LARGE", 100, 900),
        _obs("2026-01-01", "SMALL", 100, 100),
        _obs("2026-01-02", "LARGE", 110, 900),
        _obs("2026-01-02", "SMALL", 100, 100),
    ]
    large_result = calculate_price_indices(
        "G1", large_moves, _members("LARGE", "SMALL"), base_date="2026-01-01"
    )
    assert large_result["G1:sector_equal_price"][-1].daily_return == pytest.approx(0.05)
    assert large_result["G1:sector_cap_price"][-1].daily_return == pytest.approx(0.09)


def test_phase4_share_increase_and_stock_split_do_not_create_artificial_jump():
    share_increase = [
        _obs("2026-01-01", "A", 100, 1000),
        _obs("2026-01-02", "A", 100, 1100),
    ]
    neutralized = calculate_price_indices(
        "G1", share_increase, _members("A"), base_date="2026-01-01"
    )
    assert neutralized["G1:sector_cap_price"][-1].value == pytest.approx(1000)

    split = [
        _obs("2026-01-01", "A", 100, 1000),
        _obs("2026-01-02", "A", 50, 2000),
    ]
    action = CorporateAction(
        "SPLIT-1", "A", "2026-01-02", CorporateActionType.STOCK_SPLIT,
        share_ratio_new_over_old=2,
    )
    split_result = calculate_price_indices(
        "G1", split, _members("A"), [action], base_date="2026-01-01"
    )
    assert split_result["G1:sector_cap_price"][-1].value == pytest.approx(1000)
    assert split_result["G1:sector_equal_price"][-1].value == pytest.approx(1000)


def test_phase4_cash_dividend_separates_price_and_total_return_indices():
    rows = [
        _obs("2026-01-01", "A", 100, 100),
        _obs("2026-01-02", "A", 95, 100),
    ]
    dividend = CorporateAction(
        "DIV-1", "A", "2026-01-02", CorporateActionType.CASH_DIVIDEND,
        cash_dividend_per_share=5,
    )
    result = calculate_sector_indices(
        "G1", rows, _members("A"), [dividend], base_date="2026-01-01",
        coverage=_coverage(),
    )
    assert result["G1:sector_cap_price"][-1].value == pytest.approx(950)
    assert result["G1:sector_cap_total_return"][-1].value == pytest.approx(1000)


def test_phase4_suspension_requires_official_carry_forward_observation_and_keeps_prior_weights():
    rows = [
        _obs("2026-01-01", "HALTED", 100, 900),
        _obs("2026-01-01", "TRADING", 100, 100),
        # Officially carried-forward close for the halted constituent.
        _obs(
            "2026-01-02", "HALTED", 100, 900,
            trading_status="suspended", source_ref="synthetic://official-suspension",
        ),
        _obs("2026-01-02", "TRADING", 110, 100),
    ]
    result = calculate_price_indices(
        "G1", rows, _members("HALTED", "TRADING"), base_date="2026-01-01"
    )
    assert result["G1:sector_cap_price"][-1].daily_return == pytest.approx(0.01)
    assert result["G1:sector_equal_price"][-1].daily_return == pytest.approx(0.05)

    missing_halt_observation = [
        _obs("2026-01-01", "HALTED", 100, 900),
        _obs("2026-01-01", "TRADING", 100, 100),
        _obs("2026-01-02", "TRADING", 110, 100),
    ]
    with pytest.raises(IndexCalculationError, match="missing active"):
        calculate_price_indices(
            "G1", missing_halt_observation, _members("HALTED", "TRADING"),
            base_date="2026-01-01",
        )


def test_phase4_new_constituent_enters_only_on_effective_date():
    rows = [
        _obs("2026-01-01", "A", 100, 100),
        _obs("2026-01-02", "A", 100, 100),
        _obs("2026-01-02", "B", 50, 100),
    ]
    result = calculate_price_indices(
        "G1", rows,
        [
            Constituent("A", "G1", "2026-01-01"),
            Constituent("B", "G1", "2026-01-02"),
        ],
        base_date="2026-01-01",
    )
    series = result["G1:sector_cap_price"]
    assert [row.constituent_count for row in series] == [1, 2]
    assert [row.value for row in series] == pytest.approx([1000, 1000])


def test_phase4_recalculation_is_deterministic_and_persistence_has_no_duplicates(tmp_path):
    rows = [
        _obs("2026-01-01", "A", 100, 100),
        _obs("2026-01-02", "A", 105, 100),
    ]
    first = calculate_price_indices("G1", rows, _members("A"), base_date="2026-01-01")
    second = calculate_price_indices("G1", rows, _members("A"), base_date="2026-01-01")
    first_rows = first["G1:sector_cap_price"]
    second_rows = second["G1:sector_cap_price"]
    assert [(row.value, row.input_fingerprint) for row in first_rows] == [
        (row.value, row.input_fingerprint) for row in second_rows
    ]

    repository = IndexRepository(str(tmp_path / "phase4-idempotency.sqlite"))
    definition = IndexDefinition(
        "G1:sector_cap_price", "G1", IndexVariant.SECTOR_CAP_PRICE,
        base_date="2026-01-01",
    )
    repository.save_definition(definition)
    repository.save_values(first_rows)
    repository.save_values(second_rows)
    persisted = repository.history(definition.index_id)
    assert len(persisted) == 2
    assert [row["value"] for row in persisted] == [row.value for row in first_rows]


def test_phase4_suspension_rejects_unverified_price_movement_and_requires_provenance():
    with pytest.raises(ValueError, match="source reference"):
        _obs("2026-01-02", "A", 100, 100, trading_status="suspended")

    rows = [
        _obs("2026-01-01", "A", 100, 900),
        _obs("2026-01-01", "B", 100, 100),
        _obs(
            "2026-01-02", "A", 101, 900,
            trading_status="suspended", source_ref="synthetic://suspension",
        ),
        _obs("2026-01-02", "B", 100, 100),
    ]
    with pytest.raises(IndexCalculationError, match="official carried-forward close"):
        calculate_price_indices("G1", rows, _members("A", "B"), base_date="2026-01-01")


def test_phase4_resumption_uses_last_official_close_and_preserves_prior_weights():
    rows = [
        _obs("2026-01-01", "HALTED", 100, 900),
        _obs("2026-01-01", "TRADING", 100, 100),
        _obs(
            "2026-01-02", "HALTED", 100, 900,
            trading_status="suspended", source_ref="synthetic://official-suspension",
        ),
        _obs("2026-01-02", "TRADING", 110, 100),
        _obs("2026-01-03", "HALTED", 120, 900, trading_status="trading"),
        _obs("2026-01-03", "TRADING", 110, 100),
    ]
    result = calculate_price_indices(
        "G1", rows, _members("HALTED", "TRADING"), base_date="2026-01-01"
    )
    assert result["G1:sector_cap_price"][1].daily_return == pytest.approx(0.01)
    assert result["G1:sector_equal_price"][1].daily_return == pytest.approx(0.05)
    # Day 2's move changes the closing weights before the resumption session.
    assert result["G1:sector_cap_price"][2].daily_return == pytest.approx(0.1782178217821782)
    assert result["G1:sector_equal_price"][2].daily_return == pytest.approx(0.09523809523809523)
