"""Rules adopted from the data project's handoff (draft profile, count coverage, Jalali quarterly rebalance,
per-market benchmarks, RS horizons, documented reconciliation pairs). Synthetic data only."""
from __future__ import annotations

import sqlite3
from fractions import Fraction as F

import pytest

from sector_index_v2.analytics import relative as R
from sector_index_v2.analytics.runner import MIXED_REASON, AnalyticsConfig, analyze_all
from sector_index_v2.core.builder import DRAFT_PROFILE_ID, BuildConfig, MemberData, build_group_indices
from sector_index_v2.data.holdings_source import HoldingsSource, build_from_holdings
from sector_index_v2.validation.reconcile import reconcile_group
from test_sector_index_v2_builder import D, JAL, db  # noqa: F401


def cfg(**kw):
    base = dict(max_gap_sessions=1, min_coverage=0.5, min_count_coverage=0.0, equal_rebalance="monthly")
    base.update(kw)
    return BuildConfig(**base)


# ---------------------------------------------------------------- draft profile is labelled, never silent
def test_default_profile_is_the_labelled_draft_proposal():
    c = BuildConfig()
    assert (c.max_gap_sessions, c.min_coverage, c.min_count_coverage, c.equal_rebalance) == (1, 0.95, 0.90, "quarterly_jalali")
    assert c.profile_id == DRAFT_PROFILE_ID and c.profile_status == "DRAFT_UNAPPROVED"


def test_profile_travels_with_results_and_analysis(db):  # noqa: F811
    res = build_from_holdings(db, cfg=cfg())
    assert res["S1"].config.profile_status == "DRAFT_UNAPPROVED"
    src = HoldingsSource(db); cal, _ = src.calendar_with_jalali(["A", "B", "C"]); src.close()
    a = analyze_all(res, cal, {}, AnalyticsConfig(health_window=2))
    assert a["groups"]["S1"]["methodology_profile"] == {"id": DRAFT_PROFILE_ID, "status": "DRAFT_UNAPPROVED"}


# ---------------------------------------------------------------- two coverage gates
def test_count_coverage_gate_uses_expected_members_not_members_with_prices(db):  # noqa: F811
    s = build_from_holdings(db, cfg=cfg(min_count_coverage=0.9))["S1"].series["sector_cap_price"]
    # expected members = membership at t-1 (A, B, C). D1: 3/3. D2: B has no trade -> 2/3. D3: C is excluded for its event -> 2/3.
    assert [p.status for p in s] == ["BASE", "OK", "LOW_COUNT_COVERAGE", "LOW_COUNT_COVERAGE"]
    assert [p.count_coverage for p in s[1:]] == [pytest.approx(1.0), pytest.approx(2 / 3), pytest.approx(2 / 3)]
    assert [p.level is None for p in s] == [False, False, True, True]
    ok = build_from_holdings(db, cfg=cfg(min_count_coverage=0.6))["S1"].series["sector_cap_price"]
    assert [p.status for p in ok] == ["BASE", "OK", "OK", "OK"]


def test_weight_gate_is_checked_before_count_gate(db):  # noqa: F811
    s = build_from_holdings(db, cfg=cfg(min_coverage=0.9, min_count_coverage=0.9))["S1"].series["sector_cap_price"]
    assert s[2].status == "LOW_COVERAGE"            # D2 weight coverage 43/53 = 0.81 < 0.9 (count 2/3 also fails; weight reported first)


# ---------------------------------------------------------------- Jalali quarterly rebalance (weights from the previous close)
def _xy():
    x = {f"s{i}": 100.0 * 1.1 ** i for i in range(4)}
    y = {f"s{i}": 100.0 for i in range(4)}
    return x, y


def _members():
    x, y = _xy()
    dates = ["2025-06-20", "2025-06-21", "2025-06-22", "2025-06-23"]
    mk = lambda ins, c: MemberData(ins, ins, dict(zip(dates, c.values())), dict(zip(dates, c.values())),
                                   [(dates[0], 1000.0)], set(), [(dates[0], None)])
    return dates, [mk("X", x), mk("Y", y)]


