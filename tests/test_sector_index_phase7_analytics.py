from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import pytest

from sector_index_service.analytics import SectorIndexAnalyticsService
from sector_index_service.benchmark_repository import MarketBenchmarkRepository
from sector_index_service.models.index import IndexDefinition, IndexPoint, IndexSeries, ReturnMethod, WeightingMethod
from sector_index_service.repositories.index_repository import IndexRepository
from site_api.dispatch import dispatch_api
from site_api.errors import ApiError


def series(group, index_type="sector_cap_price", count=70, returns=None):
    weighting = WeightingMethod.CAPITALIZATION if "cap" in index_type else WeightingMethod.EQUAL
    method = ReturnMethod.TOTAL_RETURN if "total_return" in index_type else ReturnMethod.PRICE
    definition = IndexDefinition(index_type, group, weighting, method)
    points = []
    for i in range(count):
        day = (date(2026,1,1)+timedelta(days=i)).isoformat()
        close = 1000 * (1 + i * .002 + (i % 7) * .0001)
        metadata = {
            "readiness_status": "verified",
            "active_constituents":["A","B","C"],
            "constituent_returns": returns if returns is not None and i == count-1 else {"A":.04,"B":.02,"C":-.01},
            "applied_weights":{"A":.7,"B":.2,"C":.1},
            "weights":{"A":.7,"B":.2,"C":.1},
        }
        points.append(IndexPoint(day,close,None if i==0 else close/points[-1].value-1,None,3,metadata))
    return IndexSeries(definition,tuple(points))


@pytest.fixture
def analytics_db():
    con=sqlite3.connect(":memory:")
    con.row_factory=sqlite3.Row
    repo=IndexRepository(con); repo.initialize()
    for group in ("10","20"):
        repo.save_series(series(group))
        repo.save_series(series(group,"sector_cap_total_return"))
    MarketBenchmarkRepository(con).initialize()
    return con


def test_breadth_and_advance_decline_counts_are_based_on_constituent_returns(analytics_db):
    result=SectorIndexAnalyticsService(analytics_db).dashboard({"index_type":"sector_cap_price"})
    item=next(x for x in result["items"] if x["sector_code"]=="10")
    assert item["breadth"]["advancing_count"]==2
    assert item["breadth"]["declining_count"]==1
    assert item["breadth"]["advancing_pct"]==pytest.approx(200/3)
    assert item["advance_decline"]["advance_decline_ratio"]==2


def test_concentration_uses_applied_weights_and_positive_contributions(analytics_db):
    result=SectorIndexAnalyticsService(analytics_db).dashboard({"index_type":"sector_cap_price"})
    concentration=next(x for x in result["items"] if x["sector_code"]=="10")["concentration"]
    # Positive contributions: A=.028, B=.004; top-one share is 87.5%.
    assert concentration["top_1_share_pct"]==pytest.approx(87.5)
    assert concentration["top_5_share_pct"]==pytest.approx(100)


def test_volatility_drawdown_and_momentum_are_calculated(analytics_db):
    result=SectorIndexAnalyticsService(analytics_db).dashboard({"index_type":"sector_cap_price","window":"20"})
    item=result["items"][0]
    assert item["volatility"]["status"]=="available"
    assert item["volatility"]["annualized_volatility"]>0
    assert item["drawdown"]["status"]=="available"
    assert item["momentum"]["20d"] is not None
    assert len(result["momentum_rankings"]["20d"])==2


def test_relative_strength_fails_closed_without_official_benchmark(analytics_db):
    result=SectorIndexAnalyticsService(analytics_db).dashboard({"index_type":"sector_cap_total_return"})
    item=result["items"][0]
    assert item["relative_strength"]["status"]=="unavailable"
    assert result["rotation"][0]["quadrant"] is None


def test_price_return_is_not_compared_to_total_return_benchmark(analytics_db):
    importer=MarketBenchmarkRepository(analytics_db)
    rows=[{"date":"2026-01-01","close_value":1000},{"date":"2026-03-11","close_value":1100}]
    importer.replace_official_total_return_history(rows,source="tsetmc_official",
        source_reference="https://www.tsetmc.com/market-index-history",
        methodology_id="tsetmc_total_return_v1")
    importer.certify_methodology_alignment("https://www.tsetmc.com/official-index-methodology")
    result=SectorIndexAnalyticsService(analytics_db).dashboard({"index_type":"sector_cap_price"})
    assert result["items"][0]["relative_strength"]["status"]=="unavailable"


