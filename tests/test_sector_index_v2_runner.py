"""Wiring tests: formulas applied to builder output, on a SYNTHETIC panel with closed-form answers,
plus the series-comparison module. Nothing here is market data."""
from __future__ import annotations

import math
import statistics
from datetime import date, timedelta

import pytest

from sector_index_v2.analytics.runner import AnalyticsConfig, analyze_all, derive_periods_per_year
from sector_index_v2.core.builder import BuildConfig, MemberData, build_group_indices
from sector_index_v2.data.holdings_source import HoldingsSource, build_from_holdings
from sector_index_v2.validation.reconcile import compare_series, reconcile_group
from test_sector_index_v2_builder import CFG, D, db  # noqa: F401

N = 30
CAL = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(N)]
G1 = lambda t: 100.0 * 1.01 ** t            # every G1 member rises 1 % per session
A2 = lambda t: G1(t) if t < N - 1 else G1(N - 2) * 0.97        # one member falls 3 % on the last session
FLAT = lambda t: 100.0
SHOCK = 1 - 0.01 / 3                                              # last-session index return is (0.01 + 0.01 - 0.03) / 3
BENCH = {d: 100.0 * 1.005 ** t for t, d in enumerate(CAL)}                       # benchmark rises 0.5 % per session


def _m(ins, fn, value):
    closes = {d: fn(t) for t, d in enumerate(CAL)}
    return MemberData(ins, ins, closes, dict(closes), [(CAL[0], 1000.0)], set(), [(CAL[0], None)],
                      {d: value for d in CAL}, None, "TSE")


@pytest.fixture(scope="module")
def results():
    cfg = BuildConfig(max_gap_sessions=1, min_count_coverage=0.0, min_coverage=0.5, equal_rebalance="monthly")
    return {"G1": build_group_indices("G1", [_m("a0", G1, 1000.0), _m("a1", G1, 1000.0), _m("a2", A2, 1000.0)], CAL, cfg),
            "G2": build_group_indices("G2", [_m(f"b{i}", FLAT, 500.0) for i in range(2)], CAL, cfg)}


@pytest.fixture(scope="module")
def analysis(results):
    return analyze_all(results, CAL, {"TSE": BENCH}, AnalyticsConfig(health_window=20))


def test_levels_momentum_and_drawdown_have_closed_forms(analysis):
    s = analysis["groups"]["G1"]["series"]["sector_cap_price"]
    assert s["level"] == pytest.approx(1000 * 1.01 ** 28 * SHOCK, rel=1e-12)
    assert s["momentum"][5] == pytest.approx(1.01 ** 4 * SHOCK - 1, rel=1e-9) and s["momentum"][20] == pytest.approx(1.01 ** 19 * SHOCK - 1, rel=1e-9)
    assert s["momentum"][60] is None and s["momentum"][250] is None                    # not enough history, not guessed
    assert s["acceleration_20"] is None                                               # needs 40 sessions
    dd = s["drawdown"]
    assert dd["current_drawdown"] == pytest.approx(SHOCK - 1, abs=1e-12) and dd["max_drawdown"] == pytest.approx(SHOCK - 1, abs=1e-12)
    assert (dd["last_peak_index"], dd["sessions_since_peak"], dd["recovery_sessions"]) == (N - 2, 1, None)
    assert analysis["groups"]["G2"]["series"]["sector_cap_price"]["momentum"][20] == 0.0


def test_annualisation_needs_a_year_or_an_explicit_value(results):
    a = analyze_all(results, CAL, {"TSE": BENCH}, AnalyticsConfig(health_window=20))
    assert a["periods_per_year_source"] == "unavailable" and a["periods_per_year"] is None
    assert a["groups"]["G1"]["series"]["sector_cap_price"]["volatility"] is None
    b = analyze_all(results, CAL, {"TSE": BENCH}, AnalyticsConfig(health_window=20, periods_per_year=240))
    assert b["periods_per_year_source"] == "config"
    last20 = [0.01] * 19 + [-0.01 / 3]                                   # the last 20 index returns (19 x +1 %, then the shock)
    assert b["groups"]["G1"]["series"]["sector_cap_price"]["volatility"][20] == pytest.approx(statistics.stdev(last20) * math.sqrt(240), rel=1e-9)
    assert b["groups"]["G2"]["series"]["sector_cap_price"]["volatility"][20] == pytest.approx(0.0, abs=1e-12)   # flat group
    year = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(400)]
    assert derive_periods_per_year(year) == 365 and derive_periods_per_year(year[:200]) is None
    assert derive_periods_per_year(["2026-01-01"]) is None


