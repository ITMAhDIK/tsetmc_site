"""Golden tests for the analytics formulas. Expected values are hand-derived (exact fractions) or taken
from the Python standard library (statistics.stdev) as an independent oracle."""
from __future__ import annotations

import math
import statistics
from fractions import Fraction as F

import pytest

from sector_index_v2.analytics import health, liquidity, participation, performance as P, relative as R, stats
from sector_index_v2.core.builder import BuildConfig
from sector_index_v2.data.holdings_source import build_from_holdings
from test_sector_index_v2_builder import D, db  # noqa: F401  (synthetic real-DDL fixture)

A = dict(abs=1e-12)


# ---------------------------------------------------------------- stats
def test_quantile_median_percentile_rank():
    assert stats.quantile([1, 2, 3, 4], 0.25) == pytest.approx(1.75)
    assert stats.quantile([4, 1, 3, 2], 0.75) == pytest.approx(3.25)
    assert stats.median([1, 2, 3, 4]) == 2.5
    assert stats.percentile_rank(3, [1, 2, 3, 3, 5]) == 60.0          # (2 below + 0.5*2 equal) / 5
    assert stats.sample_std([1.0]) is None


# ---------------------------------------------------------------- performance
def test_momentum_acceleration_annualisation():
    lv = [100, 110, 121, 133.1]
    assert P.momentum(lv, 3, 2) == pytest.approx(0.21, **A)
    assert P.momentum(lv, 1, 2) is None and P.momentum([100, None, 121], 2, 1) is None
    assert P.annualize(0.21, 2, 4) == pytest.approx(1.21 ** 2 - 1, **A)          # 0.4641
    assert P.momentum_acceleration([100, 110, 132, 145.2], 3, 1) == pytest.approx(-0.1, **A)


def test_volatility_matches_stdlib_oracle_and_gaps_give_none():
    r = [0.01, 0.03, -0.02]
    assert P.volatility(r, 2, 3, 4) == pytest.approx(statistics.stdev(r) * 2, **A)
    assert P.volatility([0.01, None, -0.02], 2, 3, 4) is None and P.volatility(r, 1, 3, 4) is None


def test_downside_deviation_golden():
    r = [0.02, -0.01, -0.03, 0.01]            # sum of squared shortfalls = 0.0001 + 0.0009
    assert P.downside_deviation(r, 3, 4, 1) == pytest.approx(math.sqrt(0.001 / 4), **A)
    assert P.downside_deviation([0.01, 0.02], 1, 2, 1) == 0.0


def test_drawdown_stats_golden_and_unrecovered_and_gaps():
    s = P.drawdown_stats([100, 120, 90, 100, 130, 117])
    assert s["max_drawdown"] == pytest.approx(-0.25) and s["current_drawdown"] == pytest.approx(117 / 130 - 1)
    assert (s["last_peak_index"], s["sessions_since_peak"], s["max_dd_peak_index"], s["max_dd_trough_index"],
            s["recovery_sessions"]) == (4, 1, 1, 2, 2)
    assert P.drawdown_stats([100, 120, 90])["recovery_sessions"] is None          # not yet recovered
    assert P.drawdown_stats([100, None, 120]) is None


def test_risk_adjusted_metrics_and_no_invented_rates():
    r = [0.01, 0.03, -0.02]
    lv = [100.0, 101.0, 101.0 * 1.03, 101.0 * 1.03 * 0.98]
    t, n, f = 3, 3, 4
    ann = (lv[3] / lv[0]) ** (f / n) - 1
    vol = statistics.stdev(r) * math.sqrt(f)
    assert P.return_over_volatility(lv, [None] + r, t, n, f) == pytest.approx(ann / vol, **A)
    assert P.sharpe(lv, [None] + r, t, n, f, 0.0) == pytest.approx(ann / vol, **A)
    assert P.sharpe(lv, [None] + r, t, n, f, 0.05) == pytest.approx((ann - 0.05) / vol, **A)
    with pytest.raises(ValueError):
        P.sharpe(lv, [None] + r, t, n, f, None)                                   # risk-free is never assumed
    with pytest.raises(ValueError):
        P.sortino(lv, [None] + r, t, n, f, None)
    lv2 = [100, 102, 100.98, 97.9506, 98.930106]                                  # returns +2 %, -1 %, -3 %, +1 %
    ann2 = (lv2[4] / lv2[0]) ** (1 / 4) - 1          # annualised with periods_per_year=1 over 4 sessions
    expected = (ann2 - 0.0) / math.sqrt((0.01 ** 2 + 0.03 ** 2) / 4)
    assert P.sortino(lv2, [None, 0.02, -0.01, -0.03, 0.01], 4, 4, 1, 0.0) == pytest.approx(expected, abs=1e-9)
    assert P.calmar([100, 120, 90, 100, 130, 117], 5, 5, 5) == pytest.approx(0.17 / 0.25, **A)


