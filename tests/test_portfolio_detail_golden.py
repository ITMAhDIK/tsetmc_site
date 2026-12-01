"""Step 7 golden tests for ``PortfolioService.portfolio_detail``.

Written BEFORE refactoring the method. The real SQLite lookups run against disposable databases; the
collaborators that are NOT part of the refactor (linked identity ids, holder positions, history
observations and summary builder, sector reference/accumulator, historical-exit classifier) are replaced by
recording doubles, so the tests pin exactly what ``portfolio_detail`` does with them: call order, arguments,
SQL, CISIN collapse, tiering, valuation, enrichment, connection lifecycle, errors and the output shape.

``tests/test_portfolio_service.py`` keeps covering the real collaborators end to end.

Fixture limitation: the source database DDL is external to this repository; the tables below carry only the
columns this method reads. Behaviour that looks odd is pinned as-is and the test says so.
"""
from __future__ import annotations

import sqlite3

import pytest

import server
from server import ApiError
from site_api.portfolio_service import PortfolioService

LIVE_DDL = """
CREATE TABLE shareholders (id_scheme TEXT, shareholder_id INTEGER, name TEXT, identity_status TEXT,
    shareholder_type TEXT, first_seen_date TEXT, last_seen_date TEXT);
CREATE TABLE companies (ins_code TEXT, cisin TEXT);
CREATE TABLE company_daily (ins_code TEXT, date TEXT);
"""
SIDE_DDL = """
CREATE TABLE site_investors (id_scheme TEXT, shareholder_id INTEGER, linked_records_count INTEGER,
    verified_links_count INTEGER, inferred_links_count INTEGER);
"""
INVALID_ID = "شناسه سرمایه‌گذار نامعتبر است."
INVALID_DATE = "تاریخ مبنا باید YYYY-MM-DD باشد."


