"""Read-only smoke test on the selected immutable TSETMC workbook repository.

The selected fixture has no validated dividend ledger. It is suitable for a
price-index path smoke test only; total-return output must remain unsupported.
"""
import json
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
INDUSTRY_CLASSIFICATION = os.getenv("SECTOR_INDEX_INDUSTRY_CLASSIFICATION_PATH")
pytestmark = pytest.mark.skipif(
    not DATA or not INDUSTRY_CLASSIFICATION,
    reason="selected test-data checkout and official cSecVal classification are required",
)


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
    industry_data = json.loads(Path(INDUSTRY_CLASSIFICATION).read_text(encoding="utf-8"))
    if industry_data.get("status") != "pass":
        pytest.fail("official TSETMC cSecVal classification did not pass")
    eligible = {
        code: _text(record.get("sector_code"))
        for code, record in industry_data.get("instruments", {}).items()
        if _text(record.get("sector_code"))
    }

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
    industry_data = json.loads(Path(INDUSTRY_CLASSIFICATION).read_text(encoding="utf-8"))
    if industry_data.get("status") != "pass":
        pytest.fail("official TSETMC cSecVal classification did not pass")
    eligible = {
        code: _text(record.get("sector_code"))
        for code, record in industry_data.get("instruments", {}).items()
        if _text(record.get("sector_code"))
    }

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
                PriceObservation(
                    day, code, prices[day], shares[day], test_group,
                    source_reference=f"selected-testdata://{path.name}#company_history+holdings_history",
                )
                for day in aligned
            ]
            official_sector_name = _text(
                industry_data.get("instruments", {}).get(code, {}).get("sector_name")
            )
            jobs[test_group] = {
                "observations": observations,
                "constituents": [Constituent(code, test_group, aligned[0])],
                "base_date": aligned[0],
                "membership_provenance": {
                    code: {
                        "source": "selected-testdata://instrument_classification.xlsx#current-eligible-classification",
                        "confidence": "inferred",
                    }
                },
                "sector_metadata": ([{
                    "group_code": test_group,
                    "sector_name": official_sector_name,
                    "source": "TSETMC:Instrument/GetInstrumentIdentity",
                    "source_as_of": industry_data.get("instruments", {}).get(code, {}).get("sector_source_date"),
                }] if official_sector_name else []),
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

    expected_eligible_codes = set(eligible)
    missing_workbooks = sorted(expected_eligible_codes - matched_codes)
    unexpected_workbooks = sorted(matched_codes - expected_eligible_codes)
    assert matched_codes == expected_eligible_codes, (
        "eligible classification/workbook reconciliation failed: "
        f"expected={len(expected_eligible_codes)}, matched={len(matched_codes)}, "
        f"missing_workbooks={missing_workbooks[:20]}, "
        f"unexpected_workbooks={unexpected_workbooks[:20]}"
    )
    expected_instrument_count = len(expected_eligible_codes)
    assert len(jobs) == expected_instrument_count

    repository = IndexRepository(tmp_path / "sector-index-integration.sqlite")
    first = run_backfill_groups(
        repository, jobs, max_workers=4, batch_size=20, writer_queue_size=8
    )
    assert len(first) == expected_instrument_count
    assert all(result["status"] == "success" for result in first.values())
    expected_sector_metadata = sum(
        len(job.get("sector_metadata", ())) for job in jobs.values()
    )
    with repository.connect() as connection:
        persisted_sector_metadata = connection.execute(
            "SELECT COUNT(*) FROM sector_metadata"
        ).fetchone()[0]
    assert persisted_sector_metadata == expected_sector_metadata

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
        ).fetchone()[0] == expected_instrument_count
        invalid_weight_sets = connection.execute(
            """SELECT COUNT(*) FROM (
            SELECT index_id,valid_from,SUM(weight) AS total_weight
            FROM constituent_weight_history GROUP BY index_id,valid_from
            HAVING ABS(total_weight-1.0)>0.00000001
            )"""
        ).fetchone()[0]
        assert invalid_weight_sets == 0

    # Phase 7.1 must be exercised on the same real selected-workbook run,
    # not only by synthetic unit fixtures. Current classification is inferred,
    # so these rows must remain explicitly non-valid for historical analytics.
    # This real-workbook path calls calculate_price_indices, which publishes
    # exactly two price variants. Total-return variants are not emitted here.
    published_price_variants = ("sector_cap_price", "sector_equal_price")
    expected_analytics_rows = sum(
        len({row.date for row in job["observations"]}) * len(published_price_variants)
        for job in jobs.values()
    )
    with repository.connect() as connection:
        analytics_summary = connection.execute(
            """SELECT COUNT(*) AS row_count,
                      COUNT(DISTINCT ins_code) AS instrument_count,
                      COUNT(DISTINCT index_id) AS index_count,
                      SUM(CASE WHEN quality_status='base_observation' THEN 1 ELSE 0 END) AS base_rows,
                      SUM(CASE WHEN quality_status='membership_not_verified' THEN 1 ELSE 0 END) AS unverified_rows,
                      SUM(CASE WHEN member_return IS NOT NULL AND prior_weight IS NOT NULL THEN 1 ELSE 0 END) AS populated_return_rows,
                      SUM(CASE WHEN price_source_reference='' THEN 1 ELSE 0 END) AS missing_source_rows
               FROM member_daily_analytics"""
        ).fetchone()
        assert analytics_summary["row_count"] == expected_analytics_rows
        assert analytics_summary["instrument_count"] == expected_instrument_count
        assert analytics_summary["index_count"] == expected_instrument_count * len(published_price_variants)
        assert analytics_summary["base_rows"] == expected_instrument_count * len(published_price_variants)
        assert analytics_summary["unverified_rows"] > 0
        assert analytics_summary["populated_return_rows"] > 0
        assert analytics_summary["missing_source_rows"] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM member_daily_analytics WHERE quality_status='valid'"
        ).fetchone()[0] == 0
        assert connection.execute(
            "SELECT COUNT(*) FROM member_daily_analytics WHERE membership_confidence!='inferred'"
        ).fetchone()[0] == 0

    quality = membership_service.quality_report()["membership"]
    assert quality["membership_records"] == expected_instrument_count * len(variants)
    assert quality["non_calculation_confidence"] == expected_instrument_count * len(variants)
    assert quality["overlaps"] == []


