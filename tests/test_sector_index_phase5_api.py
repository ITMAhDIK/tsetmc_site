from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import pytest

from sector_index_service.models.index import (
    IndexDefinition, IndexPoint, IndexSeries, ReturnMethod, WeightingMethod,
)
from sector_index_service.models.constituent import Constituent
from sector_index_service.repositories.index_repository import IndexRepository
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.read_api import SectorIndexReadService, open_readonly_index_connection
from site_api.dispatch import dispatch_api
from site_api.errors import ApiError


def make_series(group: str, multiplier: float = 1.0, count: int = 62) -> IndexSeries:
    definition = IndexDefinition(
        "sector_cap_price", group, WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE,
    )
    start = date(2026, 1, 1)
    points = []
    for offset in range(count):
        day = (start + timedelta(days=offset)).isoformat()
        value = 1000.0 * (1.0 + multiplier * offset * 0.001)
        points.append(IndexPoint(
            day, value, None if offset == 0 else value / points[-1].value - 1.0,
            None, 2,
            {"weights": {"A": 0.6, "B": 0.4}, "active_constituents": ["A", "B"],
             "market_cap": 1_000_000 * multiplier, "advancing_count": 1,
             "declining_count": 1, "constituent_returns": {"A": .01, "B": -.01}},
        ))
    return IndexSeries(definition, tuple(points))


class ApiHarness:
    def __init__(self, path):
        self.path = str(path)
        self.sidecar_path = self.path

    def sidecar(self):
        raise AssertionError("Sector Index GET must not call the legacy write-capable sidecar() helper")


@pytest.fixture
def persisted_indices(tmp_path):
    path = tmp_path / "indices.sqlite"
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    index_repo = IndexRepository(con)
    index_repo.initialize()
    constituents = ConstituentRepository(con)
    constituents.initialize()
    series_a = make_series("10", 1.0)
    series_b = make_series("20", 2.0)
    for series in (series_a, series_b):
        index_repo.save_series(series)
        constituents.replace_group(series.definition.group_code, [
            Constituent("A", series.definition.group_code, "2026-01-01"),
            Constituent("B", series.definition.group_code, "2026-01-01"),
        ])
        constituents.record_series_weights(series)
    con.commit()
    con.close()
    return path


def test_storage_read_model_is_atomic_idempotent_and_contains_daily_metrics(persisted_indices):
    con = sqlite3.connect(persisted_indices)
    con.row_factory = sqlite3.Row
    row = con.execute(
        "SELECT * FROM sector_index_daily WHERE index_id='sector:10:sector_cap_price' "
        "AND date='2026-01-02'"
    ).fetchone()
    assert row["close_value"] == pytest.approx(1001.0)
    assert row["cumulative_return"] == pytest.approx(.001)
    assert row["market_cap"] == 1_000_000
    assert row["constituent_count"] == 2
    assert row["advancing_count"] == 1
    assert row["declining_count"] == 1
    assert con.execute(
        "SELECT COUNT(*) FROM sector_index_daily WHERE index_id='sector:10:sector_cap_price'"
    ).fetchone()[0] == 62
    repo = IndexRepository(con)
    repo.save_series(make_series("10", 1.0))
    assert con.execute(
        "SELECT COUNT(*) FROM sector_index_daily WHERE index_id='sector:10:sector_cap_price'"
    ).fetchone()[0] == 62
    con.close()


def test_api_list_detail_history_and_constituents(persisted_indices):
    api = ApiHarness(persisted_indices)
    items, status, kind = dispatch_api(api, "GET", "/api/v1/sector-indices", {}, {})
    assert status == 200 and kind == "json"
    assert items["total"] == 2
    assert {item["status"] for item in items["items"]} == {"provisional"}
    active_only, _, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices", {"status": ["active"]}, {}
    )
    assert active_only["total"] == 0
    detail, _, _ = dispatch_api(api, "GET", "/api/v1/sector-indices/10", {}, {})
    assert detail["sector_code"] == "10"
    assert {item["status"] for item in detail["indices"]} == {"provisional"}
    assert all(item["latest"] is not None for item in detail["indices"])
    history, _, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices/10/history",
        {"from": ["2026-01-02"], "to": ["2026-01-04"], "index_type": ["sector_cap_price"]}, {},
    )
    assert [row["date"] for row in history["items"]] == [
        "2026-01-02", "2026-01-03", "2026-01-04"
    ]
    constituents, _, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices/10/constituents", {}, {},
    )
    assert constituents["count"] == 2
    assert {row["ins_code"] for row in constituents["items"]} == {"A", "B"}
    assert sum(row["weight"] for row in constituents["items"]) == pytest.approx(1.0)