class Env:
    """A PortfolioService with real SQLite files and recording collaborator doubles."""

    def __init__(self, tmp_path, *, ready=True):
        self.events = []
        self.closed = []
        self.live_conns, self.side_conns = [], []
        self.live_sql, self.side_sql = [], []
        self.ready = ready
        self.ids = []
        self.positions = []
        self.summary, self.symbols, self.series = {"observations_count": 0}, [], []
        self.sector_result = {"status": "registry_missing"}
        self.registry = ("REGISTRY", "CATEGORIES", {"source": "test"})
        self.exit_status = lambda last_obs, latest, shares: "unknown"
        self.errors = {}
        outer = self

        class LiveConn(sqlite3.Connection):
            def close(self):
                outer.closed.append("live")
                super().close()

        class SideConn(sqlite3.Connection):
            def close(self):
                outer.closed.append("side")
                super().close()

        self.live_path, self.side_path = tmp_path / "live.sqlite", tmp_path / "side.sqlite"
        for path, ddl in ((self.live_path, LIVE_DDL), (self.side_path, SIDE_DDL)):
            con = sqlite3.connect(path)
            con.executescript(ddl)
            con.commit()
            con.close()

        def open_live():
            outer.events.append(("open_live",))
            con = sqlite3.connect(self.live_path, factory=LiveConn)
            con.row_factory = sqlite3.Row
            con.set_trace_callback(outer.live_sql.append)
            outer.live_conns.append(con)
            return con

        def open_side():
            outer.events.append(("open_sidecar",))
            con = sqlite3.connect(self.side_path, factory=SideConn)
            con.row_factory = sqlite3.Row
            con.set_trace_callback(outer.side_sql.append)
            outer.side_conns.append(con)
            return con

        def require_ready(sc):
            outer.events.append(("require_ready", sc is outer.side_conns[-1]))
            if not outer.ready:
                raise ApiError(503, "not ready")

        def classify(last_obs, latest, shares):
            outer.events.append(("classify", last_obs, latest, shares))
            return outer.exit_status(last_obs, latest, shares)

        def load_sector_reference(site_dir):
            outer.events.append(("load_sector_reference", site_dir))
            return outer.registry

        class Accumulator:
            def result(self_inner):
                outer.events.append(("accumulator.result",))
                return outer.sector_result

        self.accumulator = Accumulator()

        def accumulator_factory(**kwargs):
            outer.events.append(("accumulator_factory", kwargs))
            return outer.accumulator

        def build_history(observations, *, sector_accumulator):
            outer.events.append(("build_history", observations, sector_accumulator is outer.accumulator))
            if "build" in outer.errors:
                raise outer.errors["build"]
            return outer.summary, outer.symbols, outer.series

        unused = lambda *a, **k: None  # noqa: E731 - collaborators portfolio_detail never calls
        self.service = PortfolioService(
            sidecar=open_side, live=open_live, site_dir="SITE_DIR", require_ready=require_ready,
            majority_twin_map=unused, like_or_clause=unused, q_str=server._q_str, q_int=server._q_int,
            norm_date=server._norm_date, fmt_jalali_date=server.fmt_jalali_date,
            gregorian_yyyymmdd_to_jalali=server.gregorian_yyyymmdd_to_jalali,
            ownership_percent_for_date=unused, classify_portfolio_change=unused,
            classify_historical_exit=classify, build_portfolio_history_summary=build_history,
            load_sector_reference=load_sector_reference,
            sector_affinity_accumulator_factory=accumulator_factory)

        self.iter_marker = object()

        def linked_ids(live, sc, scheme, sh_id):
            outer.events.append(("linked_ids", live is outer.live_conns[-1], sc is outer.side_conns[-1],
                                 scheme, sh_id))
            if "ids" in outer.errors:
                raise outer.errors["ids"]
            return outer.ids

        def holder_positions(live, sc, ids, as_of):
            outer.events.append(("holder_positions", live is outer.live_conns[-1],
                                 sc is outer.side_conns[-1], ids is outer.ids, as_of))
            return outer.positions

        def iter_history(live, ids, pair, as_of_dashed=None):
            outer.events.append(("iter_history", live is outer.live_conns[-1], ids is outer.ids, pair,
                                 as_of_dashed))
            return outer.iter_marker

        self.service._linked_identity_ids = linked_ids
        self.service._holder_positions = holder_positions
        self.service._iter_portfolio_history_observations = iter_history

    # database setup ------------------------------------------------------------------------
    def live_exec(self, sql, rows):
        con = sqlite3.connect(self.live_path)
        con.executemany(sql, rows)
        con.commit()
        con.close()

    def side_exec(self, sql, rows):
        con = sqlite3.connect(self.side_path)
        con.executemany(sql, rows)
        con.commit()
        con.close()

    def add_registry(self, scheme, sid, name, status, kind, first, last):
        self.live_exec("INSERT INTO shareholders VALUES (?,?,?,?,?,?,?)",
                       [(scheme, sid, name, status, kind, first, last)])

    def add_investor(self, scheme, sid, linked, verified, inferred):
        self.side_exec("INSERT INTO site_investors VALUES (?,?,?,?,?)", [(scheme, sid, linked, verified, inferred)])

    def add_companies(self, rows):
        self.live_exec("INSERT INTO companies VALUES (?,?)", rows)

    def add_daily(self, rows):
        self.live_exec("INSERT INTO company_daily VALUES (?,?)", rows)

    def call(self, investor_id="share_id:123", params=None):
        return self.service.portfolio_detail(investor_id, params or {})

    def event_names(self):
        return [e[0] for e in self.events]


def pos(symbol, ins_code, origin_scheme="share_id", origin_id=123, **h):
    base = {"ins_code": ins_code, "date": "2026-11-18", "jalali_date": "14050827", "shares": 1000,
            "identity_status": "source_id", "close_price": None, "close_price_date": None, "price": None,
            "same_date_total_company_shares": None, "total_company_shares": 10_000}
    base.update(h)
    return (symbol, base, origin_scheme, origin_id)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


# ============================================================================================
# 1. identifier and date validation (before any database access)
# ============================================================================================
@pytest.mark.parametrize("investor_id", ["abc", "", "share_id:abc", "a:b:c", "share_id:", "share_id:1.5", None, 5, ["a:1"]])
def test_invalid_identifiers_are_400_before_any_connection_is_opened(env, investor_id):
    with pytest.raises(ApiError) as caught:
        env.call(investor_id)
    assert (caught.value.status, caught.value.detail) == (400, INVALID_ID)
    assert env.events == []