def test_all_official_industry_membership_groups_through_phase1_phase2_phase3(tmp_path):
    """Build real multi-constituent group indices from the official 30-day member feed.

    Membership is a current official snapshot, so the test deliberately stores
    historical membership as inferred. This validates the Phase 1-3 pipeline
    and Phase 5 API data path without claiming a certified historical universe.
    """
    from sector_index_service.engine.index_calculator import PriceObservation
    from sector_index_service.jobs.worker import run_backfill_groups
    from sector_index_service.models.constituent import (
        Constituent,
        MembershipConfidence,
        SectorIndexConstituent,
    )
    from sector_index_service.repositories.index_repository import IndexRepository
    from sector_index_service.services.management import SectorIndexManagementService
    from sector_index_service.validation.independent import reconstruct_dated_share_history

    classification_path = os.getenv("SECTOR_INDEX_OFFICIAL_CLASSIFICATION_PATH")
    if not classification_path:
        pytest.skip("official TSETMC membership and member-history artifact is required")
    industry_data = json.loads(Path(classification_path).read_text(encoding="utf-8"))
    if industry_data.get("status") != "pass":
        pytest.fail("official TSETMC classification and index collection did not pass")

    members_by_group = industry_data.get("official_sector_members", {})
    history_by_group = industry_data.get("related_company_thirty_day_history", {})
    details = industry_data.get("official_member_instrument_details", {})
    share_changes = industry_data.get("official_member_share_changes", {})
    jobs = {}
    membership_service = SectorIndexManagementService(
        tmp_path / "official-sector-index-integration.sqlite"
    )
    variants = ("sector_cap_price", "sector_equal_price")
    skipped_groups = {}
    total_constituents = 0
    official_sector_names = {
        _text(item.get("sector_code")): _text(item.get("sector_name_official"))
        for item in industry_data.get("official_index_catalogue", [])
        if _text(item.get("sector_code")) and _text(item.get("sector_name_official"))
    }

    for group_code, member_rows in sorted(members_by_group.items()):
        member_codes = sorted({
            _text((row.get("instrument") or row).get("insCode") or row.get("insCode"))
            for row in member_rows
            if _text((row.get("instrument") or row).get("insCode") or row.get("insCode"))
        })
        if not member_codes:
            skipped_groups[group_code] = "empty_official_membership_snapshot"
            continue

        history = history_by_group.get(group_code, [])
        prices_by_code = {code: {} for code in member_codes}
        conflict = False
        for row in history:
            code = _text(row.get("insCode") or row.get("ins_code"))
            day = _text(row.get("dEven"))
            price = _number(row.get("pClosing"))
            if code not in prices_by_code or not day or price is None or price <= 0:
                continue
            if len(day) == 8 and day.isdigit():
                day = f"{day[:4]}-{day[4:6]}-{day[6:]}"
            else:
                day = day[:10]
            previous = prices_by_code[code].get(day)
            if previous is not None and abs(previous - price) > max(0.01, abs(previous) * 1e-8):
                conflict = True
                break
            prices_by_code[code][day] = price
        if conflict or any(not values for values in prices_by_code.values()):
            skipped_groups[group_code] = "conflicting_or_missing_member_prices"
            continue

        common_dates = sorted(set.intersection(*(
            set(values) for values in prices_by_code.values()
        )))
        if len(common_dates) < 2:
            skipped_groups[group_code] = "fewer_than_two_common_member_sessions"
            continue

        current_shares = {
            code: _number(details.get(code, {}).get("shares_outstanding"))
            for code in member_codes
        }
        share_rows, share_report = reconstruct_dated_share_history(
            history, member_codes, share_changes, current_shares
        )
        if not share_report["complete"]:
            skipped_groups[group_code] = (
                "issued_share_history_incomplete:"
                + str(share_report["rejected_members"])
            )
            continue
        shares_by_code_day = {
            (row["insCode"], str(row["dEven"])): _number(row["zTitad"])
            for row in share_rows
        }

        observations = []
        for day in common_dates:
            for code in member_codes:
                share_count = shares_by_code_day.get((code, day.replace("-", "")))
                if share_count is None or share_count <= 0:
                    conflict = True
                    break
                observations.append(PriceObservation(
                    day, code, prices_by_code[code][day], share_count, group_code
                ))
            if conflict:
                break
        if conflict:
            skipped_groups[group_code] = "reconstructed_share_observation_missing"
            continue

        constituents = [
            Constituent(code, group_code, common_dates[0])
            for code in member_codes
        ]
        for variant in variants:
            for code in member_codes:
                membership = SectorIndexConstituent(
                    index_id=f"{group_code}:{variant}",
                    sector_code=group_code,
                    ins_code=code,
                    valid_from=common_dates[0],
                    membership_source=(
                        "TSETMC:GetIndexCompany/current-membership-snapshot"
                    ),
                    membership_confidence=MembershipConfidence.INFERRED,
                )
                assert membership_service.memberships.save_membership(membership) is True

        metadata = []
        member_instrument_by_code = {
            _text((row.get("instrument") or row).get("insCode") or row.get("insCode")):
                (row.get("instrument") or row)
            for row in member_rows
        }
        for code in member_codes:
            instrument = member_instrument_by_code.get(code, {})
            metadata.append({
                "ins_code": code,
                "symbol": _text(instrument.get("lVal18AFC")) or details.get(code, {}).get("symbol"),
                "instrument_name": _text(instrument.get("lVal30")),
                "market": _text(instrument.get("flowTitle")),
                "source": "TSETMC:GetIndexCompany/current-membership-snapshot",
                "source_as_of": None,
            })
        jobs[group_code] = {
            "observations": observations,
            "constituents": constituents,
            "base_date": common_dates[0],
            "sector_metadata": ([{
                "group_code": group_code,
                "sector_name": official_sector_names[group_code],
                "source": "TSETMC:Index/GetIndexB1",
                "source_as_of": None,
            }] if group_code in official_sector_names else []),
            "instrument_metadata": metadata,
        }
        total_constituents += len(member_codes)

    assert len(jobs) >= 30, (
        f"expected at least 30 complete official industry groups, built {len(jobs)}; "
        f"skipped={skipped_groups}"
    )
    assert total_constituents >= 250, (
        f"expected at least 250 official members, built {total_constituents}; "
        f"skipped={skipped_groups}"
    )

    unique_instrument_codes = {
        constituent.ins_code
        for job in jobs.values()
        for constituent in job["constituents"]
    }
    repository = IndexRepository(tmp_path / "official-sector-index-integration.sqlite")
    results = run_backfill_groups(
        repository, jobs, max_workers=4, batch_size=20, writer_queue_size=8
    )
    assert len(results) == len(jobs)
    assert all(result["status"] == "success" for result in results.values())

    for group_code, job in jobs.items():
        expected_dates = len({row.date for row in job["observations"]})
        expected_members = len(job["constituents"])
        definitions = repository.definitions(group_code)
        assert {item["variant"] for item in definitions} == set(variants)
        for variant in variants:
            history_rows = repository.history(f"{group_code}:{variant}")
            assert len(history_rows) == expected_dates
            assert history_rows[0]["value"] == pytest.approx(1000)
            assert all(row["value"] > 0 for row in history_rows)
            assert all(row["constituent_count"] == expected_members for row in history_rows)

    with repository.connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM constituent_weight_history"
        ).fetchone()[0] > 0
        assert connection.execute(
            "SELECT COUNT(*) FROM instrument_metadata"
        ).fetchone()[0] == len(unique_instrument_codes)
        invalid_weight_sets = connection.execute(
            """SELECT COUNT(*) FROM (
            SELECT index_id,valid_from,SUM(weight) AS total_weight
            FROM constituent_weight_history GROUP BY index_id,valid_from
            HAVING ABS(total_weight-1.0)>0.00000001
            )"""
        ).fetchone()[0]
        assert invalid_weight_sets == 0

    quality = membership_service.quality_report()["membership"]
    assert quality["membership_records"] == total_constituents * len(variants)
    assert quality["non_calculation_confidence"] == total_constituents * len(variants)

    benchmark_db = os.getenv("SECTOR_INDEX_BENCHMARK_DB_PATH")
    if benchmark_db:
        destination = Path(benchmark_db)
        destination.parent.mkdir(parents=True, exist_ok=True)
        import sqlite3
        with sqlite3.connect(tmp_path / "official-sector-index-integration.sqlite") as connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        shutil.copy2(tmp_path / "official-sector-index-integration.sqlite", destination)
    print(json.dumps({
        "official_groups_built": len(jobs),
        "official_constituents_built": total_constituents,
        "unique_official_instruments_built": len(unique_instrument_codes),
        "skipped_groups": skipped_groups,
        "common_sessions_by_group": {
            group: len({row.date for row in job["observations"]})
            for group, job in jobs.items()
        },
        "membership_confidence": "inferred_current_snapshot_not_historical_certification",
        "total_return": "not_calculated_without_validated_dividend_ledger",
    }, ensure_ascii=False, indent=2))


