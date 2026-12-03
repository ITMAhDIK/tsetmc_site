"""Read-only smoke test on the selected 147-workbook repository.

The selected fixture has no validated dividend ledger. It is suitable for a
price-index path smoke test only; total-return output must remain unsupported.
"""
import os
import shutil
from pathlib import Path

import pytest

from sector_index_service.engine.index_calculator import (
    PriceObservation,
    TotalReturnDataUnavailable,
    calculate_price_indices,
    calculate_sector_indices,
)
from sector_index_service.models.constituent import Constituent

DATA = os.getenv("SECTOR_INDEX_TEST_DATA_DIR")
pytestmark = pytest.mark.skipif(not DATA, reason="selected GitHub test-data checkout is not configured")


def _text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _number(value):
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def test_selected_real_workbook_supports_price_indices_but_not_unvalidated_total_return():
    openpyxl = pytest.importorskip("openpyxl")
    root = Path(DATA)
    classification = openpyxl.load_workbook(
        root / "instrument_classification.xlsx", read_only=True, data_only=True
    )
    eligible = {}
    try:
        for sheet_name in ("Eligible_TSE", "Eligible_IFB"):
            if sheet_name not in classification.sheetnames:
                continue
            rows = classification[sheet_name].iter_rows(values_only=True)
            headers = [_text(value) for value in next(rows)]
            for row in rows:
                record = dict(zip(headers, row))
                code = _text(record.get("ins_code"))
                group = _text(record.get("cgrValCot"))
                if code and group:
                    eligible[code] = group
    finally:
        classification.close()

    candidate = None
    for path in sorted(root.glob("*.xlsx")):
        if path.name == "instrument_classification.xlsx":
            continue
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            required = {"metadata", "company_history", "holdings_history", "corporate_actions"}
            if not required.issubset(workbook.sheetnames):
                continue
            rows = workbook["metadata"].iter_rows(values_only=True)
            metadata = {
                _text(row[0]): row[1] for row in rows if row and row[0] is not None
            }
            code = _text(metadata.get("ins_code"))
            group = eligible.get(code)
            if not group:
                continue

            shares = {}
            rows = workbook["company_history"].iter_rows(values_only=True)
            headers = [_text(value) for value in next(rows)]
            for row in rows:
                record = dict(zip(headers, row))
                day = _text(record.get("date_gregorian"))[:10]
                count = _number(record.get("total_company_shares"))
                if day and count is not None and count > 0:
                    shares[day] = count

            prices = {}
            rows = workbook["holdings_history"].iter_rows(values_only=True)
            headers = [_text(value) for value in next(rows)]
            for row in rows:
                record = dict(zip(headers, row))
                day = _text(record.get("date_gregorian"))[:10]
                price = _number(record.get("price"))
                if (
                    day and price is not None and price > 0
                    and _text(record.get("valuation_status")) == "ok"
                ):
                    old = prices.setdefault(day, price)
                    if abs(old - price) > max(0.01, abs(old) * 1e-8):
                        raise AssertionError(f"conflicting prices for {code} at {day}")
            aligned = sorted(set(shares) & set(prices))
            if len(aligned) >= 2:
                candidate = (
                    group, code,
                    [PriceObservation(day, code, prices[day], shares[day], group) for day in aligned],
                )
                break
        finally:
            workbook.close()

    assert candidate is not None, "No selected eligible workbook has two aligned observations"
    group, code, observations = candidate
    constituents = [Constituent(code, group, observations[0].date)]
    price_series = calculate_price_indices(
        group, observations, constituents, base_date=observations[0].date
    )
    assert set(price_series) == {
        f"{group}:sector_cap_price", f"{group}:sector_equal_price"
    }
    assert all(len(series) >= 2 for series in price_series.values())
    assert all(series[0].value == 1000 for series in price_series.values())
    assert all(row.value > 0 for series in price_series.values() for row in series)
    with pytest.raises(TotalReturnDataUnavailable):
        calculate_sector_indices(
            group, observations, constituents, base_date=observations[0].date
        )