def test_quarterly_jalali_rebalance_resets_on_the_first_session_of_tir():
    dates, members = _members()
    jal = dict(zip(dates, ["1404/03/30", "1404/03/31", "1404/04/01", "1404/04/02"]))    # Khordad 30, 31, then 1 and 2 Tir
    s = build_group_indices("G", members, dates, cfg(equal_rebalance="quarterly_jalali"), jal).series["sector_equal_price"]
    # k=1: 50/50 -> +5 %.  k=2 is 1 Tir: weights are reset from the previous close -> 50/50 again -> +5 %.
    # k=3: no reset: holdings X=1.1, Y=1.0 -> weights 11/21, 10/21 -> return 11/21 * 10 % = 11/210.
    assert [round(p.ret, 12) for p in s[1:]] == [pytest.approx(0.05), pytest.approx(0.05), pytest.approx(float(F(11, 210)))]
    assert s[3].level == pytest.approx(float(1000 * F(441, 400) * F(221, 210)), rel=1e-12)


def test_gregorian_month_keeps_drifting_where_the_jalali_quarter_resets():
    dates, members = _members()
    s = build_group_indices("G", members, dates, cfg(equal_rebalance="monthly")).series["sector_equal_price"]
    assert s[2].ret == pytest.approx(float(F(11, 210)))          # same calendar month: no reset on 22 June
    with pytest.raises(ValueError):
        build_group_indices("G", members, dates, cfg(equal_rebalance="quarterly_jalali"))      # no Jalali dates supplied


# ---------------------------------------------------------------- RS horizons: no gap bridging, same maths as the data project
def test_rs_horizon_golden_and_no_gap_bridging():
    g = [100 * 1.1 ** i for i in range(5)]
    b = [100 * 1.05 ** i for i in range(5)]
    assert R.rs_horizon(g, b, 4, 4) == pytest.approx(float(F(11, 10) ** 4 / F(21, 20) ** 4 - 1), rel=1e-12)
    assert R.rs_horizon(g, b, 4, 4) == pytest.approx(R.relative_strength(g[4] / g[0] - 1, b[4] / b[0] - 1), rel=1e-12)
    assert R.rs_horizon([100, None, 121, 133.1, 146.41], b, 4, 4) is None          # one missing level: whole window unusable
    assert R.rs_horizon(g, [100, 105, None, 115.7625, 121.55], 4, 4) is None
    assert R.rs_horizon(g, b, 3, 4) is None and R.rs_horizon(g, b, 4, 0) is None


# ---------------------------------------------------------------- per-market benchmarks
def test_market_buckets_catalogue_and_jalali_calendar_from_the_source(db):  # noqa: F811
    src = HoldingsSource(db)
    assert src.markets()["C"] == "IFB" and src.markets()["A"] == "TSE"
    cal, jal = src.calendar_with_jalali(["A", "B", "C"])
    assert cal == D and jal == JAL
    bm = src.benchmarks_by_market()
    assert sorted(bm) == ["IFB", "TSE"] and bm["TSE"][1]["candidates"] == 1 and bm["IFB"][0][D[0]] == 200.0
    src.close()
    c = sqlite3.connect(db)
    c.execute("update equity_universe set market='IFB_BASE' where ins_code='X'")
    c.execute("insert into market_indices values('AAA','TSE','another','broad_market','tsetmc',1,'u','t')")
    c.execute("insert into market_index_daily(index_code,date,index_close,provider,source_endpoint,source_url,retrieved_at) values('AAA',?,5,'tsetmc','e','u','t')", (D[0],))
    c.commit(); c.close()
    src = HoldingsSource(db)
    assert src.markets()["X"] == "IFB"                                            # IFB Base uses the IFB benchmark
    t = src.benchmarks_by_market()["TSE"]
    assert t[1]["index_code"] == "AAA" and t[1]["candidates"] == 2                # ambiguity is visible, not hidden
    src.close()


def test_conflicting_jalali_dates_fail_closed(db):  # noqa: F811
    c = sqlite3.connect(db); c.execute("update trading_days set jalali_date='1404/12/99' where ins_code='B' and date=?", (D[1],)); c.commit(); c.close()
    src = HoldingsSource(db)
    with pytest.raises(ValueError):
        src.calendar_with_jalali(["A", "B", "C"])
    src.close()