@pytest.mark.parametrize("investor_id,scheme,number", [
    ("share_id:123", "share_id", 123), ("share_id:12 ", "share_id", 12), ("share_id: 7", "share_id", 7),
    ("share_id:+5", "share_id", 5), ("share_id:-3", "share_id", -3), (":5", "", 5),
    ("share_id:1_0", "share_id", 10),                 # pinned as-is: int() accepts underscores
    ("share_id:١٢٣", "share_id", 123),                # pinned as-is: and Arabic-Indic digits
    ("a:b:c".replace("b:c", "9"), "a", 9),
])
def test_identifier_parsing_is_whatever_int_accepts_after_the_first_colon(env, investor_id, scheme, number):
    payload = env.call(investor_id)
    assert payload["investor"]["id"] == investor_id                          # echoed raw
    assert ("linked_ids", True, True, scheme, number) in env.events


@pytest.mark.parametrize("raw", ["abc", "2026-13-45", "2026-02-30", "26-11-18", "2026-11-18x", "20261301"])
def test_an_unparsable_as_of_date_is_400_before_any_connection_is_opened(env, raw):
    with pytest.raises(ApiError) as caught:
        env.call(params={"as_of_date": [raw]})
    assert (caught.value.status, caught.value.detail) == (400, INVALID_DATE)
    assert env.events == []


@pytest.mark.parametrize("raw,expected", [
    (None, None), ("", None), ("   ", None),          # blank means "not given"
    ("20261118", "2026-11-18"), ("2026/11/18", "2026-11-18"), ("2026-11-18", "2026-11-18"),
    (" 20261118 ", "2026-11-18"),
    ("2026-1-5", "2026-1-5"),                         # pinned as-is: strptime accepts it; not zero-padded
])
def test_the_as_of_date_is_normalised_and_forwarded_to_every_collaborator(env, raw, expected):
    env.symbols = [{"symbol": "S", "ins_code": "1001"}]
    env.call(params={} if raw is None else {"as_of_date": [raw]})
    assert ("holder_positions", True, True, True, expected) in env.events
    assert ("iter_history", True, True, ("share_id", 123), expected) in env.events
    factory = next(e for e in env.events if e[0] == "accumulator_factory")[1]
    assert factory["as_of_date"] == expected


# ============================================================================================
# 2. orchestration: order, arguments, lifecycle
# ============================================================================================
def test_collaborators_are_called_in_a_fixed_order_with_exact_arguments(env):
    env.add_registry("share_id", 123, "الف", "verified_same_source_row", "T", "20240101", "20261118")
    env.ids = [("share_id", 123)]
    env.positions = [pos("S", "1001")]
    env.symbols = [{"symbol": "S", "ins_code": "1001", "last_observation_date": "2026-11-18",
                    "last_observation_shares": 5}]
    env.add_companies([("1001", None)])
    env.add_daily([("1001", "2026-11-18")])

    env.call(params={"as_of_date": ["20261118"]})

    assert env.events == [
        ("open_live",), ("open_sidecar",), ("require_ready", True),
        ("linked_ids", True, True, "share_id", 123),
        ("holder_positions", True, True, True, "2026-11-18"),
        ("load_sector_reference", "SITE_DIR"),
        ("accumulator_factory", {
            "registry": "REGISTRY", "categories": "CATEGORIES", "requested_pair": ("share_id", 123),
            "as_of_date": "2026-11-18", "half_life_months": 6.0, "max_price_age_days": 62,
            "rotation_lookback_days": 90, "rotation_scale_pct": 5.0}),
        ("iter_history", True, True, ("share_id", 123), "2026-11-18"),
        ("build_history", env.iter_marker, True),
        ("accumulator.result",),
        ("classify", "2026-11-18", "2026-11-18", 5),
    ]
    assert env.closed == ["live", "side"] or sorted(env.closed) == ["live", "side"]


