import pytest

from sector_index_service.engine.index_calculator import CorporateActionCoverage, PriceObservation
from sector_index_service.jobs.daily_calculation import run_incremental_calculation
from sector_index_service.jobs.worker import BackfillGroupError, run_backfill_groups
from sector_index_service.models.constituent import (
    Constituent, MembershipConfidence, SectorIndexConstituent,
)
from sector_index_service.models.corporate_action import (
    DataConfidence, EventStatus, SectorIndexEvent, SectorIndexEventType,
)
from sector_index_service.repositories.index_repository import IndexRepository
from sector_index_service.services.management import SectorIndexManagementService


def job(group="G1", *, final_close=110, coverage=True):
    result = {
        "observations": [
            PriceObservation("2026-01-02", "A", 100, 1000, group),
            PriceObservation("2026-01-05", "A", 105, 1000, group),
            PriceObservation("2026-01-06", "A", final_close, 1000, group),
        ],
        "constituents": [Constituent("A", group, "2026-01-02")],
        "base_date": "2026-01-02",
    }
    if coverage:
        result["coverage"] = CorporateActionCoverage(
            "2026-01-02", "2026-01-06", True, True, "fixture://complete-actions"
        )
    return result


def test_phase3_backfill_publishes_all_four_variants_atomically(tmp_path):
    repo = IndexRepository(tmp_path / "indices.sqlite")
    result = run_backfill_groups(repo, {"G1": job()}, max_workers=2, batch_size=1)
    assert result["G1"]["status"] == "success"
    definitions = repo.definitions("G1")
    assert {row["variant"] for row in definitions} == {
        "sector_cap_price", "sector_equal_price",
        "sector_cap_total_return", "sector_equal_total_return",
    }
    for definition in definitions:
        history = repo.history(definition["index_id"])
        assert len(history) == 3
        assert history[0]["value"] == pytest.approx(1000)
    with repo.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM index_daily_values_staging").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM calculation_checkpoints").fetchone()[0] == 0
        assert connection.execute(
            "SELECT status FROM calculation_runs WHERE run_id=?", (result["G1"]["run_id"],)
        ).fetchone()[0] == "success"


def test_price_only_job_does_not_fabricate_total_return_series(tmp_path):
    repo = IndexRepository(tmp_path / "indices.sqlite")
    result = run_backfill_groups(repo, {"G1": job(coverage=False)})
    assert result["G1"]["status"] == "success"
    assert {row["variant"] for row in repo.definitions("G1")} == {
        "sector_cap_price", "sector_equal_price"
    }


def test_failed_promotion_keeps_published_generation_and_resume_completes(tmp_path, monkeypatch):
    repo = IndexRepository(tmp_path / "indices.sqlite")
    first = run_backfill_groups(repo, {"G1": job(final_close=110)}, batch_size=1)
    old_run = first["G1"]["run_id"]
    old_value = repo.history("G1:sector_cap_price")[-1]["value"]
    original = repo.promote_run

    def fail_once(*args, **kwargs):
        raise RuntimeError("simulated crash before atomic promotion")

    monkeypatch.setattr(repo, "promote_run", fail_once)
    with pytest.raises(BackfillGroupError):
        run_backfill_groups(repo, {"G1": job(final_close=120)}, batch_size=1)
    with repo.connect() as connection:
        checkpoint = connection.execute(
            """SELECT c.last_completed_date,c.rows_written,r.status
               FROM calculation_checkpoints c JOIN calculation_runs r USING(run_id)
               WHERE r.status='failed'"""
        ).fetchone()
        assert checkpoint["last_completed_date"] == "2026-01-06"
        assert checkpoint["rows_written"] == 12
        assert connection.execute("SELECT COUNT(*) FROM index_daily_values_staging").fetchone()[0] == 12
    assert repo.history("G1:sector_cap_price")[-1]["value"] == old_value

    monkeypatch.setattr(repo, "promote_run", original)
    resumed = run_backfill_groups(repo, {"G1": job(final_close=120)}, batch_size=1)
    assert resumed["G1"]["status"] == "success"
    assert resumed["G1"]["run_id"] != old_run
    assert repo.history("G1:sector_cap_price")[-1]["value"] != old_value
    with repo.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM index_daily_values_staging").fetchone()[0] == 0