def test_breadth_ad_line_concentration_contribution(analysis):
    g1, g2 = analysis["groups"]["G1"], analysis["groups"]["G2"]
    assert (g1["breadth"]["advances"], g1["breadth"]["declines"]) == (2, 1) and g1["breadth"]["breadth_pct"] == pytest.approx(200 / 3)
    assert (g2["breadth"]["advances"], g2["breadth"]["unchanged"], g2["breadth"]["breadth_pct"]) == (0, 2, 0.0)
    assert g1["advance_decline_line"][-1][1] == 3 * 28 + (2 - 1) and g2["advance_decline_line"][-1][1] == 0
    assert g1["concentration"]["hhi"] == pytest.approx(1 / 3) and g1["concentration"]["effective_stocks"] == pytest.approx(3.0)
    assert g1["concentration"]["top_1"] == pytest.approx(1 / 3) and g1["concentration"]["top_10"] == pytest.approx(1.0)
    c = g1["contribution"]                                              # previous-session weights are equal (1/3 each)
    assert c["top_positive"][0][3] == pytest.approx(0.01 / 3) and c["top_positive"][1][3] == pytest.approx(0.01 / 3)
    ins, w, r, contrib = c["top_negative"][0]
    assert (ins, w, r, contrib) == ("a2", pytest.approx(1 / 3), pytest.approx(-0.03), pytest.approx(-0.01))


def test_relative_strength_line_and_rotation_use_the_price_series_against_the_price_benchmark(analysis):
    line = [100 * (1.01 / 1.005) ** t for t in range(N - 1)] + [100 * 1.01 ** (N - 2) * SHOCK / 1.005 ** (N - 1)]
    n, m, t = 20, 5, N - 1
    ratio = lambda k: 100 * line[k] / statistics.fmean(line[k - n + 1:k + 1])
    lat = analysis["groups"]["G1"]["rotation"]["sector_cap_price"]["latest"]
    assert lat["rs_ratio"] == pytest.approx(ratio(t), rel=1e-12)
    assert lat["rs_momentum"] == pytest.approx(100 * ratio(t) / ratio(t - m), rel=1e-12)
    assert analysis["groups"]["G2"]["rotation"]["sector_cap_price"]["latest"]["rs_ratio"] < 100      # lagging a rising benchmark
    assert analysis["groups"]["G1"]["benchmark_basis"] == "official_index_return_treatment_unverified"
    assert "sector_cap_total_return" not in analysis["groups"]["G1"]["rotation"]                      # RS never on the TR series


def test_liquidity_uses_one_member_set_and_health_ranks_and_reports_confidence(analysis):
    liq = analysis["groups"]["G1"]["liquidity"]
    assert liq["total_value"] == 3000.0 and liq["active_symbols"] == 3 and liq["momentum"] == pytest.approx(0.0, abs=1e-12)
    assert liq["turnover"] == pytest.approx(3000 / (1000 * (2 * G1(29) + A2(29))), rel=1e-12)
    h = analysis["health"]
    assert h["G1"]["score"] == pytest.approx(75.0) and h["G2"]["score"] == pytest.approx(25.0)
    assert h["G1"]["confidence"] == pytest.approx(0.80)               # risk factor unavailable without periods_per_year
    assert analysis["health_factors"]["G1"]["risk"] is None
    assert analysis["provisional_parameters"]["rs_ratio_window"] == 20  # provisional choices are echoed, not hidden


