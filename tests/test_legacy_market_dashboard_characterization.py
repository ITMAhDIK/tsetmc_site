"""Step 8.3 characterization: market overview, market watch and stock detail (legacy-only routes).

These complement tests/test_market_service.py, which proves the happy path on one fixture. Here the exact
payloads, sort/filter/pagination rules, the 300-second overview cache, readiness behaviour and the
handling of incomplete data are pinned. Behaviour that looks odd is pinned as-is and says so.

Ownership note: "Market Data (proposed)" in docs/architecture/MARKET_API_ROUTE_INVENTORY.md is a proposal;
nothing here assumes or changes ownership.

Fixture limitation: the source database DDL is external to this repository (see legacy_support.py).
"""
from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from legacy_support import KAYAN_ARABIC, KAYAN_PERSIAN, LegacyDb
from server import ApiError, SiteApi

NOT_READY_DETAIL = "داده‌ها هنوز آماده نیستند؛ ساخت کامل Sidecar لازم است."

A, B, C, D, E = "الف", "ب", "پ", "ت", "ث"   # code points: ا<ب<ت<ث<پ (SQLite BINARY collation)


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    for name in ("MARKET_PUBLIC_READ_ONLY", "MARKET_DATA_SERVICE_URL", "OWNERSHIP_SERVICE_URL",
                 "PORTFOLIO_SERVICE_URL", "SCREENER_SERVICE_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def clock(monkeypatch):
    """Controls time.time() as seen by the market service (the overview cache)."""
    now = [1000.0]
    monkeypatch.setattr("site_api.market_service.time", SimpleNamespace(time=lambda: now[0]))
    return now


# ============================================================================================
# market/overview
# ============================================================================================
@pytest.fixture
def overview_db(tmp_path):
    db = LegacyDb(tmp_path, ready=True)
    for ins, symbol, market in (("1", A, "TSE"), ("2", B, "TSE"), ("3", C, "IFB"),
                                ("4", D, "UNKNOWN"), ("5", E, "OTC")):  # OTC is counted in total only
        db.add_watch(ins, symbol, market)
    db.set_meta(earliest_date="20240101", latest_date="20261118", holdings_count="250",
                last_fetch_ts="2026-11-26T18:00:00", top_changes_date_jalali="1405-08-27",
                top_changes=json.dumps([{"symbol": A, "delta": 1.5}], ensure_ascii=False),
                recent_holders=json.dumps([{"holder": "x", "symbol": B}], ensure_ascii=False))
    return db


def test_overview_requires_a_ready_sidecar(tmp_path):
    with pytest.raises(ApiError) as caught:
        LegacyDb(tmp_path).get("/market/overview")
    assert (caught.value.status, caught.value.detail) == (503, NOT_READY_DETAIL)


def test_overview_exact_payload_with_empty_metadata(tmp_path):
    assert LegacyDb(tmp_path, ready=True).get("/market/overview") == ({
        "summary": {"total_companies": 0, "tse_companies": 0, "ifb_companies": 0,
                    "unknown_market_companies": 0, "earliest_date_jalali": None,
                    "latest_date_jalali": None, "total_holdings_rows": 0,
                    "last_updated_at": None},
        "top_ownership_changes": [], "top_changes_date_jalali": None,
        "recently_observed_shareholders": [],
    }, 200, "json")


def test_overview_exact_payload_with_full_metadata(overview_db):
    payload, status, kind = overview_db.get("/market/overview")

    assert (status, kind) == (200, "json")
    assert payload == {
        "summary": {
            "total_companies": 5, "tse_companies": 2, "ifb_companies": 1,
            "unknown_market_companies": 1,          # the "OTC" company only counts in the total
            "earliest_date_jalali": "1402-10-11",   # 2024-01-01
            "latest_date_jalali": "1405-08-27",     # 2026-11-18
            "total_holdings_rows": 250, "last_updated_at": "2026-11-26T18:00:00",
        },
        "top_ownership_changes": [{"symbol": A, "delta": 1.5}],   # JSON stored as text, returned parsed
        "top_changes_date_jalali": "1405-08-27",                  # passed through verbatim
        "recently_observed_shareholders": [{"holder": "x", "symbol": B}],
    }


def test_overview_cache_serves_the_same_payload_for_300_seconds_then_recomputes(overview_db, clock):
    first = overview_db.get("/market/overview")[0]
    overview_db.add_watch("6", "ج", "TSE")
    overview_db.set_meta(holdings_count="999")

    clock[0] = 1299.0   # 299 s later: still cached (the very same object)
    assert overview_db.get("/market/overview")[0] is first
    assert first["summary"]["total_companies"] == 5

    clock[0] = 1300.0   # exactly 300 s: the check is strict (< 300), so it recomputes
    fresh = overview_db.get("/market/overview")[0]
    assert fresh is not first
    assert (fresh["summary"]["total_companies"], fresh["summary"]["total_holdings_rows"]) == (6, 999)


def test_overview_cache_bypasses_the_readiness_check_until_it_expires(overview_db, clock):
    overview_db.get("/market/overview")
    overview_db.delete_meta("last_refresh")  # the sidecar is no longer ready

    clock[0] = 1100.0
    assert overview_db.get("/market/overview")[1] == 200  # pinned as-is: served from cache
    clock[0] = 1300.0
    with pytest.raises(ApiError) as caught:
        overview_db.get("/market/overview")
    assert caught.value.status == 503


def test_overview_cache_is_per_api_instance(overview_db, clock):
    first = overview_db.get("/market/overview")[0]
    other = SiteApi(str(overview_db.source), str(overview_db.sidecar), "", "")
    assert other.market_overview() is not first


def test_overview_corrupt_panel_json_raises_and_is_not_cached(overview_db, clock):
    overview_db.set_meta(top_changes="{not json")
    with pytest.raises(json.JSONDecodeError):  # pinned as-is: not an ApiError, so not a clean 5xx body
        overview_db.get("/market/overview")
    overview_db.set_meta(top_changes="[]")
    assert overview_db.get("/market/overview")[0]["top_ownership_changes"] == []


def test_overview_is_allowed_in_public_read_only_mode(overview_db, monkeypatch):
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "true")
    assert overview_db.get("/market/overview")[1] == 200


