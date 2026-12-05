from __future__ import annotations

import sqlite3
import time
from datetime import date, timedelta

from sector_index_service.models.index import (
    IndexDefinition, IndexPoint, IndexSeries, ReturnMethod, WeightingMethod,
)
from sector_index_service.repositories.index_repository import IndexRepository
from site_api.dispatch import dispatch_api


class ApiHarness:
    def __init__(self, path):
        self.path = str(path)

    def sidecar(self):
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection


def _build_load_fixture(connection, group_count=47, constituents_per_group=30, sessions=80):
    repo = IndexRepository(connection)
    repo.initialize()
    series_specs = (
        ("sector_cap_price", WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE),
        ("sector_equal_price", WeightingMethod.EQUAL, ReturnMethod.PRICE),
        ("sector_cap_total_return", WeightingMethod.CAPITALIZATION, ReturnMethod.TOTAL_RETURN),
        ("sector_equal_total_return", WeightingMethod.EQUAL, ReturnMethod.TOTAL_RETURN),
    )
    symbols = [f"INS{i:05d}" for i in range(constituents_per_group)]
    start = date(2026, 1, 1)
    for group_number in range(group_count):
        group = str(10 + group_number)
        for series_code, weighting, return_method in series_specs:
            definition = IndexDefinition(series_code, group, weighting, return_method)
            points = []
            multiplier = 1.0 + group_number / 100.0
            for offset in range(sessions):
                day = (start + timedelta(days=offset)).isoformat()
                value = 1000.0 * (1.0 + multiplier * offset * 0.0005)
                daily_return = None if offset == 0 else multiplier * 0.0005
                weights = {symbol: 1.0 / constituents_per_group for symbol in symbols}
                returns = {symbol: daily_return or 0.0 for symbol in symbols}
                metadata = {
                    "active_constituents": symbols,
                    "weights": weights,
                    "applied_weights": weights,
                    "constituent_returns": returns,
                    "market_cap": 1_000_000_000.0 * multiplier,
                    "advancing_count": constituents_per_group if offset else None,
                    "declining_count": 0 if offset else None,
                }
                points.append(IndexPoint(day, value, daily_return, None, constituents_per_group, metadata))
            repo.save_series(IndexSeries(definition, tuple(points)))
    connection.commit()


def test_api_query_load_with_47_groups_188_series_and_1410_constituents(tmp_path):
    path = tmp_path / "sector-index-api-load.sqlite"
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    _build_load_fixture(connection)
    api = ApiHarness(path)

    started = time.perf_counter()
    listed, status, _ = dispatch_api(api, "GET", "/api/v1/sector-indices", {}, {})
    list_seconds = time.perf_counter() - started
    assert status == 200
    assert listed["total"] == 47 * 4

    started = time.perf_counter()
    ranked, status, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices/rankings",
        {"index_type": ["sector_cap_price"], "date": ["2026-03-21"]}, {},
    )
    rankings_seconds = time.perf_counter() - started
    assert status == 200
    assert len(ranked["rankings"]["5d"]) == 47
    assert len(ranked["rankings"]["20d"]) == 47
    assert len(ranked["rankings"]["60d"]) == 47

    started = time.perf_counter()
    analytics, status, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices/analytics",
        {"index_type": ["sector_cap_price"], "window": ["20"]}, {},
    )
    analytics_seconds = time.perf_counter() - started
    assert status == 200
    assert len(analytics["items"]) == 47

    started = time.perf_counter()
    compared, status, _ = dispatch_api(
        api, "GET", "/api/v1/sector-indices/compare",
        {"sector_codes": ["10,11"], "base_date": ["2026-01-01"],
         "index_type": ["sector_cap_price"]}, {},
    )
    compare_seconds = time.perf_counter() - started
    assert status == 200
    assert len(compared["series"]) == 2

    # Generous CI ceilings: catch accidental table scans / quadratic regressions
    # without making the test sensitive to small hosted-runner timing variance.
    assert list_seconds < 5.0, f"list API too slow: {list_seconds:.3f}s"
    assert rankings_seconds < 5.0, f"rankings API too slow: {rankings_seconds:.3f}s"
    assert compare_seconds < 5.0, f"compare API too slow: {compare_seconds:.3f}s"
    assert analytics_seconds < 5.0, f"analytics API too slow: {analytics_seconds:.3f}s"

    print({
        "groups": 47,
        "series": 188,
        "constituents": 1410,
        "sessions_per_series": 80,
        "daily_points": 188 * 80,
        "list_seconds": round(list_seconds, 4),
        "rankings_seconds": round(rankings_seconds, 4),
        "compare_seconds": round(compare_seconds, 4),
        "analytics_seconds": round(analytics_seconds, 4),
    })
    connection.close()
