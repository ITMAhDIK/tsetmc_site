from __future__ import annotations

import pytest

from sector_index_service.analytics import build_member_daily_analytics
from sector_index_service.engine.index_calculator import (\n    CorporateActionCoverage, PriceObservation, calculate_price_indices, calculate_sector_indices,\n)\nfrom sector_index_service.models.corporate_action import CorporateAction, CorporateActionType
from sector_index_service.models.constituent import Constituent
from sector_index_service.models.index import IndexDefinition, IndexVariant
from sector_index_service.repositories.index_repository import IndexRepository
from sector_index_service.jobs.worker import run_backfill_groups


def _fixture(source=True):
    ref = "fixture://prices-and-shares" if source else ""
    observations = [
        PriceObservation("2026-01-01", "A", 100, 900, "G1", source_reference=ref),
        PriceObservation("2026-01-01", "B", 100, 100, "G1", source_reference=ref),
        PriceObservation("2026-01-02", "A", 110, 900, "G1", source_reference=ref),
        PriceObservation("2026-01-02", "B", 90, 100, "G1", source_reference=ref),
    ]
    members = [Constituent("A", "G1", "2026-01-01"), Constituent("B", "G1", "2026-01-01")]
    series = calculate_price_indices("G1", observations, members, base_date="2026-01-01")
    return observations, members, series


def test_phase7_1_builds_prior_close_returns_weights_membership_and_provenance():
    observations, members, series = _fixture()
    rows = build_member_daily_analytics(
        "G1", observations, members, series,
        membership_provenance={
            "A": {"source": "fixture://membership", "confidence": "verified"},
            "B": {"source": "fixture://membership", "confidence": "verified"},
        },
    )
    cap = [row for row in rows if row["index_id"] == "G1:sector_cap_price"]
    day2 = {row["ins_code"]: row for row in cap if row["date"] == "2026-01-02"}
    assert day2["A"]["member_return"] == pytest.approx(0.10)
    assert day2["B"]["member_return"] == pytest.approx(-0.10)
    assert day2["A"]["prior_weight"] == pytest.approx(0.90)
    assert day2["B"]["prior_weight"] == pytest.approx(0.10)
    assert all(row["quality_status"] == "valid" for row in day2.values())
    assert all(row["membership_valid_from"] == "2026-01-01" for row in day2.values())
    assert all(row["price_source_reference"] == "fixture://prices-and-shares" for row in day2.values())


def test_phase7_1_source_reference_is_bound_into_calculation_fingerprint():
    _, _, with_source = _fixture(source=True)
    _, _, without_source = _fixture(source=False)
    assert (
        with_source["G1:sector_cap_price"][0].input_fingerprint
        != without_source["G1:sector_cap_price"][0].input_fingerprint
    )


def test_phase7_1_marks_inferred_membership_and_missing_provenance_unusable():
    observations, members, series = _fixture(source=False)
    rows = build_member_daily_analytics(
        "G1", observations, members, series,
        membership_provenance={
            "A": {"source": "fixture://current-snapshot", "confidence": "inferred"},
            "B": {"source": "fixture://current-snapshot", "confidence": "inferred"},
        },
    )
    day2 = [row for row in rows if row["date"] == "2026-01-02"]
    assert {row["quality_status"] for row in day2} == {"missing_price_source_provenance"}


def test_phase7_1_persists_atomically_with_index_publication_and_reads_back(tmp_path):
    observations, members, _ = _fixture()
    path = tmp_path / "phase7.sqlite"
    repo = IndexRepository(path)
    job = {
        "observations": observations,
        "constituents": members,
        "base_date": "2026-01-01",
        "membership_provenance": {
            code: {"source": "fixture://membership", "confidence": "verified"}
            for code in ("A", "B")
        },
    }
    result = run_backfill_groups(repo, {"G1": job}, max_workers=1)
    assert result["G1"]["status"] == "success"
    rows = repo.member_analytics("G1:sector_cap_price")
    assert len(rows) == 4
    day2 = {row["ins_code"]: row for row in rows if row["date"] == "2026-01-02"}
    assert day2["A"]["member_return"] == pytest.approx(0.10)
    assert day2["A"]["prior_weight"] == pytest.approx(0.90)
    assert day2["A"]["quality_status"] == "valid"
    assert day2["A"]["membership_source"] == "fixture://membership"
    assert repo.member_analytics("G1:sector_cap_price", quality_status="valid")
    with repo.connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM member_daily_analytics"
        ).fetchone()[0] == 8


def test_phase7_1_read_only_repository_cannot_mutate_analytics(tmp_path):
    path = tmp_path / "phase7.sqlite"
    IndexRepository(path)
    readonly = IndexRepository(path, initialize=False, readonly=True)
    assert readonly.member_analytics("G1:sector_cap_price") == []
    with pytest.raises(PermissionError):
        readonly.save_definition(IndexDefinition(
            "G1:sector_cap_price", "G1", IndexVariant.SECTOR_CAP_PRICE,
            base_date="2026-01-01",
        ))



def test_phase7_1_member_returns_match_price_and_total_return_variants():
    observations = [
        PriceObservation("2026-01-01", "A", 100, 900, "G1", source_reference="fixture://A/1"),
        PriceObservation("2026-01-01", "B", 100, 100, "G1", source_reference="fixture://B/1"),
        PriceObservation("2026-01-02", "A", 110, 900, "G1", source_reference="fixture://A/2"),
        PriceObservation("2026-01-02", "B", 90, 100, "G1", source_reference="fixture://B/2"),
    ]
    members = [
        Constituent("A", "G1", "2026-01-01"),
        Constituent("B", "G1", "2026-01-01"),
    ]
    actions = [
        CorporateAction(
            action_id="DIV-A-20260102",
            ins_code="A",
            effective_date="2026-01-02",
            action_type=CorporateActionType.CASH_DIVIDEND,
            cash_dividend_per_share=10,
            source_ref="fixture://dividend/A",
        )
    ]
    coverage = CorporateActionCoverage(
        "2026-01-01", "2026-01-02", True, True,
        "fixture://corporate-action-coverage", tax_rate="0.1",
    )
    series = calculate_sector_indices(
        "G1", observations, members, actions,
        coverage=coverage, base_date="2026-01-01",
    )
    rows = build_member_daily_analytics(
        "G1", observations, members, series, actions=actions,
        tax_rate=coverage.tax_rate,
        membership_provenance={
            code: {"source": "fixture://membership", "confidence": "verified"}
            for code in ("A", "B")
        },
    )
    day2 = {
        (row["index_id"], row["ins_code"]): row
        for row in rows if row["date"] == "2026-01-02"
    }
    assert day2[("G1:sector_cap_price", "A")]["member_return"] == pytest.approx(0.10)
    assert day2[("G1:sector_equal_price", "A")]["member_return"] == pytest.approx(0.10)
    assert day2[("G1:sector_cap_total_return", "A")]["member_return"] == pytest.approx(0.19)
    assert day2[("G1:sector_equal_total_return", "A")]["member_return"] == pytest.approx(0.19)
    assert day2[("G1:sector_cap_total_return", "A")]["prior_weight"] == pytest.approx(0.90)
    assert day2[("G1:sector_equal_total_return", "A")]["quality_status"] == "valid"