def test_compare_uses_one_common_base_date_and_percentage_returns(persisted_indices):
    api = ApiHarness(persisted_indices)
    result, status, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices/compare",
        {"sector_codes": ["10,20"], "base_date": ["2026-01-01"],
         "index_type": ["sector_cap_price"]}, {},
    )
    assert status == 200
    assert result["common_dates"][0] == "2026-01-01"
    by_sector = {item["sector_code"]: item for item in result["series"]}
    assert by_sector["10"]["points"][10]["return_pct"] == pytest.approx(1.0)
    assert by_sector["20"]["points"][10]["return_pct"] == pytest.approx(2.0)


def test_compare_rejects_missing_common_base_date_with_http_422(persisted_indices):
    api = ApiHarness(persisted_indices)
    with pytest.raises(ApiError) as error:
        dispatch_api(api, "GET", "/api/v1/sector-indices/compare",
            {"sector_codes": ["10,20"], "base_date": ["2025-12-31"]}, {})
    assert error.value.status == 422


def test_rankings_use_trading_observation_windows(persisted_indices):
    api = ApiHarness(persisted_indices)
    result, status, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices/rankings",
        {"index_type": ["sector_cap_price"], "date": ["2026-03-03"]}, {},
    )
    assert status == 200
    assert set(result["rankings"]) == {"5d", "20d", "60d"}
    assert len(result["rankings"]["5d"]) == 2
    assert result["rankings"]["5d"][0]["sector_code"] == "20"


def test_public_read_only_mode_allows_sector_index_get_but_no_mutations(monkeypatch, persisted_indices):
    api = ApiHarness(persisted_indices)
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "true")
    result, status, _ = dispatch_api(api, "GET", "/api/v1/sector-indices", {}, {})
    assert status == 200 and result["total"] == 2
    with pytest.raises(ApiError) as error:
        dispatch_api(api, "POST", "/api/v1/sector-indices", {}, {})
    assert error.value.status == 403



def test_writer_initialization_migrates_existing_phase1_history_to_api_tables_once():
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript("""
        CREATE TABLE sector_index_definitions (
            code TEXT PRIMARY KEY, group_code TEXT NOT NULL, weighting TEXT NOT NULL,
            return_method TEXT NOT NULL, base_value REAL NOT NULL,
            rebalance_frequency TEXT NOT NULL, shares_basis TEXT NOT NULL,
            currency TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE sector_index_points (
            index_code TEXT NOT NULL, date TEXT NOT NULL, value REAL NOT NULL,
            daily_return REAL, divisor REAL, constituent_count INTEGER NOT NULL,
            metadata_json TEXT NOT NULL, PRIMARY KEY(index_code, date)
        );
        INSERT INTO sector_index_definitions
        (code, group_code, weighting, return_method, base_value, rebalance_frequency, shares_basis, currency)
        VALUES ('sector:77:sector_cap_price', '77', 'capitalization', 'price', 1000,
                'monthly', 'total_shares', 'IRR');
        INSERT INTO sector_index_points
        VALUES ('sector:77:sector_cap_price', '2026-01-01', 1000, NULL, NULL, 1, '{}');
        INSERT INTO sector_index_points
        VALUES ('sector:77:sector_cap_price', '2026-01-02', 1010, 0.01, NULL, 1, '{}');
    """)
    repo = IndexRepository(con)
    repo.initialize()
    storage_rows = con.execute(
        "SELECT date, close_value, cumulative_return FROM sector_index_daily "
        "WHERE index_id='sector:77:sector_cap_price' ORDER BY date"
    ).fetchall()
    assert len(storage_rows) == 2
    assert storage_rows[1]["close_value"] == pytest.approx(1010)
    assert storage_rows[1]["cumulative_return"] == pytest.approx(.01)
    assert con.execute(
        "SELECT COUNT(*) FROM sector_index_storage_migrations "
        "WHERE migration_key='phase1_to_phase5_read_model'"
    ).fetchone()[0] == 1
    con.close()