# ============================================================================================
# market/watch
# ============================================================================================
WATCH_KEYS = ["symbol", "company_name", "market", "total_company_shares", "disclosed_shareholder_count",
              "disclosed_ownership_percent_sum", "resolved_shareholder_count",
              "resolved_ownership_percent_sum", "resolved_unresolved_count", "resolved_status",
              "resolved_status_note", "raw_ownership_percent_sum", "latest_price", "latest_price_date",
              "market_value", "total_shareholder_count", "latest_date_jalali"]


@pytest.fixture
def watch_db(tmp_path):
    db = LegacyDb(tmp_path, ready=True)
    rows = [
        # ins, symbol, name, market, total_shares, resolved_cnt, resolved_pct, latest_date, market_value
        ("1", A, "شرکت الف", "TSE", 1000, 10, 90.0, "20261118", 5e9),
        ("2", B, "بانک ب", "TSE", 3000, 20, 80.0, "20261101", 1e9),
        ("3", C, "بیمه", "IFB", 2000, 5, 80.0, "20261118", None),
        ("4", D, "\u062a\u062c\u0627\u0631\u064a", "UNKNOWN", None, None, None, None, None),  # Arabic yeh
        ("5", E, "ثبات", "OTC", 500, 1, 10.0, "20250101", 2e9),
    ]
    for ins, symbol, name, market, shares, cnt, pct, last, value in rows:
        db.add_watch(ins, symbol, market, company_name=name, total_company_shares=shares,
                     resolved_shareholder_count=cnt, resolved_ownership_percent_sum=pct,
                     latest_date=last, market_value=value)
    return db


def symbols(payload):
    return [row["symbol"] for row in payload["rows"]]


def test_watch_requires_a_ready_sidecar(tmp_path):
    with pytest.raises(ApiError) as caught:
        LegacyDb(tmp_path).get("/market/watch")
    assert (caught.value.status, caught.value.detail) == (503, NOT_READY_DETAIL)


def test_watch_row_has_exactly_these_keys_in_this_order(watch_db):
    row = watch_db.get("/market/watch")[0]["rows"][0]
    assert list(row) == WATCH_KEYS
    assert row["symbol"] == A and row["resolved_ownership_percent_sum"] == 90.0
    assert row["latest_price"] is None and row["latest_date_jalali"] is None


def test_watch_default_order_is_resolved_percent_desc_then_symbol_with_nulls_last(watch_db):
    payload, status, kind = watch_db.get("/market/watch")
    assert (status, kind) == (200, "json")
    assert payload["total"] == 5
    assert symbols(payload) == [A, B, C, E, D]  # B/C tie at 80.0 -> symbol ascending; NULL last