def test_all_eligible_selected_workbooks_through_phase1_phase2_phase3(tmp_path):
    """Exercise every eligible real workbook through calculation, membership
    persistence and staged SQLite publication without treating current
    classification as historical truth or inventing dividend coverage.
    """
    from sector_index_service.jobs.worker import run_backfill_groups
    from sector_index_service.models.constituent import (
        Constituent,
        MembershipConfidence,
        SectorIndexConstituent,
    )
    from sector_index_service.repositories.index_repository import IndexRepository
    from sector_index_service.services.management import SectorIndexManagementService

    openpyxl = pytest.importorskip("openpyxl")
    root = Path(DATA)
    classification = openpyxl.load_workbook(
        root / "instrument_classification.xlsx", read_only=True, data_only=True
    )
    eligible = {}
    try:
        for sheet_name in ("Eligible_TSE", "Eligible_IFB"):
            if sheet_name not in classification.sheetnames:
                continue
            rows = classification[sheet_name].iter_rows(values_only=True)
            headers = [_text(value) for value in next(rows)]
            for row in rows:
                record = dict(zip(headers, row))
                code = _text(record.get("ins_code"))
                group = _text(record.get("cgrValCot"))
                if code and group:
                    eligible[code] = group
    finally:
        classification.close()

    jobs = {}
    membership_service = SectorIndexManagementService(
        tmp_path / "sector-index-integration.sqlite"
    )
    variants = (
        "sector_cap_price",
        "sector_equal_price",
        "sector_cap_total_return",
        "sector_equal_total_return",
    )
    matched_codes = set()

    for path in sorted(root.glob("*.xlsx")):
        if path.name == "instrument_classification.xlsx":
            continue
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            required = {
                "metadata", "company_history", "holdings_history", "corporate_actions"
            }
            if not required.issubset(workbook.sheetnames):
                continue
            metadata_rows = workbook["metadata"].iter_rows(values_only=True)
            metadata = {
                _text(row[0]): row[1]
                for row in metadata_rows
                if row and row[0] is not None
            }
            code = _text(metadata.get("ins_code"))
            source_group = eligible.get(code)
            if not source_group:
                continue
            assert code not in matched_codes, f"duplicate eligible ins_code workbook: {code}"
            matched_codes.add(code)

            shares = {}
            rows = workbook["company_history"].iter_rows(values_only=True)
            headers = [_text(value) for value in next(rows)]
            for row in rows:
                record = dict(zip(headers, row))
                day = _text(record.get("date_gregorian"))[:10]
                count = _number(record.get("total_company_shares"))
                if day and count is not None and count > 0:
                    old = shares.setdefault(day, count)
                    assert abs(old - count) <= max(0.01, abs(old) * 1e-8), (
                        f"conflicting same-day share counts for {code} at {day}"
                    )

            prices = {}
            rows = workbook["holdings_history"].iter_rows(values_only=True)
            headers = [_text(value) for value in next(rows)]
            for row in rows:
                record = dict(zip(headers, row))
                day = _text(record.get("date_gregorian"))[:10]
                price = _number(record.get("price"))
                if (
                    day and price is not None and price > 0
                    and _text(record.get("valuation_status")) == "ok"
                ):
                    old = prices.setdefault(day, price)
                    assert abs(old - price) <= max(0.01, abs(old) * 1e-8), (
                        f"conflicting same-day valuation prices for {code} at {day}"
                    )

            aligned = sorted(set(shares) & set(prices))
            assert len(aligned) >= 2, f"{code} has fewer than two aligned observations"

            # Current classification is recorded as inferred for historical
            # membership: it is auditable, but deliberately excluded from
            # calculation inputs because it does not prove historical entry.
            for variant in variants:
                membership = SectorIndexConstituent(
                    index_id=f"{source_group}:{variant}",
                    sector_code=source_group,
                    ins_code=code,
                    valid_from=aligned[0],
                    membership_source=(
                        "selected-testdata://instrument_classification.xlsx"
                        "#current-eligible-classification"
                    ),
                    membership_confidence=MembershipConfidence.INFERRED,
                )
                assert membership_service.memberships.save_membership(membership) is True
                assert membership_service.memberships.save_membership(membership) is False
                assert membership_service.constituents_for_index(membership.index_id) == []
                active_members = membership_service.memberships.membership_as_of(
                    membership.index_id, aligned[-1], include_unverified=True
                )
                assert sum(item.ins_code == code for item in active_members) == 1

            # Give each real instrument an isolated test group so irregular
            # observation calendars cannot be mistaken for synchronous
            # exchange sessions or silently forward-filled.
            test_group = f"{source_group}__sample_{code}"
            observations = [
                PriceObservation(day, code, prices[day], shares[day], test_group)
                for day in aligned
            ]
            jobs[test_group] = {
                "observations": observations,
                "constituents": [Constituent(code, test_group, aligned[0])],
                "base_date": aligned[0],
                "instrument_metadata": [{
                    "ins_code": code,
                    "symbol": _text(metadata.get("symbol")) or None,
                    "instrument_name": _text(metadata.get("instrument_name")) or None,
                    "market": _text(metadata.get("market")) or None,
                    "source": f"selected-testdata://{path.name}#metadata",
                    "source_as_of": None,
                }],
            }
        finally:
            workbook.close()

    assert len(matched_codes) == 114, (
        f"expected 114 eligible sample instruments, found {len(matched_codes)}"
    )
    assert len(jobs) == 114

    repository = IndexRepository(tmp_path / "sector-index-integration.sqlite")
    first = run_backfill_groups(
        repository, jobs, max_workers=4, batch_size=20, writer_queue_size=8
    )
    assert len(first) == 114
    assert all(result["status"] == "success" for result in first.values())

    for group, job in jobs.items():
        code = job["observations"][0].ins_code
        expected_dates = len(job["observations"])
        definitions = repository.definitions(group)
        assert {item["variant"] for item in definitions} == {
            "sector_cap_price", "sector_equal_price"
        }
        for variant in ("sector_cap_price", "sector_equal_price"):
            history = repository.history(f"{group}:{variant}")
            assert len(history) == expected_dates
            assert history[0]["value"] == pytest.approx(1000)
            assert all(row["value"] > 0 for row in history)
            assert all(row["constituent_count"] == 1 for row in history)
        assert code

    # A full rerun over the same immutable source snapshot must not create
    # another published generation or duplicate daily rows.
    second = run_backfill_groups(
        repository, jobs, max_workers=4, batch_size=20, writer_queue_size=8
    )
    assert all(result["status"] == "already_complete" for result in second.values())
    with repository.connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM index_daily_values_staging"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM calculation_checkpoints"
        ).fetchone()[0] == 0

    benchmark_db = os.getenv("SECTOR_INDEX_BENCHMARK_DB_PATH")
    if benchmark_db:
        destination = Path(benchmark_db)
        destination.parent.mkdir(parents=True, exist_ok=True)
        import sqlite3
        with sqlite3.connect(tmp_path / "sector-index-integration.sqlite") as connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copy2(tmp_path / "sector-index-integration.sqlite", destination)

    with repository.connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM constituent_weight_history"
        ).fetchone()[0] > 0
        assert connection.execute(
            "SELECT COUNT(*) FROM instrument_metadata"
        ).fetchone()[0] == 114
        invalid_weight_sets = connection.execute(
            """SELECT COUNT(*) FROM (
            SELECT index_id,valid_from,SUM(weight) AS total_weight
            FROM constituent_weight_history GROUP BY index_id,valid_from
            HAVING ABS(total_weight-1.0)>0.00000001
            )"""
        ).fetchone()[0]
        assert invalid_weight_sets == 0

    quality = membership_service.quality_report()["membership"]
    assert quality["membership_records"] == 114 * len(variants)
    assert quality["non_calculation_confidence"] == 114 * len(variants)
    assert quality["overlaps"] == []
