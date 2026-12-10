"""Builder + v5 adapter tests on a SYNTHETIC database created with the real v5 DDL.

The DDL is copied from the tsetmc_holders project (database/migrations.py, database/sqlite.py).
All data below is invented for testing and is NOT market data. Expected values were derived by
hand with exact fractions (see comments), not produced by the code under test.

Scenario (sessions D0..D3 = 2026-03-01..04, one sector S1 with members A, B, C):
  shares  A 1000, B 1000, C 500 (C -> 1000 on D3, a corporate action day with a price-adjustment record)
  raw     A 10, 11, 11, 12.1 | B 5, 5, (no trade D2), 5.5 | C 20, 21, 22, 11
  adj     A, B same as raw   | C 10, 10.5, 11, 11 (vendor back-adjusted)
  N is classified only on D3 (never back-filled); E is an ETF (excluded by the universe table).
"""
from __future__ import annotations

import hashlib
import sqlite3
from fractions import Fraction as F

import pytest

from sector_index_v2.core.builder import BuildConfig
from sector_index_v2.data.v5_source import V5Source, build_from_v5

DDL = [
    """CREATE TABLE equity_universe (ins_code TEXT PRIMARY KEY, symbol TEXT, symbol_normalized TEXT, name TEXT, cisin TEXT,
       market TEXT NOT NULL, kind TEXT NOT NULL, decision TEXT NOT NULL, exclusion_category TEXT, flow_title TEXT,
       cgr_val_cot TEXT, etf_issued_units INTEGER, nav NUMERIC, info_status TEXT, discovered_at TEXT, updated_at TEXT,
       flow INTEGER, cgr_val_cot_title TEXT, classification_reason TEXT)""",
    """CREATE TABLE trading_days (ins_code TEXT NOT NULL, date TEXT NOT NULL, jalali_date TEXT NOT NULL,
       is_trading_day INTEGER NOT NULL, p_closing NUMERIC, p_last NUMERIC, p_first NUMERIC, p_min NUMERIC, p_max NUMERIC,
       p_yesterday NUMERIC, trades_count INTEGER, volume NUMERIC, value NUMERIC, source_url TEXT, retrieved_at TEXT,
       PRIMARY KEY (ins_code, date))""",
    """CREATE TABLE company_share_counts (ins_code TEXT NOT NULL, date TEXT NOT NULL, total_shares INTEGER,
       previous_total_shares INTEGER, total_shares_change INTEGER, basis TEXT NOT NULL,
       data_available INTEGER NOT NULL DEFAULT 1, effective_date TEXT, source TEXT, source_url TEXT, retrieved_at TEXT,
       note TEXT, PRIMARY KEY (ins_code, date))""",
    """CREATE TABLE instrument_classification_history (ins_code TEXT NOT NULL, observed_at TEXT NOT NULL, effective_from TEXT,
       effective_to TEXT, sector_code TEXT, sector_name TEXT, subsector_code TEXT, subsector_name TEXT,
       membership_basis TEXT NOT NULL, quality_status TEXT NOT NULL, source_endpoint TEXT NOT NULL, source_url TEXT NOT NULL,
       raw_json TEXT, PRIMARY KEY(ins_code, observed_at))""",
    """CREATE TABLE instrument_adjusted_prices (ins_code TEXT NOT NULL, date TEXT NOT NULL, open NUMERIC, high NUMERIC,
       low NUMERIC, close NUMERIC NOT NULL, volume INTEGER, provider TEXT NOT NULL, source_endpoint TEXT NOT NULL,
       source_url TEXT NOT NULL, raw_json TEXT, retrieved_at TEXT NOT NULL, PRIMARY KEY(ins_code,date,provider))""",
    """CREATE TABLE price_adjustment_observations (ins_code TEXT NOT NULL, date TEXT NOT NULL, p_closing_adjusted NUMERIC,
       p_closing_not_adjusted NUMERIC, corporate_type_code TEXT, source_url TEXT NOT NULL, raw_json TEXT NOT NULL,
       retrieved_at TEXT NOT NULL, PRIMARY KEY(ins_code,date))""",
]
D = ["2026-03-01", "2026-03-02", "2026-03-03", "2026-03-04"]
RAW = {"A": [10, 11, 11, 12.1], "B": [5, 5, None, 5.5], "C": [20, 21, 22, 11],
       "N": [9, 9, 9, 9], "X": [7, 7.7, 7.7, 8.47], "E": [100, 100, 100, 100]}
ADJ = {"A": [10, 11, 11, 12.1], "B": [5, 5, None, 5.5], "C": [10, 10.5, 11, 11], "X": [7, 7.7, 7.7, 8.47]}
SHARES = {"A": 1000, "B": 1000, "C": 500, "N": 100, "X": 100, "E": 100}
OBS = "T08:00:00+03:30"