def test_relative_strength_and_rotation_use_official_common_date_benchmark(analytics_db):
    importer=MarketBenchmarkRepository(analytics_db)
    rows=[]
    for i in range(70):
        day=(date(2026,1,1)+timedelta(days=i)).isoformat()
        rows.append({"date":day,"close_value":1000*(1+i*.001)})
    importer.replace_official_total_return_history(rows,source="tsetmc_official",
        source_reference="https://www.tsetmc.com/market-index-history",
        methodology_id="tsetmc_total_return_v1")
    importer.certify_methodology_alignment("https://www.tsetmc.com/official-index-methodology")
    result=SectorIndexAnalyticsService(analytics_db).dashboard({"index_type":"sector_cap_total_return","window":20})
    item=result["items"][0]
    assert item["relative_strength"]["status"]=="available"
    assert item["relative_strength"]["relative_strength_pct"]>0
    assert all(x["quadrant"] in {"Leading","Weakening","Lagging","Improving"} for x in result["rotation"])


def test_benchmark_import_rejects_unverified_source_duplicate_dates_and_invalid_values(analytics_db):
    importer=MarketBenchmarkRepository(analytics_db)
    with pytest.raises(ValueError,match="tsetmc_official"):
        importer.replace_official_total_return_history(
            [{"date":"2026-01-01","close_value":100},{"date":"2026-01-02","close_value":101}],
            source="third_party",source_reference="https://www.tsetmc.com/market-index-history",methodology_id="m")
    with pytest.raises(ValueError,match="duplicate"):
        importer.replace_official_total_return_history(
            [{"date":"2026-01-01","close_value":100},{"date":"2026-01-01","close_value":101}],
            source="tsetmc_official",source_reference="https://www.tsetmc.com/market-index-history",methodology_id="m")
    with pytest.raises(ValueError,match="positive"):
        importer.replace_official_total_return_history(
            [{"date":"2026-01-01","close_value":100},{"date":"2026-01-02","close_value":0}],
            source="tsetmc_official",source_reference="https://www.tsetmc.com/market-index-history",methodology_id="m")


def test_analytics_rejects_invalid_window(analytics_db):
    with pytest.raises(ValueError,match="window"):
        SectorIndexAnalyticsService(analytics_db).dashboard({"window":"17"})


def test_benchmark_import_rejects_non_tsetmc_reference_url(analytics_db):
    importer=MarketBenchmarkRepository(analytics_db)
    with pytest.raises(ValueError,match="HTTPS TSETMC"):
        importer.replace_official_total_return_history(
            [{"date":"2026-01-01","close_value":1000},{"date":"2026-01-02","close_value":1010}],
            source="tsetmc_official",source_reference="https://example.com/fake",
            methodology_id="claimed_official")


def test_analytics_endpoint_is_get_only_and_read_only_contract_is_preserved(analytics_db, monkeypatch, tmp_path):
    sidecar_path = tmp_path / "analytics-sidecar.sqlite"
    disk = sqlite3.connect(sidecar_path)
    analytics_db.backup(disk)
    disk.close()

    class Harness:
        def __init__(self):
            self.sidecar_path = str(sidecar_path)
        def sidecar(self):
            raise AssertionError("Sector Index analytics GET must not call write-capable sidecar()")

    api=Harness()
    result,status,kind=dispatch_api(api,"GET","/api/v1/sector-indices/analytics",
        {"index_type":["sector_cap_price"],"window":["20"]},{})
    assert status==200 and kind=="json"
    assert len(result["items"])==2
    readonly = sqlite3.connect(f"file:{sidecar_path}?mode=ro", uri=True)
    try:
        readonly.execute("PRAGMA query_only=ON")
        assert readonly.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            readonly.execute("UPDATE sector_indices SET status='blocked'")
    finally:
        readonly.close()
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY","true")
    with pytest.raises(ApiError) as error:
        dispatch_api(api,"POST","/api/v1/sector-indices/analytics",{}, {})
    assert error.value.status==403