# ---------------------------------------------------------------- relative strength and rotation
def test_relative_strength_and_line_and_ratio_golden():
    assert R.relative_strength(0.21, 0.10) == pytest.approx(0.10, **A)
    line = R.rs_line([100, 110, 121], [100, 105, 110.25])
    L1, L2 = F(2200, 21), F(48400, 441)                                          # 100*(110/105), 100*(121/110.25)
    assert line[0] == 100.0 and line[1] == pytest.approx(float(L1), **A) and line[2] == pytest.approx(float(L2), **A)
    assert R.rs_ratio(line, 2, 2) == pytest.approx(float(100 * L2 / ((L1 + L2) / 2)), **A)
    assert R.rs_line([100, None, 121], [100, 105, 110.25])[1] is None
    with pytest.raises(ValueError):
        R.rs_line([100], [100, 105])


@pytest.mark.parametrize("ratio, mom, q", [
    (101, 101, "Leading"), (101, 99, "Weakening"), (99, 101, "Improving"), (99, 99, "Lagging"),
    (100, 100, "Lagging"), (100.0001, 100, "Weakening"), (100, 100.0001, "Improving"), (None, 101, None)])
def test_quadrants_including_boundaries(ratio, mom, q):
    assert R.quadrant(ratio, mom) == q


def test_rotation_path_and_transitions():
    path = R.rotation_path([100, 110, 120, 130, 140], 3, 1)
    assert [p["quadrant"] for p in path] == [None, None, None, "Weakening", "Weakening"]   # steady rise = strong but slowing
    assert path[3]["rs_momentum"] == pytest.approx(100 * (100 * 130 / 120) / (100 * 120 / 110) , **A) and path[3]["rs_momentum"] < 100
    p = [{"t": 0, "quadrant": None}, {"t": 1, "quadrant": "Lagging"}, {"t": 2, "quadrant": "Lagging"},
         {"t": 3, "quadrant": "Improving"}, {"t": 4, "quadrant": None}, {"t": 5, "quadrant": "Leading"}]
    assert R.transitions(p) == [(3, "Lagging", "Improving"), (5, "Improving", "Leading")]


# ---------------------------------------------------------------- participation
def test_median_dispersion_and_chained_median():
    assert participation.median_return({"A": .1, "B": .2, "C": .3, "D": None}) == pytest.approx(.2)
    assert participation.median_return({"a": 1, "b": 2, "c": 3, "d": 4}) == 2.5
    assert participation.median_return({"a": None}) is None
    d = participation.dispersion({"a": .01, "b": .02, "c": .04, "d": .05, "e": None})
    assert d["n"] == 4 and d["std"] == pytest.approx(math.sqrt(0.001 / 3), **A)
    assert d["iqr"] == pytest.approx(0.0425 - 0.0175, **A) and d["mad"] == pytest.approx(0.015, **A)
    assert participation.chain_median_index([0.1, None, 0.1]) == [pytest.approx(110.0), None, pytest.approx(121.0)]


def test_trend_participation_counts_history_gaps_explicitly():
    closes = {"A": [1, 2, 3, 4, 5], "B": [5, 4, 3, 2, 1], "C": [1, None, 3, 4, 5],
              "D": [1, 2], "F": [1, 2, None, 4, 5]}
    r = participation.trend_participation(closes, 4, 3)
    assert (r["above"], r["valid"], r["not_enough_history"]) == (2, 3, 2)
    assert r["pct_above"] == pytest.approx(200 / 3, **A)
    assert participation.trend_participation({"D": [1, 2]}, 1, 3)["pct_above"] is None


def test_up_down_volume_excludes_missing_without_guessing():
    r = participation.up_down_volume({"A": .01, "B": -.02, "C": 0.0, "D": None},
                                     {"A": 100, "B": 300, "C": 50, "D": 70})
    assert (r["up_volume"], r["down_volume"], r["flat_volume"], r["excluded"]) == (100, 300, 50, 1)
    assert r["up_ratio"] == pytest.approx(100 / 450) and r["down_ratio"] == pytest.approx(300 / 450)


# ---------------------------------------------------------------- liquidity
def test_turnover_uses_the_same_member_set_for_numerator_and_denominator():
    s = liquidity.liquidity_summary({"A": 1000, "B": 500, "C": None, "D": 0},
                                    {"A": 20000, "B": 5000, "C": 3000, "D": 1000})
    assert s["total_value"] == 1500 and s["median_value"] == 500 and s["active_symbols"] == 2
    assert s["turnover"] == pytest.approx(1500 / 26000) and s["turnover_members"] == 3   # C excluded from BOTH
    assert liquidity.liquidity_summary({}, {})["turnover"] is None