def test_the_exact_sql_sequence_on_both_connections(env):
    env.add_registry("share_id", 123, "الف", "verified_same_source_row", "T", "20240101", "20261118")
    env.ids = [("share_id", 123)]
    env.positions = [pos("S", "1001")]
    env.symbols = [{"symbol": "S", "ins_code": "1001"}]

    env.call(params={"as_of_date": ["20261118"]})

    assert env.live_sql == [
        "SELECT name, identity_status, shareholder_type,   first_seen_date, last_seen_date FROM shareholders "
        "WHERE id_scheme='share_id' AND shareholder_id=123 LIMIT 1",
        "SELECT ins_code, cisin FROM companies WHERE ins_code IN ('1001')",
        "SELECT ins_code, MAX(date) AS latest_date FROM company_daily WHERE ins_code IN ('1001') "
        "AND date<='2026-11-18' GROUP BY ins_code",
    ]
    assert env.side_sql == [
        "SELECT linked_records_count, verified_links_count,   inferred_links_count FROM site_investors "
        "WHERE id_scheme='share_id' AND shareholder_id=123"]


def test_both_connections_are_closed_on_success(env):
    env.call()
    assert sorted(env.closed) == ["live", "side"]


def test_not_ready_stops_before_any_lookup_and_still_closes_both_connections(env):
    env.ready = False
    with pytest.raises(ApiError) as caught:
        env.call()
    assert (caught.value.status, caught.value.detail) == (503, "not ready")
    assert env.event_names() == ["open_live", "open_sidecar", "require_ready"]
    assert env.live_sql == [] and env.side_sql == []
    assert sorted(env.closed) == ["live", "side"]


@pytest.mark.parametrize("stage", ["ids", "build"])
def test_collaborator_errors_propagate_after_closing_both_connections(env, stage):
    failure = RuntimeError(stage)
    env.errors[stage] = failure
    with pytest.raises(RuntimeError) as caught:
        env.call()
    assert caught.value is failure
    assert sorted(env.closed) == ["live", "side"]


def test_no_position_means_no_companies_query(env):
    env.call()
    assert not any("FROM companies" in sql for sql in env.live_sql)


# ============================================================================================
# 3. exact payloads: investor, evidence, summary
# ============================================================================================
def test_exact_payload_for_an_unknown_investor_with_nothing_found(env):
    assert env.call("share_id:123") == {
        "investor": {"id": "share_id:123", "canonical_name": "نامشخص", "verification_status": "unresolved"},
        "identity_evidence": {
            "registry_identity_status": None, "shareholder_type": None, "first_seen_date_jalali": None,
            "last_seen_date_jalali": None, "linked_records_count": 0, "verified_links_count": 0,
            "inferred_links_count": 0, "positions_by_tier": {"confirmed": 0, "probable": 0, "uncertain": 0},
            "linked_identity_ids": []},
        "summary": {"confirmed_combined_value_rial": 0, "probable_combined_value_rial": 0,
                    "positions_missing_price_count": 0, "confirmed_companies_count": 0,
                    "probable_companies_count": 0, "uncertain_candidates_count": 0},
        "history_series": [],
        "sector_affinity": {"status": "registry_missing", "registry": {"source": "test"}},
        "historical_summary": {"observations_count": 0},
        "historical_symbols": [],
        "confirmed_positions": [], "probable_positions": [], "uncertain_candidates": [],
    }


