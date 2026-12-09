# Current owner-authorized workbook scope is exactly 47 files; keep this integration path pinned to the 47-file manifest.
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sqlite3
import sys
import tempfile
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sector_index_service.adapters.workbook_dataset_adapter import load_workbook_dataset
from sector_index_service.adapters.phase2_event_adapter import apply_phase2_events
from sector_index_service.api import build_four_indices
from sector_index_service.engine.index_calculator import IndexCalculationError
from sector_index_service.models.constituent_history import IndexConstituent, IndexEvent
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.repositories.index_repository import IndexRepository
from sector_index_service.repositories.backfill_checkpoint_repository import BackfillCheckpointRepository
from sector_index_service.jobs.checkpointed_backfill import run_historical_backfill


def headers(ws):
    return [str(v).strip() if v is not None else "" for v in next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())]


def inspect_workbook(path: Path, expected_id: str) -> dict:
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        sheets = set(wb.sheetnames)
        missing_sheets = sorted({"metadata", "holdings_history", "company_history"} - sheets)
        metadata = {}
        if "metadata" in sheets:
            for row in wb["metadata"].iter_rows(min_row=2, values_only=True):
                if len(row) >= 2 and row[0] is not None:
                    metadata[str(row[0]).strip()] = str(row[1] or "").strip()
        actual_id = metadata.get("ins_code") or expected_id
        holdings_headers = set(headers(wb["holdings_history"])) if "holdings_history" in sheets else set()
        company_headers = set(headers(wb["company_history"])) if "company_history" in sheets else set()
        required_price = {"date_gregorian", "price", "price_date"}
        required_shares = {"date_gregorian", "total_company_shares"}
        return {
            "file": path.name,
            "size_bytes": path.stat().st_size,
            "expected_ins_code": expected_id,
            "metadata_ins_code": metadata.get("ins_code"),
            "instrument_id_matches": str(actual_id) == str(expected_id),
            "metadata_cSecVal": metadata.get("cSecVal") or metadata.get("group_code") or metadata.get("sector_code"),
            "metadata_lSecVal": metadata.get("lSecVal") or metadata.get("group_name"),
            "sheets": sorted(sheets),
            "missing_required_sheets": missing_sheets,
            "price_columns_ready": required_price.issubset(holdings_headers),
            "missing_price_columns": sorted(required_price - holdings_headers),
            "shares_columns_ready": required_shares.issubset(company_headers),
            "missing_shares_columns": sorted(required_shares - company_headers),
        }
    finally:
        wb.close()