@pytest.mark.parametrize("params,expected", [
    ({"sort_by": ["disclosed_pct"], "sort_dir": ["asc"]}, [D, E, B, C, A]),    # NULL first when ascending
    ({"sort_by": ["symbol"], "sort_dir": ["ASC"]}, [A, B, D, E, C]),
    ({"sort_by": ["symbol"], "sort_dir": ["DESC"]}, [C, E, D, B, A]),
    ({"sort_by": ["total_shares"]}, [B, C, A, E, D]),
    ({"sort_by": ["disclosed_count"]}, [B, A, C, E, D]),
    ({"sort_by": ["latest_date"]}, [A, C, B, E, D]),                           # A/C tie -> symbol asc
    ({"sort_by": ["market_value"]}, [A, E, B, D, C]),                          # NULL tie -> symbol asc
    ({"sort_by": ["no-such-column"]}, [A, B, C, E, D]),                        # unknown -> default column
    ({"sort_dir": ["sideways"]}, [A, B, C, E, D]),                             # unknown direction -> DESC
    ({"sort_dir": ["asc"]}, [D, E, B, C, A]),                                  # case-insensitive
])
def test_watch_sort_rules(watch_db, params, expected):
    assert symbols(watch_db.get("/market/watch", params)[0]) == expected


@pytest.mark.parametrize("market,expected", [
    ("TSE", [A, B]), ("IFB", [C]), ("UNKNOWN", [D]), ("ALL", [A, B, C, E, D]),
    ("OTC", [A, B, C, E, D]), ("tse", [A, B, C, E, D]), ("", [A, B, C, E, D]),  # anything else = no filter
])
def test_watch_market_filter(watch_db, market, expected):
    payload = watch_db.get("/market/watch", {"market": [market]})[0]
    assert symbols(payload) == expected and payload["total"] == len(expected)


@pytest.mark.parametrize("q,expected", [
    (A, [A]),                                   # symbol match (also appears in the name of nothing else)
    ("بانک", [B]),                              # company name match
    ("ب", [B, C, E]),                           # symbol B + names "بانک ب", "بیمه", "ثبات"
    ("\u062a\u062c\u0627\u0631\u06cc", [D]),    # Persian yeh finds the Arabic-yeh name (variant search)
    ("\u062a\u062c\u0627\u0631\u064a", [D]),    # Arabic yeh as typed
    ("نیست", []),
    ("%", [A, B, C, E, D]),                     # '%' and '_' are stripped, so these match everything
    ("_", [A, B, C, E, D]),
    ("  بانک  ", [B]),                          # q is stripped
])
def test_watch_text_filter(watch_db, q, expected):
    payload = watch_db.get("/market/watch", {"q": [q]})[0]
    assert symbols(payload) == expected and payload["total"] == len(expected)


def test_watch_text_search_is_not_symmetric_for_arabic_queries_against_persian_rows(watch_db):
    # Pinned as-is: only Persian->Arabic variants are generated, so an Arabic-yeh query does not find a
    # row whose name is stored with the Persian yeh ("بیمه").
    assert symbols(watch_db.get("/market/watch", {"q": ["\u0628\u064a\u0645\u0647"]})[0]) == []
    assert symbols(watch_db.get("/market/watch", {"q": ["\u0628\u06cc\u0645\u0647"]})[0]) == [C]


@pytest.mark.parametrize("params,expected,total", [
    ({"limit": ["2"]}, [A, B], 5),
    ({"limit": ["2"], "offset": ["2"]}, [C, E], 5),
    ({"limit": ["2"], "offset": ["4"]}, [D], 5),
    ({"limit": ["2"], "offset": ["99"]}, [], 5),     # beyond the end: empty rows, total unchanged
    ({"limit": ["0"]}, [A], 5),                      # limit clamps up to 1
    ({"offset": ["-4"]}, [A, B, C, E, D], 5),        # negative offset clamps to 0
    ({"limit": ["abc"], "offset": ["x"]}, [A, B, C, E, D], 5),  # unparsable -> defaults (30, 0)
])
def test_watch_pagination(watch_db, params, expected, total):
    payload = watch_db.get("/market/watch", params)[0]
    assert (symbols(payload), payload["total"]) == (expected, total)


def test_watch_limit_is_capped_at_200(tmp_path):
    db = LegacyDb(tmp_path, ready=True)
    for i in range(205):
        db.add_watch(str(i), "s%03d" % i, "TSE", resolved_ownership_percent_sum=float(i))
    payload = db.get("/market/watch", {"limit": ["999"]})[0]
    assert (len(payload["rows"]), payload["total"]) == (200, 205)