@pytest.fixture()
def db(tmp_path):
    p = tmp_path / "v5.sqlite"
    c = sqlite3.connect(p)
    for s in DDL:
        c.execute(s)
    for ins in RAW:
        kind, dec = ("etf", "excluded") if ins == "E" else ("ordinary_equity", "eligible")
        c.execute("insert into equity_universe(ins_code,symbol,market,kind,decision) values(?,?,?,?,?)", (ins, ins, "TSE", kind, dec))
        c.execute("insert into company_share_counts(ins_code,date,total_shares,basis) values(?,?,?,'dated_instrument_history')", (ins, D[0], SHARES[ins]))
        for d, px in zip(D, RAW[ins]):
            if px is None:   # no-trade row: placeholder price, no trades (must never be used)
                c.execute("insert into trading_days(ins_code,date,jalali_date,is_trading_day,p_closing,trades_count) values(?,?,?,0,1000,0)", (ins, d, "x"))
            else:
                c.execute("insert into trading_days(ins_code,date,jalali_date,is_trading_day,p_closing,trades_count) values(?,?,?,1,?,10)", (ins, d, "x", px))
    c.execute("insert into company_share_counts(ins_code,date,total_shares,total_shares_change,basis) values('C',?,1000,500,'dated_instrument_history')", (D[3],))
    c.execute("insert into price_adjustment_observations values('C',?,11,11,'1','u','{}','t')", (D[3],))
    for ins, px_list in ADJ.items():
        for d, px in zip(D, px_list):
            if px is not None:
                c.execute("insert into instrument_adjusted_prices(ins_code,date,close,provider,source_endpoint,source_url,retrieved_at) values(?,?,?,'brsapi','e','u','t')", (ins, d, px))
    cls = [("A", D[0], "S1"), ("B", D[0], "S1"), ("C", D[0], "S1"), ("E", D[0], "S1"), ("X", D[0], "S2"), ("N", D[3], "S1")]
    for ins, d, g in cls:
        c.execute("insert into instrument_classification_history(ins_code,observed_at,sector_code,sector_name,membership_basis,quality_status,source_endpoint,source_url) values(?,?,?,?,'first_observed','partial','e','u')", (ins, d + OBS, g, "name " + g))
    c.commit(); c.close()
    return str(p)


CFG = BuildConfig(max_gap_sessions=1, min_coverage=0.5)


def lv(res, code, i):
    return res.series[code][i].level


def test_four_core_series_match_hand_derived_golden(db):
    r = build_from_v5(db, cfg=CFG)["S1"]
    # D1 (weights 10000/5000/10000 = .4/.2/.4): cap = .04+0+.02 = 6 %, equal = (.1+0+.05)/3 = 5 %
    assert r.series["sector_cap_price"][1].ret == pytest.approx(0.06, abs=1e-15)
    assert r.series["sector_equal_price"][1].ret == pytest.approx(0.05, abs=1e-15)
    # D2: B has no trade -> excluded; A 0 %, C +1/21  => 1/43 for both weightings; cap coverage 43/53
    assert r.series["sector_cap_price"][2].ret == pytest.approx(float(F(1, 43)), abs=1e-15)
    assert r.series["sector_cap_price"][2].coverage == pytest.approx(43 / 53, abs=1e-12)
    # final levels
    exp = {
        "sector_cap_price": F(1000) * F(53, 50) * F(44, 43) * F(11, 10),
        "sector_equal_price": F(1000) * F(21, 20) * F(44, 43) * F(11, 10),
        "sector_cap_total_return": F(1000) * F(53, 50) * F(44, 43) * (1 + F(8, 135)),
        "sector_equal_total_return": F(1000) * F(21, 20) * F(44, 43) * (1 + F(21, 320)),
    }
    for code, e in exp.items():
        assert [p.status for p in r.series[code]] == ["BASE", "OK", "OK", "OK"], code
        assert r.series[code][0].level == 1000.0
        assert lv(r, code, 3) == pytest.approx(float(e), abs=1e-9), code
    assert r.chain_gaps == {c: 0 for c in exp}


def test_reference_rows_never_become_prices(db):
    r = build_from_v5(db, cfg=CFG)["S1"]
    d2 = {m.ins_code: m for m in r.member_days if m.index_code == "sector_cap_price" and m.date == D[2]}
    assert d2["B"].ret is None and d2["B"].reason == "no_valid_price_today"      # placeholder 1000 ignored