def test_exact_payload_with_registry_investor_row_positions_and_history(env):
    env.add_registry("share_id", 123, "سرمایه‌گذار الف", "verified_same_source_row", "حقیقی",
                     "20240101", "20261118")
    env.add_investor("share_id", 123, 3, 1, 2)
    env.ids = [("share_id", 123), ("holder_id", 9)]
    env.positions = [
        pos("فولاد", "1001", shares=1000, close_price=2600.0, close_price_date="2026-11-17"),
        pos("شبندر", "1002", "holder_id", 9, shares=500, price=0, date="2026-11-10", jalali_date="1405/08/19",
            same_date_total_company_shares=0, total_company_shares=2000, identity_status="verified_same_source_row"),
    ]
    env.add_companies([("1001", None), ("1002", None)])
    env.summary = {"observations_count": 2}
    env.symbols = [
        {"symbol": "فولاد", "ins_code": "1001", "last_observation_date": "2026-11-18",
         "last_observation_shares": 1000},
        {"symbol": "شبندر", "ins_code": "1002", "last_observation_date": "2026-05-01",
         "last_observation_shares": 0},
        {"symbol": "بدون", "ins_code": None}]
    env.series = [{"date": "2026-11-18", "combined_value_rial": 2_600_000}]
    env.add_daily([("1001", "2026-11-18"), ("1001", "2026-11-10"), ("1002", "2026-06-15"), ("1002", "2026-12-01")])

    def classify(last_obs, latest, shares):
        return "unknown" if latest is None else ("currently_disclosed" if last_obs == latest else "assumed_sold")
    env.exit_status = classify

    payload = env.call("share_id:123", {"as_of_date": ["20261118"]})

    assert payload["investor"] == {"id": "share_id:123", "canonical_name": "سرمایه‌گذار الف",
                                   "verification_status": "verified_same_source_row"}
    assert payload["identity_evidence"] == {
        "registry_identity_status": "verified_same_source_row", "shareholder_type": "حقیقی",
        "first_seen_date_jalali": "1402-10-11", "last_seen_date_jalali": "1405-08-27",
        "linked_records_count": 3, "verified_links_count": 1, "inferred_links_count": 2,   # from site_investors
        "positions_by_tier": {"confirmed": 2, "probable": 0, "uncertain": 0},
        "linked_identity_ids": ["share_id:123", "holder_id:9"]}
    assert payload["summary"] == {
        "confirmed_combined_value_rial": 2_600_000.0, "probable_combined_value_rial": 0,
        "positions_missing_price_count": 1, "confirmed_companies_count": 2, "probable_companies_count": 0,
        "uncertain_candidates_count": 0}
    assert payload["confirmed_positions"] == [
        {"symbol": "فولاد", "observation_date_jalali": "1405-08-27", "shares": 1000,
         "ownership_percent_calculated": 10.0, "price": 2600.0, "price_date": "2026-11-17",
         "price_date_jalali": "1405-08-26", "valuation_status": "valued", "holding_value_rial": 2_600_000.0,
         "id_scheme": "share_id", "shareholder_id": 123, "identity_status": "source_id"},
        # price 0 is not usable; the same-date total 0 falls back to total_company_shares
        {"symbol": "شبندر", "observation_date_jalali": "1405-08-19", "shares": 500,
         "ownership_percent_calculated": 25.0, "price": None, "price_date": "2026-11-10",
         "price_date_jalali": "1405-08-19", "valuation_status": "missing_price", "holding_value_rial": None,
         "id_scheme": "holder_id", "shareholder_id": 9, "identity_status": "verified_same_source_row"}]
    assert payload["probable_positions"] == [] and payload["uncertain_candidates"] == []
    assert payload["history_series"] is env.series
    assert payload["historical_summary"] is env.summary
    assert payload["sector_affinity"] is env.sector_result
    assert payload["sector_affinity"] == {"status": "registry_missing", "registry": {"source": "test"}}
    assert payload["historical_symbols"] is env.symbols
    assert payload["historical_symbols"] == [
        {"symbol": "فولاد", "ins_code": "1001", "last_observation_date": "2026-11-18",
         "last_observation_shares": 1000, "latest_company_observation_date": "2026-11-18",
         "exit_status": "currently_disclosed", "exit_status_label": "currently_disclosed"},
        {"symbol": "شبندر", "ins_code": "1002", "last_observation_date": "2026-05-01",
         "last_observation_shares": 0, "latest_company_observation_date": "2026-06-15",   # 2026-12-01 > as_of
         "exit_status": "assumed_sold", "exit_status_label": "assumed_sold"},
        {"symbol": "بدون", "ins_code": None, "latest_company_observation_date": None,
         "exit_status": "unknown", "exit_status_label": "unknown"}]


def test_the_investor_row_wins_over_derived_counts_even_when_its_values_are_null(env):
    env.add_investor("share_id", 123, None, None, None)
    env.positions = [pos("S", "1001")]
    evidence = env.call()["identity_evidence"]
    assert (evidence["linked_records_count"], evidence["verified_links_count"],
            evidence["inferred_links_count"]) == (None, None, None)