def test_incremental_recalculates_full_path_and_replaces_generation(tmp_path):
    repo = IndexRepository(tmp_path / "indices.sqlite")
    run_backfill_groups(repo, {"G1": job(final_close=110)})
    before = repo.history("G1:sector_cap_price")[-1]["value"]
    result = run_incremental_calculation(repo, {"G1": job(final_close=115)})
    after = repo.history("G1:sector_cap_price")[-1]["value"]
    assert result["G1"]["status"] == "success"
    assert after != before
    assert len(repo.history("G1:sector_cap_price")) == 3


def test_multiple_groups_share_one_writer_and_do_not_cross_contaminate(tmp_path):
    repo = IndexRepository(tmp_path / "indices.sqlite")
    result = run_backfill_groups(
        repo, {"G1": job("G1"), "G2": job("G2", final_close=120)},
        max_workers=2, writer_queue_size=1, batch_size=1,
    )
    assert set(result) == {"G1", "G2"}
    assert len(repo.definitions("G1")) == 4
    assert len(repo.definitions("G2")) == 4
    assert repo.history("G1:sector_cap_price")[-1]["value"] != repo.history("G2:sector_cap_price")[-1]["value"]


def test_same_fingerprint_is_idempotent(tmp_path):
    repo = IndexRepository(tmp_path / "indices.sqlite")
    first = run_backfill_groups(repo, {"G1": job()})
    second = run_backfill_groups(repo, {"G1": job()})
    assert first["G1"]["run_id"] == second["G1"]["run_id"]
    assert second["G1"]["status"] == "already_complete"


def test_1000_constituent_backfill_load_and_generation_switch(tmp_path):
    repo = IndexRepository(tmp_path / "indices.sqlite")
    codes = [f"I{i:04d}" for i in range(1000)]
    observations = [
        PriceObservation(day, code, 100 + (i % 17), 10000 + i, "GLOAD")
        for day in ("2026-02-02", "2026-02-03")
        for i, code in enumerate(codes)
    ]
    constituents = [Constituent(code, "GLOAD", "2026-02-02") for code in codes]
    coverage = CorporateActionCoverage(
        "2026-02-02", "2026-02-03", True, True, "fixture://complete-actions"
    )
    result = run_backfill_groups(
        repo, {"GLOAD": {"observations": observations, "constituents": constituents,
                         "base_date": "2026-02-02", "coverage": coverage}},
        max_workers=1, batch_size=1, writer_queue_size=1,
    )
    assert result["GLOAD"]["status"] == "success"
    assert result["GLOAD"]["rows"] == 8
    assert all(
        repo.history(f"GLOAD:{variant}")[-1]["constituent_count"] == 1000
        for variant in ("sector_cap_price", "sector_equal_price",
                        "sector_cap_total_return", "sector_equal_total_return")
    )

    run_backfill_groups(
        repo, {"GLOAD": {"observations": observations, "constituents": constituents,
                         "base_date": "2026-02-02"}},
    )
    assert {row["variant"] for row in repo.definitions("GLOAD")} == {
        "sector_cap_price", "sector_equal_price"
    }
    assert repo.history("GLOAD:sector_cap_total_return") == []