def compare_series(expected, actual, group_code: str, series_code: str) -> list[dict]:
    issues = []
    left, right = expected.points, actual.points
    if len(left) != len(right):
        issues.append({"group": group_code, "series": series_code, "issue": "point_count_mismatch", "expected": len(left), "actual": len(right)})
        return issues
    for a, b in zip(left, right):
        if a.date != b.date:
            issues.append({"group": group_code, "series": series_code, "date": a.date, "issue": "date_mismatch", "actual": b.date})
            continue
        if not math.isclose(a.value, b.value, rel_tol=1e-10, abs_tol=1e-8):
            issues.append({"group": group_code, "series": series_code, "date": a.date, "issue": "index_value_mismatch", "expected": a.value, "actual": b.value})
        if a.daily_return is None or b.daily_return is None:
            if a.daily_return != b.daily_return:
                issues.append({"group": group_code, "series": series_code, "date": a.date, "issue": "daily_return_null_mismatch"})
        elif not math.isclose(a.daily_return, b.daily_return, rel_tol=1e-10, abs_tol=1e-10):
            issues.append({"group": group_code, "series": series_code, "date": a.date, "issue": "daily_return_mismatch", "expected": a.daily_return, "actual": b.daily_return})
        if a.divisor is None or b.divisor is None:
            if a.divisor != b.divisor:
                issues.append({"group": group_code, "series": series_code, "date": a.date, "issue": "divisor_null_mismatch"})
        elif not math.isclose(a.divisor, b.divisor, rel_tol=1e-10, abs_tol=1e-10):
            issues.append({"group": group_code, "series": series_code, "date": a.date, "issue": "divisor_mismatch"})
        if a.constituent_count != b.constituent_count:
            issues.append({"group": group_code, "series": series_code, "date": a.date, "issue": "constituent_count_mismatch"})
        for field in ("weights", "applied_weights"):
            expected_weights = dict(a.metadata.get(field) or {})
            actual_weights = dict(b.metadata.get(field) or {})
            if set(expected_weights) != set(actual_weights):
                issues.append({"group": group_code, "series": series_code, "date": a.date, "issue": f"{field}_constituents_mismatch"})
                continue
            for symbol in sorted(expected_weights):
                if not math.isclose(float(expected_weights[symbol]), float(actual_weights[symbol]), rel_tol=1e-10, abs_tol=1e-10):
                    issues.append({"group": group_code, "series": series_code, "date": a.date, "issue": f"{field}_value_mismatch", "symbol": symbol})
        if sorted(a.metadata.get("active_constituents") or []) != sorted(b.metadata.get("active_constituents") or []):
            issues.append({"group": group_code, "series": series_code, "date": a.date, "issue": "active_constituents_mismatch"})
    return issues

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--sector-reference", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    files = manifest["files"]
    if len(files) != 47:
        raise RuntimeError(f"expected exactly 47 manifest files, found {len(files)}")

    file_audit = []
    integrity_errors = []
    for item in files:
        path = args.dataset_root / item["filename"]
        if not path.is_file():
            integrity_errors.append({"file": item["filename"], "error": "file_missing"})
            continue
        actual_size = path.stat().st_size
        if actual_size != item["size_bytes"]:
            integrity_errors.append({"file": item["filename"], "error": "size_mismatch", "expected": item["size_bytes"], "actual": actual_size})
        hasher = hashlib.sha1()
        hasher.update(f"blob {actual_size}\0".encode("ascii"))
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                hasher.update(chunk)
        digest = hasher.hexdigest()
        if digest != item["blob_sha"]:
            integrity_errors.append({"file": item["filename"], "error": "git_blob_sha_mismatch", "expected": item["blob_sha"], "actual": digest})
        file_audit.append(inspect_workbook(path, item["ins_code"]))

    structural_failures = [
        item for item in file_audit
        if item["missing_required_sheets"] or not item["price_columns_ready"]
        or not item["shares_columns_ready"] or not item["instrument_id_matches"]
    ]

    # Use only the selected 47 workbooks. Do not silently mix in older files.
    groups = load_workbook_dataset(args.dataset_root, args.sector_reference)
    ref = json.loads(args.sector_reference.read_text(encoding="utf-8")).get("instruments", {})
    sector_map = {
        str(row.get("ins_code") or key): str(row.get("cSecVal") or "").strip()
        for key, row in ref.items() if isinstance(row, dict) and str(row.get("cSecVal") or "").strip()
    }
    audit_by_id = {row["expected_ins_code"]: row for row in file_audit}
    mapped = [
        x for x in files
        if x["ins_code"] in sector_map
        or str(audit_by_id.get(x["ins_code"], {}).get("metadata_cSecVal") or "").strip()
    ]
    unmapped = [x for x in files if x not in mapped]
    mapping_sources = {
        x["ins_code"]: (
            "sector_reference" if x["ins_code"] in sector_map else "explicit_workbook_metadata"
        )
        for x in mapped
    }

    report = {
        "dataset_repository": manifest["dataset_repository"],
        "dataset_commit": manifest["dataset_commit"],
        "selection_rule": manifest["selection_rule"],
        "selected_file_count": len(files),
        "selected_total_size_bytes": manifest["total_size_bytes"],
        "file_integrity_errors": integrity_errors,
        "workbook_structural_failures": structural_failures,
        "files": file_audit,
        "mapped_file_count": len(mapped),
        "unmapped_file_count": len(unmapped),
        "unmapped_files": [{"filename": x["filename"], "ins_code": x["ins_code"]} for x in unmapped],
        "mapping_source_counts": {
            "sector_reference": sum(1 for source in mapping_sources.values() if source == "sector_reference"),
            "explicit_workbook_metadata": sum(1 for source in mapping_sources.values() if source == "explicit_workbook_metadata"),
        },
        "workbook_metadata_group_conflicts": [
            {
                "filename": item["filename"],
                "ins_code": item["ins_code"],
                "reference_cSecVal": sector_map[item["ins_code"]],
                "workbook_cSecVal": str(audit_by_id.get(item["ins_code"], {}).get("metadata_cSecVal") or "").strip(),
            }
            for item in files
            if item["ins_code"] in sector_map
            and str(audit_by_id.get(item["ins_code"], {}).get("metadata_cSecVal") or "").strip()
            and str(audit_by_id.get(item["ins_code"], {}).get("metadata_cSecVal") or "").strip() != sector_map[item["ins_code"]]
        ],
        "groups_loaded": len(groups),
        "group_results": {},
        "integration_errors": [],
        "integration_warnings": [],
        "production_readiness": {
            "historical_membership_verified": False,
            "complete_cash_dividend_history_verified": False,
            "note": "The run below uses a clearly labelled current-sector snapshot and a synthetic Phase 2 dividend fixture only to verify Phase 1/2/3 service integration. It is not a production historical-index calculation."
        },
    }

    for group_code, inputs in sorted(groups.items()):
        group_report = {
            "constituents": len(inputs.constituents),
            "observations": len(inputs.observations),
            "workbook_actions": len(inputs.actions),
            "adapter_warnings": list(inputs.warnings[:25]),
            "phase1_full_engine": "not_run",
            "phase2_persistence_and_adapter": "not_run",
            "phase3_checkpointed_backfill": "not_run",
            "four_series_compared": False,
            "four_series_prefix_compared": False,
            "idempotent_rerun": False,
        }
        report["group_results"][group_code] = group_report
        coverage_rows: dict[str, set[str]] = {}
        for observation in inputs.observations:
            coverage_rows.setdefault(observation.date, set()).add(observation.instrument_id)
        coverage_gaps = []
        missing_by_symbol = Counter()
        complete_sessions = 0
        for day, observed_ids in sorted(coverage_rows.items()):
            active_ids = {
                member.instrument_id for member in inputs.constituents
                if member.active_on(day)
            }
            missing_ids = sorted(active_ids - observed_ids)
            if missing_ids:
                coverage_gaps.append({"date": day, "missing_instrument_ids": missing_ids})
                for instrument_id in missing_ids:
                    missing_by_symbol[instrument_id] += 1
            else:
                complete_sessions += 1
        total_sessions = len(coverage_rows)
        group_report["price_coverage"] = {
            "calendar_sessions_in_union": total_sessions,
            "complete_sessions": complete_sessions,
            "incomplete_sessions": len(coverage_gaps),
            "complete_session_pct": round(100.0 * complete_sessions / total_sessions, 4) if total_sessions else 0.0,
            "missing_observations_by_symbol": dict(sorted(missing_by_symbol.items())),
            "first_gaps": coverage_gaps[:20],
            "policy": "Ordinary missing rows may carry the previous close for at most 3 group sessions. Workbook-evidenced no-price records may carry the previous close for at most 3 sessions and remain explicitly flagged. Unverified stale/suspension rows fail closed.",
            "explicit_stale_rows": [
                {"date": row.date, "instrument_id": row.instrument_id,
                 "carried_forward": row.carried_forward,
                 "source_gap_verified": row.source_gap_verified}
                for row in inputs.observations if row.stale
            ],
        }
        if not inputs.constituents or not inputs.observations:
            group_report["phase1_full_engine"] = "blocked_no_usable_price_share_observations"
            group_report["phase2_persistence_and_adapter"] = "blocked_no_constituents"
            group_report["phase3_checkpointed_backfill"] = "blocked_no_observations"
            report["integration_warnings"].append(f"group {group_code}: no usable price/share observations")
            continue

        connection = sqlite3.connect(":memory:")
        try:
            index_repo = IndexRepository(connection)
            index_repo.initialize()
            constituent_repo = ConstituentRepository(connection)
            constituent_repo.initialize()
            checkpoint_repo = BackfillCheckpointRepository(connection)
            checkpoint_repo.initialize()

            # Persist the selected workbook constituents as a test-only current-snapshot membership.
            for member in inputs.constituents:
                constituent_repo.add_membership(
                    IndexConstituent(
                        index_id=f"sector:{group_code}",
                        ins_code=member.instrument_id,
                        group_code=group_code,
                        valid_from=member.effective_from,
                        valid_to=member.effective_to,
                        eligible=member.eligible,
                        exclusion_reason=member.exclusion_reason,
                    ),
                    source_reference="TEST_ONLY: current instrument_sectors.json snapshot",
                )
            persisted_members = constituent_repo.list_group(group_code)
            if {m.instrument_id for m in persisted_members} != {m.instrument_id for m in inputs.constituents}:
                raise RuntimeError(f"group {group_code}: Phase 2 membership persistence mismatch")

            # Add one synthetic, explicitly test-only dividend event when there are at least two
            # common sessions. This validates the Phase 2 event -> Phase 1 action -> Phase 3 path.
            all_ids = {m.instrument_id for m in persisted_members}
            dates_by_id = {
                ins: {row.date for row in inputs.observations if row.instrument_id == ins}
                for ins in all_ids
            }
            common_dates = sorted(set.intersection(*dates_by_id.values())) if dates_by_id else []
            synthetic_dividend = False
            if len(common_dates) >= 2 and persisted_members:
                chosen = persisted_members[0].instrument_id
                chosen_row = next(row for row in inputs.observations if row.instrument_id == chosen and row.date == common_dates[1])
                constituent_repo.append_event(IndexEvent(
                    ins_code=chosen,
                    event_type="cash_dividend",
                    effective_date=common_dates[1],
                    index_id=f"sector:{group_code}:sector_cap_total_return",
                    source_reference="TEST_ONLY:SYNTHETIC_DIVIDEND_FIXTURE",
                    metadata={"verified": True, "cash_per_share": max(0.01, chosen_row.close * 0.001)},
                ))
                synthetic_dividend = True

            phase2_observations, phase2_actions, phase2_warnings = apply_phase2_events(
                connection, group_code, all_ids, inputs.observations, inputs.actions
            )
            if synthetic_dividend and not any(
                a.instrument_id == persisted_members[0].instrument_id
                and a.effective_date == common_dates[1]
                and a.action_type.value == "cash_dividend"
                and a.verified
                for a in phase2_actions
            ):
                raise RuntimeError(f"group {group_code}: Phase 2 event did not reach Phase 1 action inputs")
            group_report["phase2_persistence_and_adapter"] = "passed"
            group_report["phase2_synthetic_dividend_fixture"] = synthetic_dividend
            group_report["phase2_warnings"] = list(phase2_warnings)

            # Phase 1 full-history engine. Ordinary missing rows remain limited
            # to three group sessions. Only workbook-evidenced no-price records
            # may use the same three-session flagged carry policy.
            phase1_series = None
            phase1_error = None
            try:
                phase1_series = build_four_indices(
                    group_code, phase2_observations, persisted_members, phase2_actions
                )
                group_report["phase1_full_engine"] = "passed"
                group_report["phase1_series_points"] = {k: len(v.points) for k, v in phase1_series.items()}
            except IndexCalculationError as exc:
                phase1_error = exc
                group_report["phase1_full_engine"] = "blocked_source_data_quality_gate"
                group_report["phase1_data_gap"] = str(exc)

            # Phase 3 is always run, even when Phase 1 detects a data gap. It must
            # checkpoint the valid prefix, log the exact failing date/symbols, and
            # refuse to persist any partial point for the failing session.
            phase3_series = None
            phase3_error = None
            try:
                phase3_series = run_historical_backfill(
                    [group_code],
                    lambda _group: phase2_observations,
                    lambda _group: persisted_members,
                    lambda _group: phase2_actions,
                    index_repo,
                    constituent_repository=constituent_repo,
                    checkpoint_repository=checkpoint_repo,
                    historical_membership_ready=True,
                    total_return_ready=True,
                    algorithm_version="phase123-real-47-subset-test-v4",
                )[group_code]
                group_report["phase3_checkpointed_backfill"] = "passed"
            except Exception as exc:
                if not phase1_error or type(exc) is not type(phase1_error) or str(exc) != str(phase1_error):
                    raise
                phase3_error = exc
                match = re.search(
                    r"(?:for ([0-9]{10,25}) )?on (\d{4}-\d{2}-\d{2}):?",
                    str(exc),
                )
                if not match:
                    raise RuntimeError(f"group {group_code}: Phase 3 error has no parseable date") from exc
                error_symbol, error_date = match.group(1), match.group(2)
                matching_gap = next(
                    (gap for gap in coverage_gaps
                     if gap["date"] == error_date
                     and (not error_symbol or error_symbol in gap["missing_instrument_ids"])),
                    None,
                )
                matching_stale_row = next(
                    (row for row in phase2_observations
                     if row.date == error_date
                     and (not error_symbol or row.instrument_id == error_symbol)
                     and row.stale),
                    None,
                )
                if matching_gap is None and matching_stale_row is None:
                    raise RuntimeError(
                        f"group {group_code}: engine failure {error_symbol} on {error_date} "
                        "does not match an audited missing-observation or explicit-stale row"
                    ) from exc
                group_report["phase3_error_source"] = (
                    "missing_active_observation" if matching_gap is not None
                    else "explicit_stale_source_row"
                )
                error_rows = checkpoint_repo.errors(group_code)
                if not any(
                    row["error_date"] == error_date
                    and row["error_code"] == type(exc).__name__
                    and row["message"] == str(exc)
                    for row in error_rows
                ):
                    raise RuntimeError(f"group {group_code}: Phase 3 did not persist its data-gap error") from exc

                checkpoints_before = {
                    code: checkpoint_repo.latest(group_code, code)
                    for code in (
                        "sector_cap_price", "sector_equal_price",
                        "sector_cap_total_return", "sector_equal_total_return",
                    )
                }
                point_counts_before = {
                    code: connection.execute(
                        "SELECT COUNT(*) FROM sector_index_points WHERE index_code=? AND date=?",
                        (f"sector:{group_code}:{code}", error_date),
                    ).fetchone()[0]
                    for code in checkpoints_before
                }
                if any(point_counts_before.values()):
                    raise RuntimeError(f"group {group_code}: failed date {error_date} has persisted partial index points")
                if any(
                    item is not None and item["checkpoint_date"] >= error_date
                    for item in checkpoints_before.values()
                ):
                    raise RuntimeError(f"group {group_code}: checkpoint advanced through failed date {error_date}")

                group_report["phase3_checkpointed_backfill"] = "blocked_fail_closed_on_same_data_gap"
                group_report["phase3_error_logged"] = True
                group_report["phase3_error_date"] = error_date
                group_report["phase3_error_symbol"] = error_symbol
                group_report["phase3_checkpoint_dates_before_gap"] = {
                    code: item["checkpoint_date"] if item else None
                    for code, item in checkpoints_before.items()
                }
                group_report["phase3_points_on_failed_date"] = point_counts_before

                counts_before = {
                    code: connection.execute(
                        "SELECT COUNT(*) FROM sector_index_points WHERE index_code=?",
                        (f"sector:{group_code}:{code}",),
                    ).fetchone()[0]
                    for code in checkpoints_before
                }
                # Resume once from the saved checkpoint. It must hit the same source
                # gap without duplicating any already committed daily prefix.
                try:
                    run_historical_backfill(
                        [group_code],
                        lambda _group: phase2_observations,
                        lambda _group: persisted_members,
                        lambda _group: phase2_actions,
                        index_repo,
                        constituent_repository=constituent_repo,
                        checkpoint_repository=checkpoint_repo,
                        historical_membership_ready=True,
                        total_return_ready=True,
                        algorithm_version="phase123-real-47-subset-test-v4",
                    )
                    raise RuntimeError(f"group {group_code}: resumed backfill unexpectedly passed the known data gap")
                except Exception as retry_exc:
                    if type(retry_exc) is not type(phase3_error) or str(retry_exc) != str(phase3_error):
                        raise RuntimeError(f"group {group_code}: resume failed differently: {retry_exc}") from retry_exc
                checkpoints_after = {
                    code: checkpoint_repo.latest(group_code, code)
                    for code in checkpoints_before
                }
                counts_after = {
                    code: connection.execute(
                        "SELECT COUNT(*) FROM sector_index_points WHERE index_code=?",
                        (f"sector:{group_code}:{code}",),
                    ).fetchone()[0]
                    for code in checkpoints_before
                }
                if any(
                    (checkpoints_after[code] or {}).get("checkpoint_date")
                    != (checkpoints_before[code] or {}).get("checkpoint_date")
                    for code in checkpoints_before
                ):
                    raise RuntimeError(f"group {group_code}: resume changed the last valid checkpoint")
                if counts_after != counts_before:
                    raise RuntimeError(
                        f"group {group_code}: resume changed committed point counts "
                        f"({counts_before} -> {counts_after})"
                    )
                checkpoint_dates = {
                    (item or {}).get("checkpoint_date")
                    for item in checkpoints_after.values()
                }
                if len(checkpoint_dates) != 1:
                    raise RuntimeError(
                        f"group {group_code}: four series checkpoints are not aligned after resume: "
                        f"{sorted(str(value) for value in checkpoint_dates)}"
                    )
                group_report["resume_after_gap_idempotent"] = True
                group_report["phase3_points_before_gap"] = counts_before
                group_report["phase3_points_after_resume"] = counts_after

            if phase1_error is None and phase3_error is None:
                comparison_issues = []
                for code in phase1_series:
                    comparison_issues.extend(compare_series(phase1_series[code], phase3_series[code], group_code, code))
                if comparison_issues:
                    report["integration_errors"].extend(comparison_issues)
                else:
                    group_report["four_series_compared"] = True

                first_counts = {
                    code: connection.execute(
                        "SELECT COUNT(*) FROM sector_index_points WHERE index_code=?",
                        (f"sector:{group_code}:{code}",),
                    ).fetchone()[0]
                    for code in phase3_series
                }
                second = run_historical_backfill(
                    [group_code],
                    lambda _group: phase2_observations,
                    lambda _group: persisted_members,
                    lambda _group: phase2_actions,
                    index_repo,
                    constituent_repository=constituent_repo,
                    checkpoint_repository=checkpoint_repo,
                    historical_membership_ready=True,
                    total_return_ready=True,
                    algorithm_version="phase123-real-47-subset-test-v4",
                )[group_code]
                second_counts = {
                    code: connection.execute(
                        "SELECT COUNT(*) FROM sector_index_points WHERE index_code=?",
                        (f"sector:{group_code}:{code}",),
                    ).fetchone()[0]
                    for code in second
                }
                group_report["idempotent_rerun"] = first_counts == second_counts and all(
                    len(second[code].points) == first_counts[code] for code in second
                )
                if not group_report["idempotent_rerun"]:
                    report["integration_errors"].append({
                        "group": group_code, "issue": "rerun_created_duplicate_or_missing_points",
                        "first_counts": first_counts, "second_counts": second_counts,
                    })
            elif phase1_error is None or phase3_error is None:
                report["integration_errors"].append({
                    "group": group_code,
                    "issue": "phase1_phase3_data_gap_behavior_mismatch",
                    "phase1_error": str(phase1_error) if phase1_error else None,
                    "phase3_error": str(phase3_error) if phase3_error else None,
                })
            else:
                # Compare the complete valid prefix before the first source gap.
                # This verifies Phase 1 and Phase 3 calculations on real multi-symbol
                # histories even when the full series must correctly fail closed.
                error_date = group_report["phase3_error_date"]
                prefix_observations = tuple(
                    row for row in phase2_observations if row.date < error_date
                )
                phase1_prefix = build_four_indices(
                    group_code, prefix_observations, persisted_members, phase2_actions
                )
                prefix_issues = []
                prefix_counts = {}
                for code in phase1_prefix:
                    phase3_prefix = index_repo.load_series(code, group_code=group_code)
                    if phase3_prefix is None:
                        prefix_issues.append({
                            "group": group_code, "series": code,
                            "issue": "phase3_prefix_series_missing",
                        })
                        continue
                    prefix_counts[code] = len(phase3_prefix.points)
                    prefix_issues.extend(
                        compare_series(phase1_prefix[code], phase3_prefix, group_code, code)
                    )
                if prefix_issues:
                    report["integration_errors"].extend(prefix_issues)
                else:
                    group_report["four_series_prefix_compared"] = True
                    group_report["phase1_phase3_prefix_points"] = prefix_counts
        except Exception as exc:
            group_report["error"] = f"{type(exc).__name__}: {exc}"
            report["integration_errors"].append({
                "group": group_code, "issue": "integrated_pipeline_exception",
                "error": group_report["error"],
            })
        finally:
            connection.close()

    report["successful_groups"] = sum(
        1 for value in report["group_results"].values()
        if value["phase1_full_engine"] == "passed"
        and value["phase2_persistence_and_adapter"] == "passed"
        and value["phase3_checkpointed_backfill"] == "passed"
        and value["four_series_compared"] and value["idempotent_rerun"]
    )
    report["prefix_compared_groups"] = sum(
        1 for value in report["group_results"].values()
        if value["four_series_prefix_compared"]
    )
    report["integration_verified_groups"] = (
        report["successful_groups"] + report["prefix_compared_groups"]
    )
    report["blocked_groups"] = sum(
        1 for value in report["group_results"].values()
        if value["phase1_full_engine"] != "passed"
    )
    eligible_groups = sum(
        1 for value in report["group_results"].values()
        if value["constituents"] > 0 and value["observations"] > 0
    )
    if report["integration_errors"] or structural_failures or integrity_errors:
        report["overall_integration"] = "FAIL"
    elif (
        eligible_groups > 0
        and report["successful_groups"] == eligible_groups
        and report["unmapped_file_count"] == 0
        and report["blocked_groups"] == 0
        and not report["workbook_metadata_group_conflicts"]
    ):
        report["overall_integration"] = "PASS"
    else:
        report["overall_integration"] = "PARTIAL_WITH_DATA_COVERAGE_LIMITATIONS"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "selected_files": len(files),
        "mapped_files": len(mapped),
        "unmapped_files": len(unmapped),
        "workbook_metadata_group_conflicts": len(report["workbook_metadata_group_conflicts"]),
        "groups_loaded": len(groups),
        "successful_groups": report["successful_groups"],
        "prefix_compared_groups": report["prefix_compared_groups"],
        "integration_verified_groups": report["integration_verified_groups"],
        "blocked_groups": report["blocked_groups"],
        "structural_failures": len(structural_failures),
        "file_integrity_errors": len(integrity_errors),
        "integration_errors": len(report["integration_errors"]),
        "overall_integration": report["overall_integration"],
    }, ensure_ascii=False, indent=2))
    if integrity_errors or structural_failures or report["integration_errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