def test_corporate_action_day_excluded_from_raw_but_kept_in_total_return(db):
    r = build_from_v5(db, cfg=CFG)["S1"]
    raw = {m.ins_code: m for m in r.member_days if m.index_code == "sector_cap_price" and m.date == D[3]}
    tr = {m.ins_code: m for m in r.member_days if m.index_code == "sector_cap_total_return" and m.date == D[3]}
    assert raw["C"].ret is None and raw["C"].reason == "corporate_action_unresolved"
    assert tr["C"].ret == 0.0 and tr["C"].reason is None
    assert r.series["sector_cap_price"][3].coverage == pytest.approx(16 / 27, abs=1e-12)
    assert r.series["sector_cap_total_return"][3].ret == pytest.approx(float(F(8, 135)), abs=1e-15)


def test_gap_policy_is_explicit_and_reported(db):
    r = build_from_v5(db, cfg=CFG)["S1"]
    b3 = next(m for m in r.member_days if m.index_code == "sector_cap_price" and m.date == D[3] and m.ins_code == "B")
    assert b3.price_age == 1 and b3.ret == pytest.approx(0.10, abs=1e-15)         # 5 -> 5.5 realised over the gap
    strict = build_from_v5(db, cfg=BuildConfig(max_gap_sessions=0, min_coverage=0.0))["S1"]
    # gap not allowed: B has no previous-day price on D2, hence no market-cap weight on D3 -> not in the index that day
    assert not any(m.index_code == "sector_cap_price" and m.date == D[3] and m.ins_code == "B" for m in strict.member_days)
    assert strict.series["sector_cap_price"][3].n_scope == 2                      # only A and C carry weight


def test_membership_is_forward_only_and_universe_filtered(db):
    src = V5Source(db)
    groups, names = src.membership("sector")
    src.close()
    assert groups["S1"]["N"] == [(D[3], None)]                    # prices existed earlier; membership is not back-filled
    assert groups["S1"]["A"] == [(D[0], None)] and names["S2"] == "name S2"
    r = build_from_v5(db, cfg=CFG)["S1"]
    seen = {m.ins_code for m in r.member_days}
    assert seen == {"A", "B", "C"}                                  # N not yet a member, E (ETF) excluded


def test_groups_are_independent(db):
    out = build_from_v5(db, cfg=CFG)
    assert sorted(out) == ["S1", "S2"]
    x = out["S2"].series["sector_cap_price"]
    assert x[1].ret == pytest.approx(0.1, abs=1e-12) and x[3].level == pytest.approx(1000 * 1.1 * 1.0 * 1.1, abs=1e-9)


def test_low_coverage_is_not_published_and_gap_is_counted(db):
    r = build_from_v5(db, cfg=BuildConfig(max_gap_sessions=1, min_coverage=0.9))["S1"]
    s = r.series["sector_cap_price"]
    assert [p.status for p in s] == ["BASE", "OK", "LOW_COVERAGE", "LOW_COVERAGE"]
    assert s[2].level is None and s[3].level is None and r.chain_gaps["sector_cap_price"] == 2


def test_rebalance_frequency_changes_equal_weights_only(db):
    daily = build_from_v5(db, cfg=BuildConfig(max_gap_sessions=1, min_coverage=0.5, equal_rebalance="daily"))["S1"]
    assert daily.series["sector_equal_price"][2].ret == pytest.approx(float(F(1, 42)), abs=1e-15)  # reset to 1/3 each
    assert daily.series["sector_cap_price"][2].ret == pytest.approx(float(F(1, 43)), abs=1e-15)


def test_source_database_is_never_modified(db):
    h = lambda: hashlib.sha256(open(db, "rb").read()).hexdigest()
    before = h()
    build_from_v5(db, cfg=CFG)
    assert h() == before


@pytest.mark.parametrize("drop_sql", [
    "delete from price_adjustment_observations",                                   # only the share-count change signals the event
    "update company_share_counts set total_shares_change=NULL where ins_code='C' and date='2026-03-04'",  # only the price-adjustment record
])
def test_each_corporate_action_source_alone_blocks_the_raw_return(db, drop_sql):
    c = sqlite3.connect(db); c.execute(drop_sql); c.commit(); c.close()
    r = build_from_v5(db, cfg=CFG)["S1"]
    c3 = next(m for m in r.member_days if m.index_code == "sector_cap_price" and m.date == D[3] and m.ins_code == "C")
    assert c3.ret is None and c3.reason == "corporate_action_unresolved"


def test_without_any_event_record_the_raw_return_is_taken_at_face_value(db):
    # Documented limitation: a split with no record in either source cannot be detected (MASTER_PLAN §6).
    c = sqlite3.connect(db)
    c.execute("delete from price_adjustment_observations")
    c.execute("update company_share_counts set total_shares_change=NULL where ins_code='C' and date='2026-03-04'")
    c.commit(); c.close()
    r = build_from_v5(db, cfg=CFG)["S1"]
    c3 = next(m for m in r.member_days if m.index_code == "sector_cap_price" and m.date == D[3] and m.ins_code == "C")
    assert c3.ret == pytest.approx(11 / 22 - 1)        # -50 % taken as a real price move: the known blind spot
