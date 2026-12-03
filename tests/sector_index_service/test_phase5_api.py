from fastapi.testclient import TestClient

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
