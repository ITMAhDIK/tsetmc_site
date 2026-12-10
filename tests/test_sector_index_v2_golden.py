"""Golden tests. Expected values are hand-computed exact fractions (see MASTER_PLAN §1, §3),
NOT produced by the engine under test.

The 'AB' fixture is derived from an owner-supplied single-instrument extract
(public market numbers only). It is a unit-test fixture, not operational data.
"""
from __future__ import annotations

import math
from fractions import Fraction as F

import pytest

from sector_index_v2.analytics.breadth import breadth
from sector_index_v2.analytics.concentration import (
    effective_number, hhi, normalized_hhi, top_n_weight,
)
from sector_index_v2.core import divisor
from sector_index_v2.core.engine import (
    IndexCalculationError, MemberDay, build_series, chain_level, index_step,
)
from sector_index_v2.core.returns import daily_returns, simple_return
from sector_index_v2.core.weights import (
    WeightError, cap_weights, capped_weights, equal_weights,
)
from sector_index_v2.data.session_filter import market_cap, shares_asof, valid_close

# Prompt example: previous prices 100/100/100, current 110/105/90, previous market caps 600/300/100.
CAPS_PREV = {"A": 600.0, "B": 300.0, "C": 100.0}
RET = {"A": 110 / 100 - 1, "B": 105 / 100 - 1, "C": 90 / 100 - 1}


def _members(weights):
    return [MemberDay(k, weights[k], RET[k]) for k in weights]


def test_cap_weighted_three_company_golden():
    w = cap_weights(CAPS_PREV)
    assert w == pytest.approx({"A": 0.6, "B": 0.3, "C": 0.1}, abs=1e-15)
    step = index_step(_members(w))
    assert step.index_return == pytest.approx(float(F(13, 200)), abs=1e-15)          # 6.5 %
    assert step.contributions["A"] == pytest.approx(float(F(3, 50)), abs=1e-15)      # +6.0 pp
    assert step.contributions["B"] == pytest.approx(float(F(3, 200)), abs=1e-15)     # +1.5 pp
    assert step.contributions["C"] == pytest.approx(float(F(-1, 100)), abs=1e-15)    # -1.0 pp
    assert chain_level(1000.0, step.index_return) == pytest.approx(1065.0, abs=1e-12)
    assert sum(step.contributions.values()) == pytest.approx(step.index_return, abs=1e-15)


def test_equal_weighted_three_company_golden():
    step = index_step(_members(equal_weights(CAPS_PREV)))
    assert step.index_return == pytest.approx(float(F(1, 60)), abs=1e-15)
    assert chain_level(1000.0, step.index_return) == pytest.approx(1016.6666666666666, abs=1e-12)


def test_capped_weights_golden_one_and_two_iterations():
    # cap 0.5: A fixed at .5; B:C share .5 in ratio 3:1 -> 3/8, 1/8
    w5 = capped_weights(CAPS_PREV, 0.5)
    assert w5 == pytest.approx({"A": 0.5, "B": 0.375, "C": 0.125}, abs=1e-15)
    assert index_step(_members(w5)).index_return == pytest.approx(float(F(9, 160)), abs=1e-15)
    # cap 0.4: A fixed; B would become .45 > .4 so it is fixed too (second pass); C = .2
    w4 = capped_weights(CAPS_PREV, 0.4)
    assert w4 == pytest.approx({"A": 0.4, "B": 0.4, "C": 0.2}, abs=1e-15)
    assert index_step(_members(w4)).index_return == pytest.approx(float(F(1, 25)), abs=1e-15)


def test_capped_weights_infeasible_and_exact_equal_split():
    with pytest.raises(WeightError):
        capped_weights(CAPS_PREV, 0.3)             # 3 * 0.3 < 1
    assert capped_weights({"A": 5.0, "B": 1.0}, 0.5) == {"A": 0.5, "B": 0.5}


