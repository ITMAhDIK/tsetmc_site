from __future__ import annotations

import sqlite3

import pytest

from sector_index_service.models.index import (
    IndexDefinition, IndexPoint, IndexSeries, ReturnMethod, WeightingMethod,
)
from sector_index_service.repositories.index_repository import IndexRepository
from site_api.dispatch import dispatch_api
from site_api.errors import ApiError


class ApiHarness:
    """Mirrors the production contract: Sector Index GET routes open the file
    read-only through ``sidecar_path`` and must never call the legacy,
    write-capable ``sidecar()`` helper (WAL enable + schema execution)."""

    def __init__(self, path: str):
        self.path = str(path)
        self.sidecar_path = self.path

    def sidecar(self):
        raise AssertionError(
            "Sector Index GET must not call the legacy write-capable sidecar() helper"
        )


@pytest.fixture
def api_db(tmp_path):
    path = tmp_path / "security.sqlite"
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    repo = IndexRepository(con)
    repo.initialize()
    definition = IndexDefinition(
        "sector_cap_price", "10", WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE,
    )
    repo.save_series(IndexSeries(definition, (
        IndexPoint("2026-01-01", 1000.0, None, None, 1, {"active_constituents": ["A"]}),
        IndexPoint("2026-01-02", 1010.0, .01, None, 1, {"active_constituents": ["A"]}),
    )))
    con.commit()
    con.close()
    return path


def test_sql_injection_payloads_are_data_not_sql(api_db):
    api = ApiHarness(str(api_db))
    payload = "10' OR 1=1 --"
    result, status, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices", {"sector_code": [payload]}, {},
    )
    assert status == 200
    assert result["total"] == 0
    with pytest.raises(ApiError) as error:
        dispatch_api(api, "GET", f"/api/v1/sector-indices/{payload}", {}, {})
    assert error.value.status == 404


def test_query_limits_and_dates_fail_closed(api_db):
    api = ApiHarness(str(api_db))
    for params in (
        {"limit": ["0"]},
        {"limit": ["5001"]},
        {"limit": ["1 OR 1=1"]},
        {"from": ["2026-99-99"]},
    ):
        with pytest.raises(ApiError) as error:
            dispatch_api(api, "GET", "/api/v1/sector-indices/10/history", params, {})
        assert error.value.status == 422


def test_unsupported_series_and_unknown_routes_are_not_exposed(api_db):
    api = ApiHarness(str(api_db))
    for params in (
        {"index_type": ["sector_cap_price;DROP TABLE sector_indices"]},
        {"index_type": ["../../admin"]},
    ):
        with pytest.raises(ApiError) as error:
            dispatch_api(api, "GET", "/api/v1/sector-indices/10/history", params, {})
        assert error.value.status == 422
    with pytest.raises(ApiError) as error:
        dispatch_api(api, "GET", "/api/v1/sector-indices/10/internal/export", {}, {})
    assert error.value.status == 404


def test_public_read_only_rejects_all_mutating_verbs(api_db, monkeypatch):
    api = ApiHarness(str(api_db))
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "true")
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        with pytest.raises(ApiError) as error:
            dispatch_api(api, method, "/api/v1/sector-indices", {}, {})
        assert error.value.status == 403


def test_traversal_and_encoded_admin_paths_do_not_reach_admin_handlers(api_db):
    api = ApiHarness(str(api_db))
    for path in (
        "/api/v1/sector-indices/../../admin/overview",
        "/api/v1/sector-indices/%2e%2e/admin/overview",
        "/api/v1/sector-indices/10/../../admin/errors",
    ):
        with pytest.raises(ApiError) as error:
            dispatch_api(api, "GET", path, {}, {})
        assert error.value.status == 404


def test_repeated_query_parameters_use_first_value_without_sql_side_effects(api_db):
    api = ApiHarness(str(api_db))
    result, status, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices",
        {"sector_code": ["missing", "10"], "status": ["active"]}, {},
    )
    assert status == 200
    assert result["total"] == 0
    con = sqlite3.connect(api_db)
    assert con.execute("SELECT COUNT(*) FROM sector_index_definitions").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM sector_index_points").fetchone()[0] == 2
    con.close()