def test_without_an_investor_row_counts_are_derived_from_the_positions(env):
    env.positions = [pos("A", "1001"), pos("B", "1002", "holder_id", 9)]     # unknown registry -> probable twin
    evidence = env.call()["identity_evidence"]
    assert evidence["positions_by_tier"] == {"confirmed": 1, "probable": 1, "uncertain": 0}
    assert (evidence["linked_records_count"], evidence["verified_links_count"],
            evidence["inferred_links_count"]) == (2, 1, 1)


@pytest.mark.parametrize("status,expected", [("verified_same_source_row", "verified_same_source_row"),
                                              ("inferred_exact_match", "inferred_exact_match"),
                                              (None, "unresolved"), ("", "unresolved")])
def test_verification_status_defaults_to_unresolved_when_the_registry_status_is_empty(env, status, expected):
    env.add_registry("share_id", 123, "n", status, "T", None, None)
    assert env.call()["investor"]["verification_status"] == expected


def test_registry_dates_that_are_empty_stay_null(env):
    env.add_registry("share_id", 123, "n", "x", "T", "", None)
    evidence = env.call()["identity_evidence"]
    assert evidence["first_seen_date_jalali"] is None and evidence["last_seen_date_jalali"] is None


# ============================================================================================
# 4. tiering and valuation
# ============================================================================================
@pytest.mark.parametrize("registry_status,twin_tier", [
    ("verified_same_source_row", "confirmed"), ("inferred_exact_match", "probable"), (None, "probable")])
def test_twin_positions_take_their_tier_from_the_registry_status_of_the_requested_id(env, registry_status, twin_tier):
    env.add_registry("share_id", 123, "n", registry_status, "T", None, None)
    env.positions = [pos("OWN", "1001"), pos("TWIN", "1002", "holder_id", 9, close_price=10.0, shares=3)]

    payload = env.call()

    assert [p["symbol"] for p in payload["confirmed_positions"]] == (
        ["OWN", "TWIN"] if twin_tier == "confirmed" else ["OWN"])
    assert [p["symbol"] for p in payload["probable_positions"]] == ([] if twin_tier == "confirmed" else ["TWIN"])
    assert payload["uncertain_candidates"] == [] and payload["summary"]["uncertain_candidates_count"] == 0
    assert payload["identity_evidence"]["positions_by_tier"]["uncertain"] == 0


def test_probable_value_and_missing_price_counts_are_separate_from_confirmed(env):
    env.positions = [
        pos("C1", "1001", close_price=10.0, shares=5),                           # confirmed: 50.0
        pos("C2", "1002", shares=7),                                              # confirmed, no price
        pos("P1", "1003", "holder_id", 9, close_price=4.0, shares=2),             # probable: 8.0
        pos("P2", "1004", "holder_id", 9, shares=None, close_price=4.0),          # probable, no shares
    ]
    summary = env.call()["summary"]
    assert summary == {"confirmed_combined_value_rial": 50.0, "probable_combined_value_rial": 8.0,
                       "positions_missing_price_count": 2, "confirmed_companies_count": 2,
                       "probable_companies_count": 2, "uncertain_candidates_count": 0}


@pytest.mark.parametrize("h,price,value,status", [
    ({"close_price": 100.0, "price": 5, "shares": 2}, 100.0, 200.0, "valued"),    # close price wins
    ({"close_price": None, "price": 5, "shares": 2}, 5, 10, "valued"),            # fallback to source price
    ({"close_price": None, "price": 0, "shares": 2}, None, None, "missing_price"),   # zero is not a price
    ({"close_price": None, "price": -1, "shares": 2}, None, None, "missing_price"),
    ({"close_price": None, "price": None, "shares": 2}, None, None, "missing_price"),
    ({"close_price": 0, "price": 5, "shares": 2}, 0, 0, "valued"),                # pinned: close 0 is kept
    ({"close_price": 100.0, "price": 5, "shares": None}, 100.0, None, "missing_price"),
    ({"close_price": 100.0, "shares": 0}, 100.0, 0.0, "valued"),
])
def test_valuation_rules(env, h, price, value, status):
    env.positions = [pos("S", "1001", **h)]
    [position] = env.call()["confirmed_positions"]
    assert (position["price"], position["holding_value_rial"], position["valuation_status"]) == (price, value, status)