def test_phase1_phase2_management_and_phase3_publication_work_together(tmp_path):
    management = SectorIndexManagementService(tmp_path / "management.sqlite")
    for variant in (
        "sector_cap_price", "sector_equal_price",
        "sector_cap_total_return", "sector_equal_total_return",
    ):
        management.memberships.save_membership(SectorIndexConstituent(
            f"G1:{variant}", "G1", "A", "2026-01-02", None, "1", "1",
            "fixture://historical-membership", MembershipConfidence.SOURCE_CONFIRMED,
        ))
    dividend = SectorIndexEvent(
        event_id="DIV-1", ins_code="A", event_type=SectorIndexEventType.CASH_DIVIDEND,
        effective_date="2026-01-05", source_id="fixture-codal",
        source_reference="fixture://dividend/DIV-1", status=EventStatus.VALIDATED,
        confidence=DataConfidence.VERIFIED, ex_date="2026-01-05", cash_amount="5",
    )
    management.ingest_event(dividend)
    constituents = management.constituents_for_index("G1:sector_cap_price")
    normalized = management.actions_for_range("A", "2026-01-02", "2026-01-06")
    assert len(constituents) == 1
    assert len(normalized["actions"]) == 1
    assert normalized["incomplete"] == [] and normalized["unsupported"] == []

    observations = [
        PriceObservation("2026-01-02", "A", 100, 1000, "G1"),
        PriceObservation("2026-01-05", "A", 95, 1000, "G1"),
        PriceObservation("2026-01-06", "A", 95, 1000, "G1"),
    ]
    coverage = CorporateActionCoverage(
        "2026-01-02", "2026-01-06", True, True, "fixture://validated-dividend-coverage"
    )
    repo = IndexRepository(tmp_path / "published-indices.sqlite")
    result = run_backfill_groups(repo, {"G1": {
        "observations": observations, "constituents": constituents,
        "actions": normalized["actions"], "coverage": coverage,
        "base_date": "2026-01-02",
    }})
    series = result["G1"]["series"]
    assert series["G1:sector_cap_price"][-1].value == pytest.approx(950)
    assert series["G1:sector_cap_total_return"][-1].value == pytest.approx(1000)
    assert len(repo.history("G1:sector_cap_price")) == 3
    assert len(repo.history("G1:sector_cap_total_return")) == 3


def test_daily_calculation_keeps_legacy_single_group_return_shape(tmp_path):
    from sector_index_service.jobs.daily_calculation import run_daily_calculation

    repo = IndexRepository(tmp_path / "indices.sqlite")
    sample = job()
    result = run_daily_calculation(
        repo, "G1", sample["observations"], sample["constituents"],
        base_date="2026-01-02",
    )
    assert result["status"] == "success"
    assert "series" in result and "G1:sector_cap_price" in result["series"]


def test_phase2_suspension_policy_flows_through_phase4_engine_and_phase3_writer(tmp_path):
    management = SectorIndexManagementService(tmp_path / "management.sqlite")
    suspension = SectorIndexEvent(
        event_id="SUSP-A", ins_code="A",
        event_type=SectorIndexEventType.TRADING_SUSPENSION,
        effective_date="2026-01-02", source_id="fixture-exchange",
        source_reference="fixture://official-suspension/A/2026-01-02",
        status=EventStatus.VALIDATED, confidence=DataConfidence.VERIFIED,
    )
    management.ingest_event(suspension)
    policy = management.trading_observation_policy("A", "2026-01-02")
    observations = [
        PriceObservation("2026-01-01", "A", 100, 900, "G1"),
        PriceObservation("2026-01-01", "B", 100, 100, "G1"),
        PriceObservation(
            "2026-01-02", "A", 100, 900, "G1",
            trading_status=policy["trading_status"],
            trading_status_source_ref=policy["source_reference"],
        ),
        PriceObservation("2026-01-02", "B", 110, 100, "G1"),
    ]
    repository = IndexRepository(tmp_path / "published.sqlite")
    result = run_backfill_groups(repository, {"G1": {
        "observations": observations,
        "constituents": [Constituent("A", "G1", "2026-01-01"),
                         Constituent("B", "G1", "2026-01-01")],
        "base_date": "2026-01-01",
    }})
    series = result["G1"]["series"]
    assert series["G1:sector_cap_price"][-1].daily_return == pytest.approx(0.01)
    assert series["G1:sector_equal_price"][-1].daily_return == pytest.approx(0.05)
    assert repository.history("G1:sector_cap_price")[-1]["value"] == pytest.approx(1010)
