from __future__ import annotations

import argparse
from dataclasses import replace
import json
import os
import resource
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sector_index_service.adapters.workbook_dataset_adapter import load_workbook_dataset
from sector_index_service.engine.index_calculator import IndexCalculationError
from sector_index_service.api import calculate_sector_price_indices
from sector_index_service.repositories.index_repository import IndexRepository
from sector_index_service.repositories.constituent_repository import ConstituentRepository
from sector_index_service.read_api import SectorIndexReadService
from sector_index_service.analytics import SectorIndexAnalyticsService


def peak_rss_bytes() -> int:
    # Linux reports KiB; macOS reports bytes. CI runs on Linux.
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value * 1024)


def main() -> int:
    parser = argparse.ArgumentParser(description="Full designated TSETMC workbook scale validation (all 249 source workbooks plus 5x synthetic engine load)")
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--sector-reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scale-factor", type=float, default=5.0)
    args = parser.parse_args()

    started = time.perf_counter()
    files = sorted(
        p for p in args.dataset_root.glob("*.xlsx")
        if p.name != "instrument_classification.xlsx" and not p.name.startswith("~$")
    )
    if not files:
        raise RuntimeError("no instrument workbooks found")
    dataset_bytes = sum(p.stat().st_size for p in files)

    load_started = time.perf_counter()
    groups = load_workbook_dataset(args.dataset_root, args.sector_reference)
    load_seconds = time.perf_counter() - load_started
    peak_after_load = peak_rss_bytes()

    api_connection = sqlite3.connect(":memory:")
    api_connection.row_factory = sqlite3.Row
    api_repository = IndexRepository(api_connection)
    api_repository.initialize()
    # The read API's constituents endpoint depends on the Phase 4 membership/weight schema.
    # Initialize it explicitly in this isolated API fixture database.
    ConstituentRepository(api_connection).initialize()
    api_ready_groups = []

    report = {
        "dataset_repository": "ITMAhDIK/tsetmc-affinity-test-data",
        "dataset_commit": os.environ.get("DATASET_COMMIT", "un-pinned"),
        "workbook_count": len(files),
        "workbook_bytes": dataset_bytes,
        "group_count_loaded": len(groups),
        "load_seconds": round(load_seconds, 3),
        "peak_rss_bytes_after_load": peak_after_load,
        "groups": {},
        "synthetic_scale_test": {
            "factor": args.scale_factor,
            "eligible_groups": 0,
            "passed_groups": 0,
            "failed_groups": [],
            "elapsed_seconds": 0.0,
            "peak_rss_bytes": None,
            "note": "Each usable real group is expanded in-memory with distinct synthetic instrument IDs; this validates price-return engine scale only, not dividend/total-return readiness.",
        },
        "unexpected_errors": [],
        "scale_projection": {
            "factor": args.scale_factor,
            "projected_workbook_count": round(len(files) * args.scale_factor),
            "projected_input_bytes": round(dataset_bytes * args.scale_factor),
            "projected_load_seconds_linear": round(load_seconds * args.scale_factor, 3),
            "projected_peak_rss_bytes_linear": round(peak_after_load * args.scale_factor),
            "note": "Linear projection is a planning estimate, not a substitute for a 5x physical load test; memory may scale non-linearly.",
        },
    }

    total_observations = 0
    successful_groups = 0
    blocked_groups = 0
    for code, inputs in sorted(groups.items()):
        group = {
            "constituent_count": len(inputs.constituents),
            "observation_count": len(inputs.observations),
            "corporate_action_count": len(inputs.actions),
            "warnings_count": len(inputs.warnings),
            "membership_basis": inputs.membership_basis,
            "historical_membership_ready": inputs.historical_membership_ready,
            "total_return_ready": inputs.total_return_ready,
        }
        total_observations += len(inputs.observations)
        if not inputs.constituents or not inputs.observations:
            group["calculation_status"] = "blocked_no_common_base"
            blocked_groups += 1
        else:
            baseline_success = False
            try:
                series = calculate_sector_price_indices(code, inputs.observations, inputs.constituents, inputs.actions)
                expected = {"sector_cap_price", "sector_equal_price"}
                if set(series) != expected:
                    raise RuntimeError(f"group {code}: expected two price-return series, got {sorted(series)}")
                group["calculation_status"] = "passed_price_only_provisional"
                group["series_point_counts"] = {key: len(value.points) for key, value in series.items()}
                successful_groups += 1
                baseline_success = True
                # The adapter currently has no certified effective-dated group
                # membership or complete cash-dividend-per-share history. Persist
                # only price-return previews into this isolated browser-test DB;
                # never publish provisional total-return history as if dividends
                # were zero, and never label current membership as historical.
                api_repository.save_series(series["sector_cap_price"])
                api_repository.save_series(series["sector_equal_price"])
                api_ready_groups.append(code)

                # Run the calculation engine on a real-input workload expanded
                # by the requested factor; this is a physical synthetic load test.
                factor = max(1, int(args.scale_factor))
                scaled_members = []
                scaled_observations = []
                scaled_actions = []
                for replica in range(factor):
                    suffix = f"__scale_{replica}"
                    scaled_members.extend(replace(item, instrument_id=f"{item.instrument_id}{suffix}")
                                          for item in inputs.constituents)
                    scaled_observations.extend(replace(item, instrument_id=f"{item.instrument_id}{suffix}")
                                               for item in inputs.observations)
                    scaled_actions.extend(replace(item, instrument_id=f"{item.instrument_id}{suffix}")
                                          for item in inputs.actions)
                scale_started = time.perf_counter()
                scaled_series = calculate_sector_price_indices(code, scaled_observations, scaled_members, scaled_actions)
                scale_elapsed = time.perf_counter() - scale_started
                if set(scaled_series) != expected:
                    raise RuntimeError(f"group {code}: scaled run did not return both price-return series")
                report["synthetic_scale_test"]["eligible_groups"] += 1
                report["synthetic_scale_test"]["passed_groups"] += 1
                report["synthetic_scale_test"]["elapsed_seconds"] += scale_elapsed
                group["scaled_constituent_count"] = len(scaled_members)
                group["scaled_observation_count"] = len(scaled_observations)
                group["scaled_series_point_counts"] = {
                    key: len(value.points) for key, value in scaled_series.items()
                }
                group["scaled_calculation_seconds"] = round(scale_elapsed, 3)
            except IndexCalculationError as exc:
                if baseline_success:
                    report["synthetic_scale_test"]["failed_groups"].append({
                        "group_code": code, "error_type": type(exc).__name__, "message": str(exc),
                    })
                group["calculation_status"] = "blocked_data_quality"
                group["data_quality_error"] = str(exc)
                blocked_groups += 1
            except Exception as exc:
                if baseline_success:
                    report["synthetic_scale_test"]["failed_groups"].append({
                        "group_code": code, "error_type": type(exc).__name__, "message": str(exc),
                    })
                report["unexpected_errors"].append({
                    "group_code": code, "error_type": type(exc).__name__, "message": str(exc),
                })
                group["calculation_status"] = "unexpected_error"
        report["groups"][code] = group

    report.update({
        "total_observations_loaded": total_observations,
        "groups_with_price_series_calculated": successful_groups,
        "groups_total_return_blocked_by_missing_dividend_history": len(groups),
        "groups_blocked_by_source_data": blocked_groups,
        "peak_rss_bytes_after_calculation": peak_rss_bytes(),
        "synthetic_scale_test": {
            **report["synthetic_scale_test"],
            "elapsed_seconds": round(report["synthetic_scale_test"]["elapsed_seconds"], 3),
            "peak_rss_bytes": peak_rss_bytes(),
        },
        "elapsed_seconds": round(time.perf_counter() - started, 3),
    })
    # Export an API payload generated from the same real workbook-derived
    # index calculations. The browser test consumes this artifact, not invented
    # display values or a hard-coded mock response.
    read_service = SectorIndexReadService(api_connection)
    analytics_service = SectorIndexAnalyticsService(api_connection)
    browser_fixture = {
        "source_dataset_commit": report["dataset_commit"],
        "test_only": True,
        "membership_basis": (
            "current_sector_metadata_or_reference_snapshot"
            if any("metadata" in inputs.membership_basis for inputs in groups.values())
            else "current_sector_reference_snapshot"
        ),
        "historical_membership_ready": False,
        "total_return_ready": False,
        "total_return_block_reason": "complete independently verified cash-dividend-per-share history is not available in the workbook contract",
        "successful_group_codes": api_ready_groups,
        "list": read_service.list_indices({"status": "active"}),
        "rankings": read_service.rankings({"index_type": "sector_cap_price"}),
        "analytics": analytics_service.dashboard({"index_type": "sector_cap_price", "window": "20"}),
        "analytics_total": analytics_service.dashboard({"index_type": "sector_cap_total_return", "window": "20"}),
        "histories": {
            code: read_service.history(code, {"index_type": "sector_cap_price", "limit": "5000"})
            for code in api_ready_groups
        },
        "equal_histories": {
            code: read_service.history(code, {"index_type": "sector_equal_price", "limit": "5000"})
            for code in api_ready_groups
        },
        "details": {code: read_service.detail(code) for code in api_ready_groups},
        "constituents": {
            code: read_service.constituents(code, {"index_type": "sector_cap_price"})
            for code in api_ready_groups
        },
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fixture_path = args.output.with_name("sector_index_browser_fixture.json")
    fixture_path.write_text(json.dumps(browser_fixture, ensure_ascii=False, default=str), encoding="utf-8")
    report["browser_fixture"] = {
        "path": str(fixture_path),
        "index_rows": browser_fixture["list"]["total"],
        "groups_with_real_calculated_data": len(api_ready_groups),
        "source": "full designated workbook dataset -> sector index engine -> provisional price-only SQLite read model -> read API",
    }
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    api_connection.close()
    print(json.dumps({k: report[k] for k in (
        "workbook_count", "workbook_bytes", "group_count_loaded", "total_observations_loaded",
        "groups_with_price_series_calculated", "groups_blocked_by_source_data",
        "groups_total_return_blocked_by_missing_dividend_history",
        "load_seconds", "elapsed_seconds", "peak_rss_bytes_after_calculation",
        "synthetic_scale_test", "scale_projection",
    )}, ensure_ascii=False, indent=2))
    if report["unexpected_errors"]:
        print(json.dumps(report["unexpected_errors"], ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