def test_watch_is_allowed_in_public_read_only_mode(watch_db, monkeypatch):
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "true")
    assert watch_db.get("/market/watch")[1] == 200


# ============================================================================================
# stocks/{symbol}
# ============================================================================================
@pytest.fixture
def detail_db(tmp_path):
    db = LegacyDb(tmp_path, ready=True)
    db.add_watch(
        "1001", "فولاد", "TSE", company_name="فولاد مبارکه", first_date_jalali="1402-10-11",
        latest_date_jalali="1405-08-27", total_company_shares=1000, resolved_shareholder_count=5,
        disclosed_shareholder_count=7, total_shareholder_count=100,
        total_shareholder_count_note="note-total", resolved_ownership_percent_sum=65.0,
        raw_ownership_percent_sum=72.5, disclosed_ownership_percent_sum=70.5, resolved_unresolved_count=2,
        resolved_status="review", resolved_status_note="note-status", data_completeness="partial",
        latest_price=2600.0, latest_price_date="20261118", market_value=1.5e9)
    db.add_live_row("companies", ins_code="1001", symbol="فولاد", name="فولاد مبارکه",
                    cisin="IR1234567890", total_shares_current=1000)
    return db


def test_stock_detail_exact_payload_for_a_symbol_without_daily_history(detail_db):
    payload, status, kind = detail_db.get("/stocks/فولاد")

    assert (status, kind) == (200, "json")
    assert payload == {
        "instrument": {"symbol": "فولاد", "company_name": "فولاد مبارکه", "market": "TSE",
                       "ins_code": "1001", "cisin": "IR1234567890", "current_issued_shares": 1000,
                       "first_holding_date_jalali": "1402-10-11",
                       "latest_holding_date_jalali": "1405-08-27"},
        "latest_snapshot": {
            "total_company_shares": 1000,
            "disclosed_shareholder_count": 5,           # <- resolved_shareholder_count
            "raw_disclosed_shareholder_count": 7,       # <- disclosed_shareholder_count
            "total_shareholder_count": 100, "total_shareholder_count_note": "note-total",
            "disclosed_ownership_percent_sum": 65.0,    # <- resolved_ownership_percent_sum
            "raw_ownership_percent_sum": 72.5,
            "unresolved_count": 2, "status": "review", "status_note": "note-status",
            "data_completeness": "partial", "latest_price": 2600.0, "latest_price_date": "20261118",
            "market_value": 1.5e9},
        "company_history": [],
        "available_dates": [],
    }


def test_stock_detail_history_mixes_resolved_and_unresolved_days_in_raw_text_order(detail_db):
    daily = detail_db.add_live_row
    daily("company_daily", ins_code="1001", date="20261101",
          disclosed_shareholder_count=8, disclosed_ownership_percent_sum=60.0)
    daily("company_daily", ins_code="1001", date="2026-11-18",          # dashed format
          disclosed_shareholder_count=9, disclosed_ownership_percent_sum=72.5)
    daily("company_daily", ins_code="1001", date="20261120",
          disclosed_shareholder_count=3, disclosed_ownership_percent_sum=10.0)
    daily("company_daily", ins_code="1001", date="20261125",            # compact daily date ...
          disclosed_shareholder_count=4, disclosed_ownership_percent_sum=20.0)
    daily("company_daily", ins_code="9999", date="20261121",            # another instrument
          disclosed_shareholder_count=1, disclosed_ownership_percent_sum=1.0)
    resolved = dict(resolved_count=2, resolved_shares=650, resolved_pct=65.0, raw_count=3, raw_pct=72.5,
                    raw_shares=725, unquantified_count=1, unresolved_count=1, unresolved_shares=75,
                    total_shares=1000, status="review", status_note="رکورد تکراری حل‌نشده")
    detail_db.add_sidecar_row("site_company_daily_dedup", ins_code="1001", date="2026-11-18", **resolved)
    detail_db.add_sidecar_row("site_company_daily_dedup", ins_code="1001", date="2026-11-25", **resolved)
    # Dedup rows must be keyed 'YYYY-MM-DD' (what _norm_date produces). A compact 'YYYYMMDD' key is
    # silently never matched - pinned as-is:
    detail_db.add_sidecar_row("site_company_daily_dedup", ins_code="1001", date="20261120",
                              **{**resolved, "resolved_pct": 99.0})

    history = detail_db.get("/stocks/فولاد")[0]
    matched = {"disclosed_shareholder_count": 2, "disclosed_ownership_percent_sum": 65.0,
               "raw_ownership_percent_sum": 72.5, "raw_shareholder_count": 3, "resolved_shares": 650,
               "resolved": True, "unquantified_count": 1, "unresolved_count": 1,
               "unresolved_shares": 75, "total_shares": 1000, "status": "review",
               "status_note": "رکورد تکراری حل‌نشده"}
    unmatched = {"disclosed_shareholder_count": None, "disclosed_ownership_percent_sum": None,
                 "resolved_shares": None, "resolved": False, "unquantified_count": None,
                 "unresolved_count": None, "unresolved_shares": None, "total_shares": None,
                 "status": None, "status_note": None}

    # Rows come back in raw TEXT order of company_daily.date: 'YYYY-MM-DD' sorts before 'YYYYMMDD'
    # because '-' < '1'.
    assert history["company_history"] == [
        {"date_jalali": "1405-08-27", **matched},
        {"date_jalali": "1405-08-10", **unmatched, "raw_ownership_percent_sum": 60.0,
         "raw_shareholder_count": 8},               # no dedup row: raw values come from the daily row
        {"date_jalali": "1405-08-29", **unmatched, "raw_ownership_percent_sum": 10.0,
         "raw_shareholder_count": 3},               # a compact-keyed dedup row exists but is ignored
        {"date_jalali": "1405-09-04", **matched},   # compact daily date matches a dashed dedup key
    ]
    assert history["available_dates"] == ["1405-09-04", "1405-08-29", "1405-08-10", "1405-08-27"]