@pytest.mark.parametrize("h,expected", [
    ({"shares": 1, "total_company_shares": 3}, 33.333333),
    ({"shares": 1, "same_date_total_company_shares": 4, "total_company_shares": 3}, 25.0),   # same-date total wins
    ({"shares": 1, "same_date_total_company_shares": 0, "total_company_shares": 4}, 25.0),
    ({"shares": 1, "same_date_total_company_shares": -2, "total_company_shares": 4}, 25.0),
    ({"shares": 1, "same_date_total_company_shares": None, "total_company_shares": None}, None),
    ({"shares": 1, "same_date_total_company_shares": 0, "total_company_shares": 0}, None),
    ({"shares": None, "total_company_shares": 10}, None),
    ({"shares": 0, "total_company_shares": 10}, 0.0),
    ({"shares": 15, "total_company_shares": 10}, 150.0),                       # not clamped
])
def test_same_date_ownership_percentage(env, h, expected):
    env.positions = [pos("S", "1001", **h)]
    assert env.call()["confirmed_positions"][0]["ownership_percent_calculated"] == expected


@pytest.mark.parametrize("h,price_date,price_jalali", [
    ({"close_price_date": "2026-11-17", "date": "2026-11-18"}, "2026-11-17", "1405-08-26"),
    ({"close_price_date": None, "date": "2026-11-18"}, "2026-11-18", "1405-08-27"),
    ({"close_price_date": "", "date": "20261118"}, "20261118", "1405-08-27"),
    ({"close_price_date": None, "date": None}, None, None),
    ({"close_price_date": None, "date": ""}, "", None),
])
def test_price_date_falls_back_to_the_observation_date(env, h, price_date, price_jalali):
    env.positions = [pos("S", "1001", **h)]
    [position] = env.call()["confirmed_positions"]
    assert (position["price_date"], position["price_date_jalali"]) == (price_date, price_jalali)


def test_a_position_missing_a_required_key_raises_key_error(env):
    symbol, h, scheme, sid = pos("S", "1001")
    del h["identity_status"]
    env.positions = [(symbol, h, scheme, sid)]
    with pytest.raises(KeyError, match="identity_status"):
        env.call()
    assert sorted(env.closed) == ["live", "side"]


# ============================================================================================
# 5. CISIN collapse
# ============================================================================================
def test_records_of_one_security_under_sibling_instruments_collapse_to_the_requested_ids_own_record(env):
    env.add_companies([("1001", "IRX"), ("1002", "IRX")])
    env.positions = [pos("OWN", "1001", date="2026-01-01"),
                     pos("TWIN", "1002", "holder_id", 9, date="2026-11-18")]     # twin is more recent
    payload = env.call()
    assert [p["symbol"] for p in payload["confirmed_positions"] + payload["probable_positions"]] == ["OWN"]
    assert payload["identity_evidence"]["linked_records_count"] == 1


def test_without_an_own_record_the_latest_observation_wins_and_none_dates_lose(env):
    env.add_companies([("1001", "IRX"), ("1002", "IRX"), ("1003", "IRX")])
    env.positions = [pos("OLD", "1001", "holder_id", 9, date="2026-01-01"),
                     pos("NONE", "1002", "holder_id", 8, date=None),
                     pos("NEW", "1003", "holder_id", 7, date="2026-11-18")]
    payload = env.call()
    assert [p["symbol"] for p in payload["probable_positions"]] == ["NEW"]


def test_equal_keys_keep_the_first_position_and_survivors_keep_their_original_order(env):
    env.add_companies([("1001", "IRX"), ("1002", "IRX"), ("1003", "IRY"), ("1004", None), ("1005", "")])
    env.positions = [pos("A", "1001", "holder_id", 9, date="2026-11-18"),
                     pos("B", "1002", "holder_id", 8, date="2026-11-18"),     # same key as A: first wins
                     pos("C", "1003", "holder_id", 7, date="2026-02-02"),
                     pos("D", "1004", "holder_id", 6),                        # NULL cisin never collapses
                     pos("E", "1005", "holder_id", 5),                        # empty cisin is ignored too
                     pos("F", "1004", "holder_id", 4)]
    payload = env.call()
    assert [p["symbol"] for p in payload["probable_positions"]] == ["A", "C", "D", "E", "F"]