def test_drawdown_tracks_peak_that_caused_maximum_loss():
    rows=[
        {"date":"2026-01-01","close_value":100},
        {"date":"2026-01-02","close_value":120},
        {"date":"2026-01-03","close_value":90},
        {"date":"2026-01-04","close_value":110},
        {"date":"2026-01-05","close_value":80},
        {"date":"2026-01-06","close_value":130},
    ]
    result=SectorIndexAnalyticsService._drawdown(rows)
    assert result["maximum_drawdown_pct"]==pytest.approx(-100/3)
    assert result["maximum_drawdown_peak_date"]=="2026-01-02"
    assert result["maximum_drawdown_trough_date"]=="2026-01-05"
    assert result["current_drawdown_pct"]==pytest.approx(0)


def test_volatility_requires_at_least_twenty_valid_returns():
    rows=[{"daily_return":.01} for _ in range(19)]
    result=SectorIndexAnalyticsService._volatility(rows,20)
    assert result["status"]=="unavailable"
    assert result["observations"]==19
    assert result["required"]==20


def test_breadth_reports_coverage_and_never_counts_missing_returns_as_unchanged():
    result=SectorIndexAnalyticsService._breadth({
        "active_constituents":["A","B","C","D"],
        "constituent_returns":{"A":.01,"B":-.01,"C":None}
    })
    assert result["observed_count"]==2
    assert result["unchanged_count"]==0
    assert result["coverage_pct"]==pytest.approx(50)


def test_relative_strength_remains_unavailable_until_explicit_methodology_certification(analytics_db):
    importer=MarketBenchmarkRepository(analytics_db)
    rows=[{"date":(date(2026,1,1)+timedelta(days=i)).isoformat(),"close_value":1000+i}
          for i in range(70)]
    importer.replace_official_total_return_history(rows,source="tsetmc_official",
        source_reference="https://www.tsetmc.com/market-index-history",
        methodology_id="tsetmc_total_return_v1")
    result=SectorIndexAnalyticsService(analytics_db).dashboard({"index_type":"sector_cap_total_return"})
    assert result["items"][0]["relative_strength"]["status"]=="unavailable"
    with pytest.raises(ValueError,match="TSETMC"):
        importer.certify_methodology_alignment("https://example.com/not-official")


def test_benchmark_import_rejects_nonofficial_per_row_source(analytics_db):
    importer=MarketBenchmarkRepository(analytics_db)
    with pytest.raises(ValueError,match="row source"):
        importer.replace_official_total_return_history(
            [
                {"date":"2026-01-01","close_value":1000,"source_reference":"https://www.tsetmc.com/official"},
                {"date":"2026-01-02","close_value":1010,"source_reference":"https://example.com/fake"},
            ],
            source="tsetmc_official",source_reference="https://www.tsetmc.com/market-index-history",
            methodology_id="tsetmc_total_return_v1")


def test_five_session_analytics_request_uses_documented_twenty_return_minimum():
    rows=[{"daily_return":0.001*(i+1)} for i in range(25)]
    result=SectorIndexAnalyticsService._volatility(rows,5)
    assert result["status"]=="available"
    assert result["requested_window"]==5
    assert result["calculation_window"]==20
    assert result["observations"]==20


def test_provisional_sector_total_return_is_not_used_for_official_relative_strength(analytics_db):
    importer=MarketBenchmarkRepository(analytics_db)
    rows=[{"date":(date(2026,1,1)+timedelta(days=i)).isoformat(),"close_value":1000+i}
          for i in range(70)]
    importer.replace_official_total_return_history(rows,source="tsetmc_official",
        source_reference="https://www.tsetmc.com/market-index-history",
        methodology_id="tsetmc_total_return_v1")
    importer.certify_methodology_alignment("https://www.tsetmc.com/official-index-methodology")
    analytics_db.execute(
        "UPDATE sector_indices SET status='provisional' WHERE index_type='sector_cap_total_return'"
    )
    analytics_db.commit()
    result=SectorIndexAnalyticsService(analytics_db).dashboard({"index_type":"sector_cap_total_return"})
    item=result["items"][0]
    assert item["readiness_status"]=="provisional"
    assert item["relative_strength"]["status"]=="unavailable"
    assert "only verified sector histories" in item["relative_strength"]["reason"]