def test_concentration_golden():
    w = cap_weights(CAPS_PREV)
    assert hhi(w) == pytest.approx(float(F(23, 50)), abs=1e-15)
    assert effective_number(w) == pytest.approx(float(F(50, 23)), abs=1e-12)
    assert normalized_hhi(w) == pytest.approx(0.19, abs=1e-12)
    assert top_n_weight(w, 1) == pytest.approx(0.6, abs=1e-15)
    assert top_n_weight(w, 3) == pytest.approx(1.0, abs=1e-15)
    assert normalized_hhi({"A": 1.0}) is None


def test_divisor_equals_chain_linking_on_share_change():
    # t0: A 100x10, B 50x20 -> mcap 2000, base 1000 -> D0 = 2
    d0 = divisor.initial_divisor(2000.0, 1000.0)
    assert d0 == 2.0
    assert divisor.level(2200.0, d0) == 1100.0                      # t1: prices 110 / 55
    # event: B shares 20 -> 40 with prices unchanged; mcap 2200 -> 3300
    d2 = divisor.adjust_divisor(d0, 2200.0, 3300.0)
    assert d2 == 3.0
    assert divisor.level(3300.0, d2) == 1100.0                      # no jump at the event
    # t3: A 121, B 55 -> (1210 + 2200) / 3
    l3_div = divisor.level(1210.0 + 2200.0, d2)
    assert l3_div == pytest.approx(float(F(3410, 3)), abs=1e-9)
    # independent formulation: chain previous-day weights (1/3, 2/3), returns (+10 %, 0)
    step = index_step([MemberDay("A", 1 / 3, 0.10), MemberDay("B", 2 / 3, 0.0)])
    assert step.index_return == pytest.approx(float(F(1, 30)), abs=1e-15)
    assert chain_level(1100.0, step.index_return) == pytest.approx(l3_div, abs=1e-9)


# ---- Real-extract behaviour of instrument "AB" (invariants I1-I4) -----------------------

AB_SESSIONS = [
    ("2026-11-25", 7980), ("2026-11-28", 8210), ("2026-11-29", 8450), ("2026-11-30", 8700),
    ("2026-12-01", 8960), ("2026-12-02", 9220), ("2026-12-05", 9490),
]


def _ab_rows():
    ref = [{"date": f"2026-11-{d:02d}", "is_trading_day": 0, "trades_count": 0,
            "p_closing": 1000, "volume": 0} for d in (20, 21, 22)]   # placeholder reference rows
    real = [{"date": d, "is_trading_day": 1, "trades_count": 7000, "p_closing": c}
            for d, c in AB_SESSIONS]
    return ref + real


def test_reference_rows_are_not_prices_and_entry_has_no_return():
    closes = [valid_close(r) for r in _ab_rows()]
    assert closes[:3] == [None, None, None]
    assert closes[3:] == [7980.0, 8210.0, 8450.0, 8700.0, 8960.0, 9220.0, 9490.0]
    rets = daily_returns(closes)
    assert rets[:4] == [None, None, None, None]              # includes the entry session itself
    expected = [F(23, 798), F(24, 821), F(5, 169), F(13, 435), F(13, 448), F(27, 922)]
    assert rets[4:] == pytest.approx([float(x) for x in expected], abs=1e-15)


def test_naive_chaining_would_fabricate_698_percent():
    # The trap this design prevents: using the placeholder reference price as a close.
    naive = simple_return(1000.0, 7980.0)
    assert naive == pytest.approx(6.98, abs=1e-12)
    assert valid_close({"is_trading_day": 0, "trades_count": 0, "p_closing": 1000}) is None


def test_share_event_x62_5_is_asof_and_cap_needs_a_real_price():
    shares = [("2025-11-29", 1_200_000_000.0), ("2026-01-18", 1_200_000_000.0),
              ("2026-01-19", 75_000_000_000.0), ("2026-12-05", 75_000_000_000.0)]
    assert shares_asof(shares, "2025-11-28") is None                       # before first observation
    assert shares_asof(shares, "2026-01-18") == 1_200_000_000.0            # never the future
    assert shares_asof(shares, "2026-01-19") == 75_000_000_000.0
    assert market_cap(shares_asof(shares, "2026-01-19"), None) is None     # reference day: no cap
    assert market_cap(75_000_000_000.0, 9490.0) == 75_000_000_000.0 * 9490.0