# ---------------------------------------------------------------- series comparison
def test_compare_series_statistics_on_common_dates_only():
    a = {"d1": .01, "d2": .02, "d3": -.01}
    b = {"d1": .01, "d2": .025, "d3": -.02, "d4": .5}
    r = compare_series(a, b)
    assert r["n_common"] == 3 and r["max_abs_deviation_date"] == "d3" and r["max_abs_deviation"] == pytest.approx(0.01)
    assert r["mae"] == pytest.approx(0.015 / 3) and r["rmse"] == pytest.approx(math.sqrt((0.005 ** 2 + 0.01 ** 2) / 3))
    assert r["mean_daily_difference"] == pytest.approx((0 - 0.005 + 0.01) / 3)
    assert r["correlation"] == pytest.approx(statistics.correlation([.01, .02, -.01], [.01, .025, -.02]))
    assert r["cumulative_difference"] == pytest.approx(1.01 * 1.02 * 0.99 - 1.01 * 1.025 * 0.98)
    assert compare_series({"x": 1}, {"y": 1}) == {"n_common": 0}
    assert compare_series({"a": .1}, {"a": .1})["correlation"] is None            # one point: undefined, not 1.0


def test_reconcile_reports_every_pairing_without_assuming_the_mapping(db):  # noqa: F811
    res = build_from_holdings(db, cfg=CFG)["S1"]
    src = HoldingsSource(db); pr = src.persisted_group_returns("sector", "S1"); src.close()
    r = reconcile_group(res, pr)
    assert r["persisted_dates"] == 2 and r["persisted_conflicting_variants"] == 0
    cap = r["sector_cap_total_return__vs__cap_weighted_return"]
    assert cap["n_common"] == 2 and cap["max_abs_deviation_date"] == D[2]
    assert cap["max_abs_deviation"] == pytest.approx(abs(1 / 43 - 0.02), abs=1e-12)       # D1 agrees exactly, D2 differs
    eq = r["sector_equal_total_return__vs__group_total_return"]
    assert eq["max_abs_deviation"] == pytest.approx(abs(1 / 43 - 0.01), abs=1e-12)
    assert len([k for k in r if "__vs__" in k]) == 8                                       # 4 series x 2 persisted fields


def test_unequal_weights_flow_through_concentration_contribution_and_breadth():
    """The prompt's three-company example on the last session: weights .6/.3/.1, returns +10 % / +5 % / -10 %."""
    def mem(ins, shares, last):
        closes = {d: (100.0 if t < N - 1 else last) for t, d in enumerate(CAL)}
        return MemberData(ins, ins, closes, dict(closes), [(CAL[0], shares)], set(), [(CAL[0], None)], {}, None, "TSE")
    res = {"G3": build_group_indices("G3", [mem("A", 600.0, 110.0), mem("B", 300.0, 105.0), mem("C", 100.0, 90.0)],
                                     CAL, BuildConfig(max_gap_sessions=1, min_count_coverage=0.0, min_coverage=0.5, equal_rebalance="monthly"))}
    g = analyze_all(res, CAL, {"TSE": BENCH}, AnalyticsConfig(health_window=20))["groups"]["G3"]
    assert g["series"]["sector_cap_price"]["level"] == pytest.approx(1065.0, abs=1e-9)          # 6.5 % on base 1000
    c = g["concentration"]
    assert c["hhi"] == pytest.approx(23 / 50) and c["effective_stocks"] == pytest.approx(50 / 23)
    assert c["normalized_hhi"] == pytest.approx(0.19) and c["top_1"] == pytest.approx(0.6) and c["top_3"] == pytest.approx(1.0)
    assert [x[0] for x in g["contribution"]["top_positive"]] == ["A", "B", "C"]
    assert g["contribution"]["top_positive"][0][3] == pytest.approx(0.06) and g["contribution"]["top_positive"][1][3] == pytest.approx(0.015)
    assert g["contribution"]["top_negative"][0] == ("C", pytest.approx(0.1), pytest.approx(-0.10), pytest.approx(-0.01))
    assert (g["breadth"]["advances"], g["breadth"]["declines"]) == (2, 1)
