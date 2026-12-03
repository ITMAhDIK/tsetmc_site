from fastapi.testclient import TestClient
import pytest

from sector_index_service.engine.index_calculator import (
    CorporateActionCoverage, PriceObservation,
)
from sector_index_service.jobs.historical_backfill import run_historical_backfill
from sector_index_service.models.constituent import Constituent
from sector_index_service.models.index import IndexDefinition, IndexValue, IndexVariant
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.repositories.index_repository import IndexRepository
import sector_index_service.api as api


def test_repositories_are_idempotent(tmp_path):
    path = str(tmp_path / "indices.sqlite")
    index_repo = IndexRepository(path)
    constituent_repo = ConstituentRepository(path)
    definition = IndexDefinition("G1:sector_cap_price", "G1", IndexVariant.SECTOR_CAP_PRICE)
    index_repo.save_definition(definition)
    index_repo.save_definition(definition)
    constituent_repo.save(Constituent("A", "G1", "2026-01-01"))
    constituent_repo.save(Constituent("A", "G1", "2026-01-01"))
    row = IndexValue(definition.index_id, "2026-01-01", 1000, None, 1, 1000, 1)
    index_repo.save_values([row, row])
    assert len(index_repo.history(definition.index_id)) == 1
    assert len(constituent_repo.list("G1", "2026-01-02")) == 1


def test_backfill_persists_all_four_series_with_validated_coverage(tmp_path):
    path = str(tmp_path / "backfill.sqlite")
    repo = IndexRepository(path)
    observations = [
        PriceObservation("2026-01-01", "A", 100, 1000, "G1"),
        PriceObservation("2026-01-02", "A", 105, 1000, "G1"),
    ]
    coverage = CorporateActionCoverage(
        "2026-01-01", "2026-01-02", True, True, "synthetic://complete-actions"
    )
    result = run_historical_backfill(
        repo, "G1", observations, [Constituent("A", "G1", "2026-01-01")],
        base_date="2026-01-01", coverage=coverage,
    )
    assert result["status"] == "success"
    assert len(repo.definitions("G1")) == 4
    assert all(len(repo.history(f"G1:{variant.value}")) == 2 for variant in IndexVariant)
    saved = repo.history("G1:sector_cap_price")[-1]
    assert saved["input_fingerprint"]
    assert saved["algorithm_version"] == "1.2"


def test_api_read_endpoints(tmp_path, monkeypatch):
    path = str(tmp_path / "api.sqlite")
    repo = IndexRepository(path)
    monkeypatch.setattr(api, "DB_PATH", path)
    definition = IndexDefinition("G1:sector_cap_price", "G1", IndexVariant.SECTOR_CAP_PRICE)
    repo.save_definition(definition)
    repo.save_values([IndexValue(definition.index_id, "2026-01-01", 1000, None, 1, 1000, 1)])
    api.app.dependency_overrides[api.current_user] = lambda: {"permissions": ["analytics.read"]}
    client = TestClient(api.app)
    assert client.get("/healthz").status_code == 200
    assert client.get("/api/v1/sector-indices").json()["indices"][0]["index_id"] == definition.index_id
    assert client.get(f"/api/v1/sector-indices/{definition.index_id}/history").json()["history"][0]["value"] == 1000
    api.app.dependency_overrides.clear()


def test_readonly_repositories_do_not_initialize_or_write(tmp_path):
    path = str(tmp_path / "readonly.sqlite")
    writer = IndexRepository(path)
    definition = IndexDefinition("G1:sector_cap_price", "G1", IndexVariant.SECTOR_CAP_PRICE)
    writer.save_definition(definition)
    reader = IndexRepository(path, initialize=False, readonly=True)
    assert reader.definitions("G1")[0]["index_id"] == definition.index_id
    with pytest.raises(PermissionError):
        reader.save_definition(definition)
    const_writer = ConstituentRepository(path)
    const_writer.save(Constituent("A", "G1", "2026-01-01", "2026-01-03"))
    const_reader = ConstituentRepository(path, initialize=False, readonly=True)
    assert len(const_reader.list("G1", "2026-01-02")) == 1
    assert len(const_reader.list("G1", "2026-01-03")) == 0
    with pytest.raises(PermissionError):
        const_reader.save(Constituent("B", "G1", "2026-01-01"))