def test_stock_detail_without_a_companies_row_keeps_the_rest(detail_db):
    detail_db._side("UPDATE site_watch SET ins_code='7777' WHERE ins_code='1001'")  # no companies row
    detail_db.add_live_row("company_daily", ins_code="7777", date="20261118",
                           disclosed_shareholder_count=4, disclosed_ownership_percent_sum=40.0)

    payload = detail_db.get("/stocks/فولاد")[0]

    assert payload["instrument"]["ins_code"] == "7777"
    assert payload["instrument"]["cisin"] is None and payload["instrument"]["current_issued_shares"] is None
    assert [h["raw_ownership_percent_sum"] for h in payload["company_history"]] == [40.0]


@pytest.mark.parametrize("raw,disclosed,expected", [(None, 70.5, 70.5), (0.0, 70.5, 0.0), (72.5, 70.5, 72.5)])
def test_stock_detail_raw_percent_falls_back_only_when_null(detail_db, raw, disclosed, expected):
    detail_db._side("UPDATE site_watch SET raw_ownership_percent_sum=?, disclosed_ownership_percent_sum=?",
                    (raw, disclosed))
    assert detail_db.get("/stocks/فولاد")[0]["latest_snapshot"]["raw_ownership_percent_sum"] == expected


def test_stock_detail_unknown_symbol_is_404_and_spelling_is_normalised(detail_db):
    with pytest.raises(ApiError) as caught:
        detail_db.get("/stocks/ناموجود")
    assert (caught.value.status, caught.value.detail) == (404, "نماد یافت نشد: ناموجود")

    detail_db.add_watch("1003", KAYAN_ARABIC, "IFB", company_name="کیان")
    assert detail_db.get("/stocks/" + KAYAN_PERSIAN)[0]["instrument"]["symbol"] == KAYAN_ARABIC


def test_stock_detail_does_not_require_a_ready_sidecar(tmp_path):
    db = LegacyDb(tmp_path)  # not ready
    db.add_watch("1001", "فولاد", "TSE")
    db.add_live_row("companies", ins_code="1001", symbol="فولاد", name="n", cisin="c", total_shares_current=1)
    assert db.get("/stocks/فولاد")[1] == 200


def test_stock_detail_with_a_missing_live_table_raises_a_raw_sqlite_error(tmp_path):
    # Pinned as-is: an absent 'companies' table is not translated into an ApiError.
    db = LegacyDb(tmp_path, live_ddl="CREATE TABLE company_daily (ins_code TEXT, date TEXT, "
                                     "disclosed_shareholder_count INTEGER, "
                                     "disclosed_ownership_percent_sum REAL);")
    db.add_watch("1001", "فولاد", "TSE")
    with pytest.raises(sqlite3.OperationalError, match="no such table: companies"):
        db.get("/stocks/فولاد")


def test_stock_detail_is_allowed_in_public_read_only_mode(detail_db, monkeypatch):
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "true")
    assert detail_db.get("/stocks/فولاد")[1] == 200