def test_phase5_api_reads_only_the_published_selected_workbook_database(monkeypatch):
    """Exercise Phase 5 HTTP reads against the disposable DB built from selected workbooks."""
    import sqlite3

    database = os.getenv("SECTOR_INDEX_API_TEST_DB_PATH")
    if not database:
        pytest.skip("selected-workbook disposable Sector Index database is required")
    database_path = Path(database)
    assert database_path.is_file(), f"selected-workbook database is missing: {database_path}"

    from fastapi.testclient import TestClient
    import sector_index_service.api as api

    # Find the two sample groups with the largest common-date overlap so the
    # compare assertion verifies a genuinely shared base date.
    with sqlite3.connect(database_path) as connection:
        source_rows = connection.execute(
            """SELECT d.group_code, v.date
               FROM index_definitions d
               JOIN index_daily_values v ON v.index_id=d.index_id
               WHERE d.variant='sector_cap_price' AND d.active=1
                 AND v.quality_status='valid'
               ORDER BY d.group_code, v.date"""
        ).fetchall()
    dates_by_group = {}
    for group_code, day in source_rows:
        dates_by_group.setdefault(group_code, set()).add(day)
    groups = sorted(dates_by_group)
    pairs = [
        (len(dates_by_group[left] & dates_by_group[right]), left, right,
         sorted(dates_by_group[left] & dates_by_group[right]))
        for index, left in enumerate(groups)
        for right in groups[index + 1:]
    ]
    best_pair = max(pairs, default=None, key=lambda item: item[0])

    with sqlite3.connect(database_path) as connection:
        expected_index_count = connection.execute(
            "SELECT COUNT(*) FROM index_definitions WHERE active=1"
        ).fetchone()[0]
    assert expected_index_count > 0, "selected sample did not publish any index definitions"

    monkeypatch.setattr(api, "DB_PATH", str(database_path))
    api.app.dependency_overrides[api.current_user] = lambda: {
        "permissions": ["analytics.read"], "roles": ["user"]
    }
    try:
        with TestClient(api.app) as client:
            listed = client.get("/api/v1/sector-indices", params={"limit": 200})
            assert listed.status_code == 200, listed.text
            payload = listed.json()
            rows = payload["data"]
            assert payload["meta"]["total"] == expected_index_count
            assert len(rows) == expected_index_count
            assert all(row["latest_value"] is not None for row in rows)

            first = next(
                row for row in rows if row["index_type"] == "sector_cap_price"
            )
            history = client.get(
                f"/api/v1/sector-indices/{first['sector_code']}/history",
                params={"index_type": "sector_cap_price"},
            )
            assert history.status_code == 200, history.text
            history_rows = history.json()["data"]
            assert len(history_rows) >= 2
            assert history_rows[0]["value"] == pytest.approx(1000)

            if best_pair and best_pair[0] > 0:
                _, left, right, common_dates = best_pair
                compare = client.get(
                    "/api/v1/sector-indices/compare",
                    params=[
                        ("sector_codes", left), ("sector_codes", right),
                        ("index_type", "sector_cap_price"),
                        ("start_date", common_dates[0]),
                        ("end_date", common_dates[-1]),
                        ("normalization", "percentage_return"),
                    ],
                )
                assert compare.status_code == 200, compare.text
                comparison = compare.json()["data"]
                assert comparison["normalization"] == "percentage_return"
                assert comparison["common_dates"] == common_dates
                for code in (left, right):
                    observations = comparison["series"][f"{code}:sector_cap_price"]["observations"]
                    base_point = next(point for point in observations if point["date"] == common_dates[0])
                    assert base_point["value"] == pytest.approx(0.0)
            else:
                pytest.skip("the selected real workbooks have no shared trading date for a two-group comparison")
    finally:
        api.app.dependency_overrides.clear()