# ---- Policies and validation ------------------------------------------------------------

def test_missing_return_policies_report_coverage():
    members = [MemberDay("A", 0.5, 0.10), MemberDay("B", 0.3, None), MemberDay("C", 0.2, -0.10)]
    r = index_step(members, "renormalize")
    # used weights .5/.2 -> 5/7, 2/7 ; return = 5/7*.1 - 2/7*.1 = .3/7
    assert r.index_return == pytest.approx(0.3 / 7, abs=1e-15)
    assert r.coverage == pytest.approx(0.7, abs=1e-15) and r.excluded == ("B",)
    z = index_step(members, "zero")
    assert z.index_return == pytest.approx(0.5 * 0.10 + 0.2 * -0.10, abs=1e-15)
    assert z.coverage == pytest.approx(0.7, abs=1e-15) and z.excluded == ("B",)
    none = index_step([MemberDay("A", 1.0, None)])
    assert none.index_return is None and none.coverage == 0.0
    with pytest.raises(IndexCalculationError):
        chain_level(1000.0, none.index_return)


@pytest.mark.parametrize("bad", [
    [MemberDay("A", 0.5, 0.0), MemberDay("B", 0.4, 0.0)],                    # sum != 1
    [MemberDay("A", float("nan"), 0.0), MemberDay("B", 1.0, 0.0)],           # NaN weight
    [MemberDay("A", -0.1, 0.0), MemberDay("B", 1.1, 0.0)],                   # negative weight
    [MemberDay("A", 0.5, -1.0), MemberDay("B", 0.5, 0.0)],                   # return <= -100 %
    [MemberDay("A", 0.5, 0.0), MemberDay("A", 0.5, 0.0)],                    # duplicate id
    [],
])
def test_invalid_inputs_are_rejected(bad):
    with pytest.raises(IndexCalculationError):
        index_step(bad)


def test_breadth_excludes_missing_and_never_counts_it_unchanged():
    b = breadth({"A": 0.01, "B": -0.02, "C": 0.0, "D": None, "E": 0.03})
    assert (b.advances, b.declines, b.unchanged, b.valid, b.excluded) == (2, 1, 1, 4, 1)
    assert b.breadth_pct == pytest.approx(50.0) and b.advance_decline == 1
    assert breadth({"A": None}).breadth_pct is None


def test_series_is_deterministic_and_zero_returns_keep_level():
    assert build_series(1000.0, [0.0, 0.0, 0.0]) == [1000.0] * 4
    assert build_series(1000.0, [0.1, -0.1]) == pytest.approx([1000.0, 1100.0, 990.0])


@pytest.mark.parametrize("row, expected", [
    ({"is_trading_day": 1, "trades_count": 10, "p_closing": 500}, 500.0),   # the only valid shape
    ({"is_trading_day": 0, "trades_count": 10, "p_closing": 500}, None),    # flag says no trade (inconsistent source)
    ({"is_trading_day": 1, "trades_count": 0, "p_closing": 500}, None),     # traded flag but no trades
    ({"is_trading_day": 1, "trades_count": 10, "p_closing": 0}, None),      # non-positive price
    ({"is_trading_day": 1, "trades_count": 10, "p_closing": -5}, None),
    ({"is_trading_day": 1, "trades_count": 10, "p_closing": None}, None),
    ({"is_trading_day": 1, "trades_count": None, "p_closing": 500}, None),  # unknown trade count fails closed
    ({"is_trading_day": None, "trades_count": 10, "p_closing": 500}, None),  # unknown flag fails closed
    ({}, None),
])
def test_each_session_condition_is_enforced_independently(row, expected):
    assert valid_close(row) == expected