def test_mixed_market_group_has_no_rs_until_split_and_each_part_uses_its_own_benchmark(db):  # noqa: F811
    res = build_from_holdings(db, cfg=cfg(), split_by_market=True)
    assert sorted(res) == ["S1", "S1|IFB", "S1|TSE", "S2"]
    assert res["S1"].markets == ("IFB", "TSE") and res["S1|TSE"].markets == ("TSE",) and res["S1|IFB"].markets == ("IFB",)
    src = HoldingsSource(db)
    cal, _ = src.calendar_with_jalali(["A", "B", "C"])
    bms = {m: lv for m, (lv, _c) in src.benchmarks_by_market().items()}
    src.close()
    acfg = AnalyticsConfig(health_window=2, rs_horizons=(2,), rs_ratio_window=2, rs_momentum_window=1)
    a = analyze_all(res, cal, bms, acfg)["groups"]
    assert a["S1"]["rs_status"] == MIXED_REASON and a["S1"]["relative_strength"] == {} and a["S1"]["rotation"] == {}
    assert a["S1|TSE"]["rs_status"] == "OK" and a["S1|TSE"]["benchmark_market"] == "TSE"
    assert a["S1|IFB"]["benchmark_market"] == "IFB"
    lv = {p.date: p.level for p in res["S1|TSE"].series["sector_cap_price"] if p.level is not None}
    assert a["S1|TSE"]["relative_strength"]["sector_cap_price"][2] == pytest.approx((lv[D[3]] / lv[D[1]]) / (101 / 101) - 1)
    only_tse = analyze_all(res, cal, {"TSE": bms["TSE"]}, acfg)["groups"]
    assert only_tse["S1|IFB"]["rs_status"] == "benchmark_missing" and only_tse["S1|IFB"]["relative_strength"] == {}


# ---------------------------------------------------------------- reconciliation uses the documented mapping
def test_reconciliation_flags_documented_pairs_and_like_for_like(db):  # noqa: F811
    src = HoldingsSource(db); pr = src.persisted_group_returns("sector", "S1"); src.close()
    r = reconcile_group(build_from_holdings(db, cfg=cfg())["S1"], pr)
    pairs = {k: v for k, v in r.items() if "__vs__" in k}
    assert sorted(k for k, v in pairs.items() if v["documented_pair"]) == [
        "sector_cap_total_return__vs__cap_weighted_return", "sector_equal_total_return__vs__group_total_return"]
    assert pairs["sector_equal_total_return__vs__group_total_return"]["like_for_like"] is False      # monthly, theirs is daily-reset
    d = reconcile_group(build_from_holdings(db, cfg=cfg(equal_rebalance="daily"))["S1"], pr)
    assert d["sector_equal_total_return__vs__group_total_return"]["like_for_like"] is True
    assert "cap input" in pairs["sector_cap_total_return__vs__cap_weighted_return"]["documented_meaning"]


def test_a_listed_member_without_a_previous_price_still_counts_as_expected():
    """Z is a member from the start but first trades on the second session. At t-1 it has no price, hence no weight and
    no return; yet it is an EXPECTED member, so count coverage is 3/4, not 3/3. Missing large or new names must be visible."""
    dates = ["2025-06-20", "2025-06-21", "2025-06-22"]
    flat = lambda ins, closes: MemberData(ins, ins, {d: c for d, c in zip(dates, closes) if c is not None},
                                          {d: c for d, c in zip(dates, closes) if c is not None},
                                          [(dates[0], 1000.0)], set(), [(dates[0], None)])
    members = [flat("A", [100, 101, 102]), flat("B", [100, 100, 100]), flat("C", [100, 99, 99]), flat("Z", [None, 50, 51])]
    s = build_group_indices("G", members, dates, cfg(min_count_coverage=0.9)).series["sector_cap_price"]
    assert s[1].status == "LOW_COUNT_COVERAGE" and s[1].count_coverage == pytest.approx(3 / 4)     # Z expected, not usable
    assert s[2].status == "OK" and s[2].count_coverage == pytest.approx(1.0)                          # Z has a previous price now
    assert s[2].n_scope == 4