def test_instruments_without_a_companies_row_are_never_collapsed(env):
    env.positions = [pos("A", "1001"), pos("B", "1001", "holder_id", 9)]
    assert len(env.call()["confirmed_positions"] + env.call()["probable_positions"]) == 2


# ============================================================================================
# 6. historical symbol enrichment
# ============================================================================================
def test_the_latest_company_date_query_is_chunked_and_skips_blank_ins_codes(env):
    env.symbols = [{"symbol": "s%d" % i, "ins_code": "I%04d" % i} for i in range(1203)] + [
        {"symbol": "dup", "ins_code": "I0000"}, {"symbol": "none", "ins_code": ""}, {"symbol": "nul", "ins_code": None}]
    env.add_daily([("I0000", "2026-11-18"), ("I1202", "20261120")])    # one dashed, one compact stored date

    env.call()

    sql = [s for s in env.live_sql if "FROM company_daily" in s]
    assert len(sql) == 3                                              # 500 + 500 + 203 distinct codes
    assert [s.count("'I") for s in sql] == [500, 500, 203]
    assert all("GROUP BY ins_code" in s and "date<=" not in s for s in sql)
    assert all("''" not in s and "NULL" not in s for s in sql)      # blank / null codes are never queried
    by_symbol = {s["symbol"]: s for s in env.symbols}
    assert by_symbol["s0"]["latest_company_observation_date"] == "2026-11-18"
    assert by_symbol["dup"]["latest_company_observation_date"] == "2026-11-18"
    assert by_symbol["s1202"]["latest_company_observation_date"] == "2026-11-20"   # compact -> normalised
    assert by_symbol["none"]["latest_company_observation_date"] is None
    assert by_symbol["nul"]["latest_company_observation_date"] is None


def test_a_historical_item_without_an_ins_code_key_raises_key_error(env):
    # Pinned as-is: collecting codes uses .get(), but the enrichment loop subscripts the key.
    env.symbols = [{"symbol": "x"}]
    with pytest.raises(KeyError, match="ins_code"):
        env.call()
    assert sorted(env.closed) == ["live", "side"]


def test_no_historical_symbols_means_no_company_daily_query(env):
    env.call()
    assert not any("company_daily" in s for s in env.live_sql)


def test_the_as_of_filter_compares_stored_text_so_compact_dates_are_excluded(env):
    env.symbols = [{"symbol": "S", "ins_code": "1001"}]
    env.add_daily([("1001", "20261118"), ("1001", "2026-11-10")])
    env.call(params={"as_of_date": ["2026-11-18"]})
    # pinned as-is: "20261118" <= "2026-11-18" is False as text, so only the dashed row qualifies
    assert env.symbols[0]["latest_company_observation_date"] == "2026-11-10"


def test_the_exit_classifier_receives_the_item_fields_and_labels_follow_its_answer(env):
    env.symbols = [{"symbol": "S", "ins_code": "1001", "last_observation_date": "D", "last_observation_shares": 7}]
    env.exit_status = lambda *_a: "assumed_sold"
    env.call()
    assert ("classify", "D", None, 7) in env.events
    assert env.symbols[0]["exit_status"] == env.symbols[0]["exit_status_label"] == "assumed_sold"


def test_an_unexpected_exit_status_raises_key_error(env):
    env.symbols = [{"symbol": "S", "ins_code": "1001"}]
    env.exit_status = lambda *_a: "weird"
    with pytest.raises(KeyError, match="weird"):
        env.call()
    assert sorted(env.closed) == ["live", "side"]


def test_the_sector_registry_metadata_is_attached_to_the_accumulator_result(env):
    env.sector_result = {"status": "ok", "sectors": [1]}
    env.registry = ("R", "C", {"version": 3})
    payload = env.call()
    assert payload["sector_affinity"] == {"status": "ok", "sectors": [1], "registry": {"version": 3}}
    assert payload["sector_affinity"] is env.sector_result            # the accumulator's dict is mutated in place