def test_liquidity_momentum_windows():
    v = [10, 10, 10, 10, 20, 20]
    assert liquidity.liquidity_momentum(v, 5, 2, 4) == pytest.approx(1.0)               # 20 vs 10
    assert liquidity.liquidity_momentum(v, 5, 2, 5) is None                              # history window incomplete
    assert liquidity.liquidity_momentum([10, None, 10, 10, 20, 20], 5, 2, 4) is None


# ---------------------------------------------------------------- health score
W2, D2 = {"rs": .7, "risk": .3}, {"rs": 1, "risk": -1}


def test_health_score_golden_percentile_and_inverted_risk():
    f = {"G1": {"rs": 1, "risk": .1}, "G2": {"rs": 2, "risk": .2}, "G3": {"rs": 3, "risk": .3}}
    s = health.health_scores(f, W2, D2, 0.6)
    assert s["G1"]["score"] == pytest.approx(.7 * (100 / 6) + .3 * (100 - 100 / 6), **A)      # 36.667
    assert s["G2"]["score"] == pytest.approx(50.0, **A)
    assert s["G3"]["score"] == pytest.approx(.7 * (100 - 100 / 6) + .3 * (100 / 6), **A)     # 63.333
    assert all(v["confidence"] == pytest.approx(1.0) for v in s.values())


def test_health_missing_factor_is_not_zero_and_confidence_gates_publication():
    f = {"G1": {"rs": 1, "risk": .1}, "G2": {"rs": 2, "risk": .2}, "G3": {"rs": 3, "risk": None}}
    ok = health.health_scores(f, W2, D2, 0.6)["G3"]
    assert ok["confidence"] == pytest.approx(0.7) and ok["score"] == pytest.approx(100 * (2.5 / 3), **A)  # rs rank only
    assert health.health_scores(f, W2, D2, 0.8)["G3"]["score"] is None
    with pytest.raises(ValueError):
        health.health_scores(f, {"rs": .5, "risk": .3}, D2)
    only_one = health.health_scores({"G1": {"rs": 1, "risk": .1}, "G2": {"rs": None, "risk": .2}}, W2, D2, 0.0)
    assert "rs" not in only_one["G1"]["components"]                                         # cannot rank a single group


# ---------------------------------------------------------------- capped index in the builder
def test_capped_price_index_golden_and_infeasible_ceiling(db):  # noqa: F811
    cfg = BuildConfig(max_gap_sessions=1, min_count_coverage=0.0, min_coverage=0.5, max_weight=0.35)
    r = build_from_holdings(db, cfg=cfg)["S1"]
    # D1 weights by cap .4/.2/.4 -> ceiling .35: A=.35, C=.35, B=.30 ; return = .35*.10 + 0 + .35*.05
    assert r.series["sector_capped_price"][1].ret == pytest.approx(0.0525, abs=1e-15)
    w = {m.ins_code: m.weight_prev for m in r.member_days if m.index_code == "sector_capped_price" and m.date == D[1]}
    assert w == pytest.approx({"A": .35, "B": .30, "C": .35}, abs=1e-15)
    assert "sector_capped_price" not in build_from_holdings(db, cfg=BuildConfig(max_gap_sessions=1, min_count_coverage=0.0, min_coverage=.5))["S1"].series
    bad = build_from_holdings(db, cfg=BuildConfig(max_gap_sessions=1, min_count_coverage=0.0, min_coverage=.5, max_weight=0.30))["S1"]
    assert {p.status for p in bad.series["sector_capped_price"]} == {"CAP_INFEASIBLE"}      # 3 * 0.30 < 1
    assert bad.chain_gaps["sector_capped_price"] == 3 and all(p.level is None for p in bad.series["sector_capped_price"])


# ---------------------------------------------------------------- boundary cases found by mutation testing
def test_recovery_counts_when_level_returns_exactly_to_the_prior_peak():
    s = P.drawdown_stats([100, 120, 90, 120])
    assert s["recovery_sessions"] == 1 and s["max_drawdown"] == pytest.approx(-0.25)


def test_close_equal_to_its_average_is_not_above_the_average():
    r = participation.trend_participation({"A": [3, 1, 2]}, 2, 3)           # SMA = 2, close = 2
    assert (r["above"], r["valid"]) == (0, 1) and r["pct_above"] == 0.0


def test_turnover_excludes_a_member_without_market_cap_from_numerator_and_denominator():
    s = liquidity.liquidity_summary({"A": 1000, "B": 500, "E": 100}, {"A": 20000, "B": 5000, "E": None})
    assert s["total_value"] == 1600                                           # E's value is real activity ...
    assert s["turnover"] == pytest.approx(1500 / 25000) and s["turnover_members"] == 2   # ... but not in the ratio
