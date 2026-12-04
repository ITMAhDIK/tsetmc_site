from fastapi.testclient import TestClient
import pytest

import sector_index_service.api as api
from sector_index_service.models.constituent import MembershipConfidence, SectorIndexConstituent
from sector_index_service.models.index import IndexDefinition, IndexValue, IndexVariant
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.repositories.index_repository import IndexRepository


def _seed(path):
    index_repo = IndexRepository(path)
    membership_repo = ConstituentRepository(path)
    for group, values in {
        "G1": [1000.0, 1010.0, 1030.0],
        "G2": [1000.0, 1005.0, 1020.0],
    }.items():
        definition = IndexDefinition(
            f"{group}:sector_cap_price", group, IndexVariant.SECTOR_CAP_PRICE,
            base_date="2026-01-01",
        )
        index_repo.save_definition(definition)
        index_repo.save_values([
            IndexValue(definition.index_id, day, value, ret, 1.0, value * 10, 2)
            for day, value, ret in (
                ("2026-01-01", values[0], None),
                ("2026-01-02", values[1], values[1] / values[0] - 1),
                ("2026-01-03", values[2], values[2] / values[1] - 1),
            )
        ])
        membership_repo.save_membership(SectorIndexConstituent(
            index_id=definition.index_id, sector_code=group, ins_code=f"{group}-A",
            valid_from="2026-01-01", membership_source="test-fixture",
            membership_confidence=MembershipConfidence.SOURCE_CONFIRMED,
        ))
    return index_repo


def _client(path, monkeypatch):
    monkeypatch.setattr(api, "DB_PATH", str(path))
    api.app.dependency_overrides[api.current_user] = lambda: {
        "permissions": ["analytics.read"], "roles": ["user"]
    }
    return TestClient(api.app)