def test_invalid_history_filters_are_rejected_as_http_422(persisted_indices):
    api = ApiHarness(persisted_indices)
    with pytest.raises(ApiError) as error:
        dispatch_api(api, "GET", "/api/v1/sector-indices/10/history",
            {"from": ["not-a-date"]}, {})
    assert error.value.status == 422


def test_blocked_total_return_history_is_hidden_and_excluded_from_rankings(persisted_indices):
    con = sqlite3.connect(persisted_indices)
    con.row_factory = sqlite3.Row
    repo = IndexRepository(con)
    definition = IndexDefinition(
        "sector_cap_total_return", "10",
        WeightingMethod.CAPITALIZATION, ReturnMethod.TOTAL_RETURN,
    )
    blocked = IndexSeries(
        definition,
        (IndexPoint(
            "2026-01-01", 1000.0, None, None, 2,
            {"readiness_status": "blocked", "readiness_reasons": ["dividend history missing"]},
        ), IndexPoint(
            "2026-01-02", 1010.0, .01, None, 2,
            {"readiness_status": "blocked", "readiness_reasons": ["dividend history missing"]},
        )),
    )
    repo.save_series(blocked)
    con.close()

    api = ApiHarness(persisted_indices)
    history, status, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices/10/history",
        {"index_type": ["sector_cap_total_return"]}, {},
    )
    assert status == 200
    assert history["status"] == "blocked"
    assert history["items"] == []
    detail, _, _ = dispatch_api(api, "GET", "/api/v1/sector-indices/10", {}, {})
    blocked_item = next(x for x in detail["indices"] if x["index_type"] == "sector_cap_total_return")
    assert blocked_item["status"] == "blocked"
    assert blocked_item["latest"] is None
    ranked, _, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices/rankings",
        {"index_type": ["sector_cap_total_return"]}, {},
    )
    assert all(not rows for rows in ranked["rankings"].values())


def test_sector_index_get_uses_readonly_connection_without_schema_or_journal_changes(persisted_indices):
    def fingerprint():
        con = sqlite3.connect(persisted_indices)
        try:
            return {
                "schema_version": con.execute("PRAGMA schema_version").fetchone()[0],
                "user_version": con.execute("PRAGMA user_version").fetchone()[0],
                "journal_mode": con.execute("PRAGMA journal_mode").fetchone()[0],
                "tables": tuple(row[0] for row in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
                )),
            }
        finally:
            con.close()

    before = fingerprint()
    api = ApiHarness(persisted_indices)
    result, status, kind = dispatch_api(api, "GET", "/api/v1/sector-indices", {}, {})
    assert status == 200 and kind == "json"
    assert result["total"] == 2
    assert fingerprint() == before

    readonly = open_readonly_index_connection(str(persisted_indices))
    try:
        assert readonly.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            readonly.execute(
                "UPDATE sector_indices SET status='verified' WHERE sector_code='10'"
            )
    finally:
        readonly.close()


def test_sector_index_get_does_not_create_missing_read_model_tables(tmp_path):
    path = tmp_path / "not-an-index-db.sqlite"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE unrelated(value TEXT)")
    con.commit()
    con.close()
    api = ApiHarness(path)
    with pytest.raises(ApiError) as error:
        dispatch_api(api, "GET", "/api/v1/sector-indices", {}, {})
    assert error.value.status == 503
    verify = sqlite3.connect(path)
    try:
        tables = {row[0] for row in verify.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        assert tables == {"unrelated"}
    finally:
        verify.close()