def test_phase5_all_read_endpoints_and_persisted_data_only(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    try:
        listed = client.get("/api/v1/sector-indices")
        assert listed.status_code == 200
        assert len(listed.json()["data"]) == 2
        assert listed.json()["data"][0]["latest_value"] in {1020.0, 1030.0}
        assert listed.json()["data"][0]["performance"]["daily"] is not None

        detail = client.get("/api/v1/sector-indices/G1")
        assert detail.status_code == 200
        assert detail.json()["data"]["sector_code"] == "G1"

        history = client.get(
            "/api/v1/sector-indices/G1/history",
            params={"index_type": "sector_cap_price", "interval": "weekly"},
        )
        assert history.status_code == 200
        assert history.json()["data"][-1]["value"] == 1030.0
        assert history.json()["data"][-1]["period_return"] is not None

        compare = client.get(
            "/api/v1/sector-indices/compare",
            params=[
                ("sector_codes", "G1"), ("sector_codes", "G2"),
                ("index_type", "sector_cap_price"),
                ("start_date", "2026-01-01"), ("end_date", "2026-01-03"),
                ("normalization", "base_100"),
            ],
        )
        assert compare.status_code == 200
        series = compare.json()["data"]["series"]
        assert series["G1:sector_cap_price"]["observations"][0]["value"] == 100.0
        assert series["G2:sector_cap_price"]["observations"][0]["value"] == 100.0

        ranking = client.get(
            "/api/v1/sector-indices/rankings",
            params={"index_type": "sector_cap_price", "period": "daily"},
        )
        assert ranking.status_code == 200
        assert ranking.json()["data"][0]["rank"] == 1

        types = client.get("/api/v1/sector-indices/types")
        assert types.status_code == 200
        assert len(types.json()["data"]) == 4

        constituents = client.get(
            "/api/v1/sector-indices/G1/constituents",
            params={"date": "2026-01-03", "include_weights": "true"},
        )
        assert constituents.status_code == 200
        assert constituents.json()["data"][0]["ins_code"] == "G1-A"
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_authentication_permission_and_validation(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    try:
        api.app.dependency_overrides[api.current_user] = lambda: {"permissions": []}
        denied = client.get("/api/v1/sector-indices")
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "forbidden"

        api.app.dependency_overrides[api.current_user] = lambda: {"permissions": ["analytics.read"]}
        invalid = client.get(
            "/api/v1/sector-indices/G1/history",
            params={"start_date": "2026-02-31"},
        )
        assert invalid.status_code == 400
        assert invalid.json()["error"]["request_id"]
        assert invalid.headers.get("X-Request-ID")
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_legacy_index_id_history_contract_remains_available(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    try:
        response = client.get("/api/v1/sector-indices/G1:sector_cap_price/history")
        assert response.status_code == 200
        assert response.json()["index_id"] == "G1:sector_cap_price"
        assert len(response.json()["history"]) == 3
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_parameterized_queries_reject_injection_and_unavailable_filters(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    try:
        injected = client.get("/api/v1/sector-indices/G1%27%20OR%201%3D1%20--")
        assert injected.status_code == 404

        unsupported_market = client.get("/api/v1/sector-indices", params={"market": "TSE"})
        assert unsupported_market.status_code == 422

        invalid_type = client.get(
            "/api/v1/sector-indices/G1/history",
            params={"index_type": "drop_table"},
        )
        assert invalid_type.status_code == 422
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_prometheus_metrics_and_extended_schema(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    try:
        response = client.get("/metrics")
        assert response.status_code == 200
        assert "sector_index_http_requests_total" in response.text
        assert "sector_index_http_request_duration_seconds" in response.text
        assert "sector_index_sql_queries_total" in response.text
    finally:
        api.app.dependency_overrides.clear()

    import sqlite3
    with sqlite3.connect(path) as connection:
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert {
        "index_publication_state", "instrument_metadata",
        "constituent_weight_history", "index_data_quality",
    }.issubset(tables)


def test_phase5_read_repository_is_query_only(tmp_path):
    from sector_index_service.repositories.read_repository import SectorIndexReadRepository
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    repository = SectorIndexReadRepository(path)
    with repository.connect() as connection:
        assert connection.execute("PRAGMA query_only").fetchone()[0] == 1
        import sqlite3
        with pytest.raises(sqlite3.OperationalError):
            connection.execute("CREATE TABLE forbidden_write(id INTEGER)")


def test_phase5_shared_rate_limiter_uses_atomic_redis_counter(monkeypatch):
    from sector_index_service import observability

    class FakeRedis:
        def __init__(self):
            self.count = 0
            self.key = None
        def eval(self, script, key_count, key, ttl):
            assert key_count == 1
            assert "INCR" in script and "EXPIRE" in script
            self.key = key
            self.count += 1
            return self.count

    fake = FakeRedis()
    monkeypatch.setattr(observability, "redis_client", lambda: fake)
    assert observability.consume_rate_limit("shared-key", 2, 60) is True
    assert observability.consume_rate_limit("shared-key", 2, 60) is True
    assert observability.consume_rate_limit("shared-key", 2, 60) is False
    assert fake.key.startswith("shared-key:")


def test_phase5_api_exposes_only_persisted_metadata_weights_and_quality(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    import sqlite3
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            """INSERT INTO instrument_metadata
            (ins_code,symbol,instrument_name,market,source,source_as_of,updated_at)
            VALUES(?,?,?,?,?,?,?)""",
            ("G1-A", "AAA", "Alpha Co", "TSE", "fixture", "2026-01-03", "2026-01-03T16:00:00Z"),
        )
        connection.execute(
            """INSERT INTO constituent_weight_history
            (index_id,ins_code,valid_from,valid_to,weight,weight_kind,source)
            VALUES(?,?,?,?,?,?,?)""",
            ("G1:sector_cap_price", "G1-A", "2026-01-01", None, 0.375, "market_cap", "fixture"),
        )
        connection.execute(
            """INSERT INTO index_data_quality
            (index_id,date,expected_constituents,observed_constituents,coverage_ratio,
             missing_observations,quality_status,calculated_at)
            VALUES(?,?,?,?,?,?,?,?)""",
            ("G1:sector_cap_price", "2026-01-03", 4, 3, 0.75, 1, "valid", "2026-01-03T16:00:00Z"),
        )
        connection.commit()
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        connection.close()
    client = _client(path, monkeypatch)
    try:
        detail = client.get("/api/v1/sector-indices/G1")
        assert detail.status_code == 200
        cap = next(x for x in detail.json()["data"]["indices"] if x["index_type"] == "sector_cap_price")
        assert cap["data_completeness"] == 0.75
        assert cap["last_calculated_at"] == "2026-01-03T16:00:00Z"

        constituents = client.get(
            "/api/v1/sector-indices/G1/constituents",
            params={"date": "2026-01-03", "include_weights": "true"},
        )
        assert constituents.status_code == 200
        row = constituents.json()["data"][0]
        assert row["symbol"] == "AAA"
        assert row["instrument_name"] == "Alpha Co"
        assert row["weight"] == 0.375
        assert row["weight_status"] == "persisted_historical_weight"
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_metric_labels_use_route_templates_not_sector_codes():
    from sector_index_service.api import _metric_route_label
    assert _metric_route_label("/api/v1/sector-indices/G1") == "/api/v1/sector-indices/{sector_code}"
    assert _metric_route_label("/api/v1/sector-indices/G1/history") == "/api/v1/sector-indices/{sector_code}/history"
    assert _metric_route_label("/api/v1/sector-indices/G1/constituents") == "/api/v1/sector-indices/{sector_code}/constituents"


def test_phase5_versioned_redis_cache_and_publication_invalidation(tmp_path, monkeypatch):
    import sqlite3
    from sector_index_service import read_cache
    from sector_index_service.repositories.read_repository import SectorIndexReadRepository

    class FakeRedis:
        def __init__(self):
            self.values = {}
        def get(self, key):
            return self.values.get(key)
        def setex(self, key, ttl, value):
            self.values[key] = value
        def scan_iter(self, match, count):
            return iter([key for key in self.values if key.startswith("sector-index:read:")])
        def delete(self, key):
            self.values.pop(key, None)

    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    fake = FakeRedis()
    monkeypatch.setattr(read_cache, "redis_client", lambda: fake)
    repository = SectorIndexReadRepository(path)
    first = repository.definitions()
    second = repository.definitions()
    assert first == second
    assert len(fake.values) == 1
    old_key = next(iter(fake.values))

    connection = sqlite3.connect(path)
    try:
        connection.execute("UPDATE index_publication_state SET generation=1 WHERE singleton_id=1")
        connection.commit()
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        connection.close()
    repository.definitions()
    assert len(fake.values) == 2
    new_key = next(key for key in fake.values if key != old_key)
    assert ":v0:" in old_key and ":v1:" in new_key
    read_cache.invalidate_after_publication(fake, 1)
    assert fake.values == {}


def test_phase5_rate_limit_rejects_before_protected_endpoint(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setattr(api, "consume_rate_limit", lambda *args: False)
    client = _client(path, monkeypatch)
    try:
        response = client.get("/internal/rate-limit/check")
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "60"
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_rankings_filter_uses_persisted_completeness(tmp_path, monkeypatch):
    import sqlite3
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    connection = sqlite3.connect(path)
    try:
        connection.executemany(
            """INSERT INTO index_data_quality
            (index_id,date,expected_constituents,observed_constituents,coverage_ratio,
             missing_observations,quality_status,calculated_at)
            VALUES(?,?,?,?,?,?,?,?)""",
            [
                ("G1:sector_cap_price", "2026-01-03", 10, 9, 0.9, 1, "incomplete", "2026-01-03T16:00:00Z"),
                ("G2:sector_cap_price", "2026-01-03", 10, 7, 0.7, 3, "incomplete", "2026-01-03T16:00:00Z"),
            ],
        )
        connection.commit()
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        connection.close()
    client = _client(path, monkeypatch)
    try:
        response = client.get(
            "/api/v1/sector-indices/rankings",
            params={
                "index_type": "sector_cap_price",
                "period": "daily",
                "minimum_completeness": 80,
            },
        )
        assert response.status_code == 200
        assert [row["sector_code"] for row in response.json()["data"]] == ["G1"]
        assert response.json()["meta"]["completeness_filter_applied"] is True
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_performance_query_returns_bounded_period_observations(tmp_path):
    from datetime import date, timedelta
    from sector_index_service.repositories.read_repository import SectorIndexReadRepository

    path = tmp_path / "sector-index.sqlite"
    index_repo = _seed(path)
    start = date(2024, 12, 1)
    index_repo.save_values([
        IndexValue(
            "G1:sector_cap_price", (start + timedelta(days=offset)).isoformat(),
            1000.0 + offset, 0.001, 1.0, 10000.0, 2,
        )
        for offset in range(398)
    ])
    reader = SectorIndexReadRepository(str(path))
    rows = reader.performance_rows(["G1:sector_cap_price"])
    assert len(rows["G1:sector_cap_price"]) <= 7
    assert {row["quality_status"] for row in rows["G1:sector_cap_price"]} == {"valid"}


def test_phase5_sector_code_listing_paginates_in_sql_and_preserves_total(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    try:
        first = client.get("/api/v1/sector-indices", params={"limit": 1, "offset": 0})
        second = client.get("/api/v1/sector-indices", params={"limit": 1, "offset": 1})
        assert first.status_code == second.status_code == 200
        assert first.json()["meta"]["total"] == second.json()["meta"]["total"] == 2
        assert len(first.json()["data"]) == len(second.json()["data"]) == 1
        assert first.json()["data"][0]["sector_code"] != second.json()["data"][0]["sector_code"]
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_list_filters_and_pagination_are_applied_before_sql_limit(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    try:
        first = client.get("/api/v1/sector-indices", params={"return_type": "price", "limit": 1})
        second = client.get("/api/v1/sector-indices", params={"return_type": "price", "limit": 1, "offset": 1})
        assert first.status_code == second.status_code == 200
        assert first.json()["meta"]["total"] == second.json()["meta"]["total"] == 2
        assert first.json()["data"][0]["sector_code"] != second.json()["data"][0]["sector_code"]
        missing = client.get("/api/v1/sector-indices", params={"status": "not_calculated"})
        assert missing.status_code == 200
        assert missing.json()["data"] == []
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_history_enforces_ten_year_limit_with_one_sided_dates(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    try:
        response = client.get("/api/v1/sector-indices/G1/history", params={"start_date": "2000-01-01"})
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_semantics"
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_constituents_hide_weights_when_not_requested(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    try:
        response = client.get("/api/v1/sector-indices/G1/constituents", params={"date": "2026-01-03"})
        assert response.status_code == 200
        assert "weight" not in response.json()["data"][0]
        assert response.json()["data"][0]["weight_status"] == "not_requested"
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_production_readiness_requires_redis_rate_limiter(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SECTOR_INDEX_REDIS_URL", raising=False)
    try:
        unavailable = client.get("/readyz")
        assert unavailable.status_code == 503

        class ReadyRedis:
            def ping(self):
                return True

        monkeypatch.setattr(api, "redis_client", lambda: ReadyRedis())
        ready = client.get("/readyz")
        assert ready.status_code == 200
        assert ready.json()["dependencies"]["rate_limiter"] == "ready"
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_not_calculated_filter_returns_definitions_without_observations(tmp_path, monkeypatch):
    path = tmp_path / "sector-index.sqlite"
    index_repo = _seed(path)
    index_repo.save_definition(IndexDefinition(
        "G3:sector_cap_price", "G3", IndexVariant.SECTOR_CAP_PRICE,
        base_date="2026-01-01",
    ))
    client = _client(path, monkeypatch)
    try:
        response = client.get("/api/v1/sector-indices", params={"status": "not_calculated"})
        assert response.status_code == 200
        assert len(response.json()["data"]) == 1
        row = response.json()["data"][0]
        assert row["sector_code"] == "G3"
        assert row["latest_value"] is None
        assert row["validation_status"] == "not_calculated"
        assert row["trading_date"] is None
    finally:
        api.app.dependency_overrides.clear()

def test_phase5_unknown_coverage_is_not_reported_as_valid(tmp_path):
    """A valid calculation with no membership denominator is not validated coverage."""
    from sector_index_service.models.index import IndexDefinition, IndexValue, IndexVariant
    from sector_index_service.repositories.index_repository import IndexRepository
    from sector_index_service.repositories.read_repository import SectorIndexReadRepository

    path = tmp_path / "unknown-coverage.sqlite"
    repository = IndexRepository(path)
    definition = IndexDefinition(
        "G9:sector_cap_price", "G9", IndexVariant.SECTOR_CAP_PRICE,
        base_date="2026-01-01",
    )
    repository.save_definition(definition)
    repository.start_run("unknown-run", "2026-01-03T16:00:00Z",
                         "2026-01-01", "2026-01-01", "fingerprint")
    value = IndexValue(
        definition.index_id, "2026-01-01", 1000.0, None, 1.0, 10000.0, 2
    )
    repository.save_stage_batch_and_checkpoint(
        "unknown-run", [value], "2026-01-01", 1, "checksum",
        "2026-01-03T16:00:00Z",
    )
    repository.promote_run(
        "unknown-run", [definition], "2026-01-03T16:00:00Z"
    )
    quality = SectorIndexReadRepository(str(path)).latest_quality_rows(
        [definition.index_id]
    )[definition.index_id]
    assert quality["coverage_ratio"] is None
    assert quality["expected_constituents"] is None
    assert quality["quality_status"] == "coverage_unknown"


def test_phase5_inconsistent_quality_payload_is_rejected_atomically(tmp_path):
    """Coverage status must agree with the persisted numerator and denominator."""
    from sector_index_service.models.index import IndexDefinition, IndexValue, IndexVariant
    from sector_index_service.repositories.index_repository import IndexRepository
    import sqlite3

    path = tmp_path / "invalid-quality.sqlite"
    repository = IndexRepository(path)
    definition = IndexDefinition(
        "G8:sector_cap_price", "G8", IndexVariant.SECTOR_CAP_PRICE,
        base_date="2026-01-01",
    )
    repository.save_definition(definition)
    repository.start_run("invalid-run", "2026-01-03T16:00:00Z",
                         "2026-01-01", "2026-01-01", "fingerprint")
    value = IndexValue(
        definition.index_id, "2026-01-01", 1000.0, None, 1.0, 10000.0, 3
    )
    repository.save_stage_batch_and_checkpoint(
        "invalid-run", [value], "2026-01-01", 1, "checksum",
        "2026-01-03T16:00:00Z",
    )
    with pytest.raises(ValueError, match="coverage"):
        repository.promote_run(
            "invalid-run", [definition], "2026-01-03T16:00:00Z",
            data_quality=[{
                "index_id": definition.index_id, "date": "2026-01-01",
                "expected_constituents": 4, "observed_constituents": 3,
                "coverage_ratio": 1.0, "missing_observations": 1,
                "quality_status": "valid",
            }],
        )
    with sqlite3.connect(path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM index_daily_values WHERE index_id=?",
            (definition.index_id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM index_data_quality WHERE index_id=?",
            (definition.index_id,),
        ).fetchone()[0] == 0



def _checkpoint_sqlite_database(path):
    import sqlite3
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def test_phase5_filter_uses_latest_data_quality_not_calculation_status(tmp_path):
    from sector_index_service.models.index import IndexDefinition, IndexValue, IndexVariant
    from sector_index_service.repositories.index_repository import IndexRepository
    from sector_index_service.repositories.read_repository import SectorIndexReadRepository
    import sqlite3

    path = tmp_path / "quality-filter.sqlite"
    repository = IndexRepository(path)
    for code in ("G1", "G2"):
        definition = IndexDefinition(
            f"{code}:sector_cap_price", code, IndexVariant.SECTOR_CAP_PRICE,
            base_date="2026-01-01",
        )
        repository.save_definition(definition)
        repository.save_values([
            IndexValue(definition.index_id, "2026-01-01", 1000.0, None, 1.0, 10000.0, 3)
        ])
    with sqlite3.connect(path) as connection:
        connection.executemany(
            """INSERT INTO index_data_quality
            (index_id,date,expected_constituents,observed_constituents,coverage_ratio,
             missing_observations,quality_status,calculated_at)
            VALUES(?,?,?,?,?,?,?,?)""",
            [
                ("G1:sector_cap_price", "2026-01-01", None, 3, None, None,
                 "coverage_unknown", "2026-01-01T16:00:00Z"),
                ("G2:sector_cap_price", "2026-01-01", 4, 3, 0.75, 1,
                 "incomplete", "2026-01-01T16:00:00Z"),
            ],
        )
    _checkpoint_sqlite_database(path)
    reader = SectorIndexReadRepository(str(path))
    rows, total = reader.filtered_definitions(quality_status="incomplete")
    assert total == 1
    assert [row["group_code"] for row in rows] == ["G2"]

def test_phase5_api_reports_coverage_unknown_separately_from_calculation_validity(tmp_path, monkeypatch):
    path = tmp_path / "api-unknown-coverage.sqlite"
    _seed(path)
    client = _client(path, monkeypatch)
    try:
        listed = client.get("/api/v1/sector-indices")
        assert listed.status_code == 200
        row = next(x for x in listed.json()["data"] if x["sector_code"] == "G1")
        assert row["calculation_status"] == "valid"
        assert row["validation_status"] == "coverage_unknown"
        assert row["data_completeness"] is None

        detail = client.get("/api/v1/sector-indices/G1")
        assert detail.status_code == 200
        cap = next(x for x in detail.json()["data"]["indices"]
                   if x["index_type"] == "sector_cap_price")
        assert cap["calculation_status"] == "valid"
        assert cap["validation_status"] == "coverage_unknown"
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_api_quality_filter_uses_validation_status(tmp_path, monkeypatch):
    import sqlite3
    path = tmp_path / "api-quality-filter.sqlite"
    _seed(path)
    with sqlite3.connect(path) as connection:
        connection.executemany(
            """INSERT INTO index_data_quality
            (index_id,date,expected_constituents,observed_constituents,coverage_ratio,
             missing_observations,quality_status,calculated_at)
            VALUES(?,?,?,?,?,?,?,?)""",
            [
                ("G1:sector_cap_price", "2026-01-03", None, 2, None, None,
                 "coverage_unknown", "2026-01-03T16:00:00Z"),
                ("G2:sector_cap_price", "2026-01-03", 4, 2, 0.5, 2,
                 "incomplete", "2026-01-03T16:00:00Z"),
            ],
        )
    _checkpoint_sqlite_database(path)
    client = _client(path, monkeypatch)
    try:
        response = client.get("/api/v1/sector-indices", params={"status": "incomplete"})
        assert response.status_code == 200
        assert [x["sector_code"] for x in response.json()["data"]] == ["G2"]
        unknown = client.get("/api/v1/sector-indices", params={"status": "coverage_unknown"})
        assert unknown.status_code == 200
        assert [x["sector_code"] for x in unknown.json()["data"]] == ["G1"]
    finally:
        api.app.dependency_overrides.clear()

def test_phase5_sector_names_are_persisted_and_returned_by_api(tmp_path, monkeypatch):
    import sqlite3
    path = tmp_path / "sector-metadata.sqlite"
    _seed(path)
    with sqlite3.connect(path) as connection:
        connection.execute(
            """INSERT INTO sector_metadata
            (group_code,sector_name,source,source_as_of,updated_at)
            VALUES(?,?,?,?,?)""",
            ("G1", "فلزات اساسی", "official-industry-classification",
             "2026-01-03", "2026-01-03T16:00:00Z"),
        )
    _checkpoint_sqlite_database(path)
    client = _client(path, monkeypatch)
    try:
        listed = client.get("/api/v1/sector-indices")
        row = next(x for x in listed.json()["data"] if x["sector_code"] == "G1")
        assert row["sector_name"] == "فلزات اساسی"

        detail = client.get("/api/v1/sector-indices/G1")
        assert detail.json()["data"]["sector_name"] == "فلزات اساسی"

        ranking = client.get(
            "/api/v1/sector-indices/rankings",
            params={"index_type": "sector_cap_price", "period": "daily"},
        )
        ranked = next(x for x in ranking.json()["data"] if x["sector_code"] == "G1")
        assert ranked["sector_name"] == "فلزات اساسی"
    finally:
        api.app.dependency_overrides.clear()


def test_phase5_sector_metadata_is_written_by_publication_transaction(tmp_path):
    from sector_index_service.models.index import IndexDefinition, IndexValue, IndexVariant
    from sector_index_service.repositories.index_repository import IndexRepository
    from sector_index_service.repositories.read_repository import SectorIndexReadRepository

    path = tmp_path / "publish-sector-metadata.sqlite"
    repository = IndexRepository(path)
    definition = IndexDefinition(
        "G7:sector_cap_price", "G7", IndexVariant.SECTOR_CAP_PRICE,
        base_date="2026-01-01",
    )
    repository.save_definition(definition)
    repository.start_run("metadata-run", "2026-01-03T16:00:00Z",
                         "2026-01-01", "2026-01-01", "fingerprint")
    value = IndexValue(
        definition.index_id, "2026-01-01", 1000.0, None, 1.0, 10000.0, 1
    )
    repository.save_stage_batch_and_checkpoint(
        "metadata-run", [value], "2026-01-01", 1, "checksum",
        "2026-01-03T16:00:00Z",
    )
    repository.promote_run(
        "metadata-run", [definition], "2026-01-03T16:00:00Z",
        sector_metadata=[{
            "group_code": "G7", "sector_name": "خودرو",
            "source": "official-industry-classification",
            "source_as_of": "2026-01-03",
        }],
    )
    metadata = SectorIndexReadRepository(str(path)).sector_metadata(["G7"])
    assert metadata["G7"]["sector_name"] == "خودرو"

def test_phase5_redis_cache_is_scoped_to_the_database_path(tmp_path, monkeypatch):
    import sqlite3
    from sector_index_service.repositories.index_repository import IndexRepository
    from sector_index_service.repositories.read_repository import SectorIndexReadRepository

    class MemoryRedis:
        def __init__(self):
            self.values = {}

        def get(self, key):
            return self.values.get(key)

        def setex(self, key, _ttl, value):
            self.values[key] = value

    cache = MemoryRedis()
    monkeypatch.setattr("sector_index_service.read_cache.redis_client", lambda: cache)
    outputs = []
    for label in ("database-one", "database-two"):
        path = tmp_path / f"{label}.sqlite"
        IndexRepository(path)
        with sqlite3.connect(path) as connection:
            connection.execute(
                """INSERT INTO sector_metadata
                (group_code,sector_name,source,source_as_of,updated_at)
                VALUES(?,?,?,?,?)""",
                ("G1", label, "test-fixture", None, "2026-01-01T00:00:00Z"),
            )
        _checkpoint_sqlite_database(path)
        outputs.append(SectorIndexReadRepository(str(path)).sector_metadata(["G1"]))
    assert outputs[0]["G1"]["sector_name"] == "database-one"
    assert outputs[1]["G1"]["sector_name"] == "database-two"
    assert len(cache.values) == 2

