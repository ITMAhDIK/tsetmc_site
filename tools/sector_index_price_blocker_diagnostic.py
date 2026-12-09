from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path
from typing import Any
import sys

from openpyxl import load_workbook

# Running this file as `python tools/...py` sets sys.path[0] to tools/.
# Add the repository root so the sector_index_service package is importable
# both in GitHub Actions and in direct local invocations.
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from sector_index_service.adapters.workbook_dataset_adapter import (
    _align_shares_asof, _iso, _jalali_to_iso, _metadata,
    _positive, _read_official_price_history, _read_price_history, _read_share_history, _sheet_headers,
)

EXPECTED_GROUPS = {"27", "29", "31", "34", "44", "54", "56", "66", "70"}
STOP_RE = re.compile(
    r"stale-price limit\s*\(3 sessions\)\s*exceeded for\s+([0-9]+)\s+on\s+([0-9]{4}-[0-9]{2}-[0-9]{2})",
    re.IGNORECASE,
)


def _dict_rows(ws):
    headers, indexes = _sheet_headers(ws)
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not any(value is not None and value != "" for value in row):
            continue
        yield {name: row[index] if index < len(row) else None for name, index in indexes.items()}


def _git_blob_sha(path: Path) -> str:
    size = path.stat().st_size
    digest = hashlib.sha1()
    digest.update(f"blob {size}\0".encode("ascii"))
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def summarize_price_rows(rows: list[dict[str, Any]], stop_date: str) -> dict[str, Any]:
    daily_values: dict[str, Counter] = defaultdict(Counter)
    raw_positive_dates = []
    invalid_price_dates: set[str] = set()
    price_date_mismatch_dates: set[str] = set()
    jalali_gregorian_mismatch_dates: set[str] = set()
    price_fields, endpoints = Counter(), Counter()
    exchange_flags, entry_statuses, change_statuses = Counter(), Counter(), Counter()
    raw_price_rows = positive_rows = invalid_rows = missing_prices = 0
    missing_gregorian = bad_gregorian = missing_price_date = bad_price_date = 0
    price_date_mismatches = jalali_gregorian_mismatches = jalali_uncheckable = 0
    positive_rows_after_stop = 0
    stop = date.fromisoformat(stop_date)

    for row in rows:
        raw_price = row.get("price")
        if raw_price is None or str(raw_price).strip() == "":
            missing_prices += 1
            continue
        raw_price_rows += 1
        price = _positive(raw_price)
        if price is None:
            invalid_rows += 1
            invalid_day = _iso(row.get("date_gregorian"))
            if invalid_day is not None:
                invalid_price_dates.add(invalid_day)
            continue
        positive_rows += 1
        for field, counter in (
            ("price_field", price_fields), ("source_endpoint", endpoints),
            ("is_exchange_day", exchange_flags), ("entry_status", entry_statuses),
            ("change_calculation_status", change_statuses),
        ):
            if row.get(field) is not None:
                counter[str(row[field]).strip() or "<blank>"] += 1

        raw_day, raw_price_day = row.get("date_gregorian"), row.get("price_date")
        day, price_day = _iso(raw_day), _iso(raw_price_day)
        if raw_day is None or str(raw_day).strip() == "":
            missing_gregorian += 1
        elif day is None:
            bad_gregorian += 1
        if raw_price_day is None or str(raw_price_day).strip() == "":
            missing_price_date += 1
        elif price_day is None:
            bad_price_date += 1

        jalali_day = _jalali_to_iso(row.get("date"))
        if day is not None and jalali_day is not None:
            if day != jalali_day:
                jalali_gregorian_mismatches += 1
                jalali_gregorian_mismatch_dates.add(day)
        elif row.get("date") not in (None, "") or raw_day not in (None, ""):
            jalali_uncheckable += 1

        if day is not None:
            raw_positive_dates.append(day)
            if date.fromisoformat(day) > stop:
                positive_rows_after_stop += 1
        if day is None or price_day is None:
            continue
        if day != price_day:
            price_date_mismatches += 1
            price_date_mismatch_dates.add(day)
            continue
        daily_values[day][round(price, 8)] += 1

    accepted = {
        day: next(iter(values))
        for day, values in daily_values.items()
        if len(values) == 1
    }
    conflict_days = sorted(day for day, values in daily_values.items() if len(values) > 1)
    duplicate_rows = sum(max(0, count - 1) for values in daily_values.values() for count in values.values())
    conflict_rows = sum(sum(daily_values[day].values()) for day in conflict_days)
    accepted_rows_by_day = {day: sum(daily_values[day].values()) for day in accepted}
    return {
        "holdings_history_rows": len(rows),
        "raw_rows_with_nonempty_price": raw_price_rows,
        "positive_numeric_price_rows": positive_rows,
        "invalid_or_nonpositive_nonempty_price_rows": invalid_rows,
        "rows_with_missing_price": missing_prices,
        "rows_with_missing_date_gregorian": missing_gregorian,
        "date_gregorian_parse_error_rows": bad_gregorian,
        "rows_with_missing_price_date": missing_price_date,
        "price_date_parse_error_rows": bad_price_date,
        "positive_price_rows_with_price_date_mismatch": price_date_mismatches,
        "price_date_mismatch_dates": sorted(price_date_mismatch_dates),
        "invalid_price_dates": sorted(invalid_price_dates),
        "jalali_vs_gregorian_date_mismatch_rows": jalali_gregorian_mismatches,
        "jalali_vs_gregorian_mismatch_dates": sorted(jalali_gregorian_mismatch_dates),
        "date_crosscheck_uncheckable_rows": jalali_uncheckable,
        "duplicate_same_day_same_value_rows_removed": duplicate_rows,
        "conflicting_same_day_dates": conflict_days,
        "rows_on_conflicting_same_day_dates": conflict_rows,
        "raw_positive_rows_after_reported_stop": positive_rows_after_stop,
        "earliest_positive_price_date": min(raw_positive_dates) if raw_positive_dates else None,
        "latest_positive_price_date": max(raw_positive_dates) if raw_positive_dates else None,
        "earliest_valid_accepted_price_date": min(accepted) if accepted else None,
        "latest_valid_accepted_price_date": max(accepted) if accepted else None,
        "accepted_price_observation_count": len(accepted),
        "accepted_rows_per_date_sample": dict(list(sorted(accepted_rows_by_day.items()))[-10:]),
        "positive_price_rows_by_price_field": dict(price_fields),
        "positive_price_rows_by_source_endpoint": dict(endpoints),
        "positive_price_rows_by_is_exchange_day_flag": dict(exchange_flags),
        "positive_price_rows_by_entry_status": dict(entry_statuses),
        "positive_price_rows_by_change_calculation_status": dict(change_statuses),
        "positive_price_dates_after_stop": [day for day in sorted(accepted) if day > stop_date][:30],
        "_accepted_prices": accepted,
    }


def summarize_official_prices_sheet(ws, stop_date: str) -> dict[str, Any]:
    """Inspect the provider's dedicated raw daily-price export, if this workbook has it."""
    if ws is None:
        return {
            "present": False,
            "status": "missing_sheet",
            "accepted_price_observation_count": 0,
            "earliest_valid_price_date": None,
            "latest_valid_price_date": None,
            "accepted_price_on_reported_stop": None,
            "accepted_price_dates_after_stop": [],
            "rows_with_valid_close": 0,
            "duplicate_same_value_rows": 0,
            "conflicting_same_day_dates": [],
            "invalid_or_nonpositive_close_rows": 0,
            "date_parse_error_rows": 0,
            "data_status_counts": {},
            "price_basis_counts": {},
            "is_trading_day_counts": {},
            "source_endpoint_counts": {},
            "local_rows": [],
            "_accepted_prices": {},
        }
    headers, indexes = _sheet_headers(ws)
    required = {"date_gregorian", "p_closing"}
    missing = sorted(required - set(indexes))
    if missing:
        return {
            "present": True,
            "status": "missing_required_columns",
            "missing_columns": missing,
            "accepted_price_observation_count": 0,
            "earliest_valid_price_date": None,
            "latest_valid_price_date": None,
            "accepted_price_on_reported_stop": None,
            "accepted_price_dates_after_stop": [],
            "rows_with_valid_close": 0,
            "duplicate_same_value_rows": 0,
            "conflicting_same_day_dates": [],
            "invalid_or_nonpositive_close_rows": 0,
            "date_parse_error_rows": 0,
            "data_status_counts": {},
            "price_basis_counts": {},
            "is_trading_day_counts": {},
            "source_endpoint_counts": {},
            "local_rows": [],
            "_accepted_prices": {},
        }
    max_column = max(indexes[name] for name in required |
                     {x for x in ("data_status", "price_basis", "is_trading_day", "source_endpoint")
                      if x in indexes}) + 1
    daily: dict[str, Counter] = defaultdict(Counter)
    invalid = date_errors = valid_rows = 0
    data_status, price_basis, trading_flags, endpoints = Counter(), Counter(), Counter(), Counter()
    local_rows = []
    metadata_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
    target = date.fromisoformat(stop_date)
    radius_start = target.fromordinal(max(1, target.toordinal() - 4))
    radius_end = target.fromordinal(target.toordinal() + 4)
    for row in ws.iter_rows(min_row=2, max_col=max_column, values_only=True):
        if not any(value is not None and value != "" for value in row):
            continue
        raw_day = row[indexes["date_gregorian"]]
        day = _iso(raw_day)
        if day is None:
            date_errors += 1
            continue
        raw_close = row[indexes["p_closing"]]
        close = _positive(raw_close)
        if close is None:
            if raw_close not in (None, ""):
                invalid += 1
            continue
        valid_rows += 1
        daily[day][round(close, 8)] += 1
        for field, counter in (
            ("data_status", data_status), ("price_basis", price_basis),
            ("is_trading_day", trading_flags), ("source_endpoint", endpoints)
        ):
            if field in indexes:
                value = row[indexes[field]]
                if value is not None:
                    counter[str(value).strip() or "<blank>"] += 1
        current = date.fromisoformat(day)
        row_meta = {
            "data_status": row[indexes["data_status"]] if "data_status" in indexes else None,
            "price_basis": row[indexes["price_basis"]] if "price_basis" in indexes else None,
            "is_trading_day": row[indexes["is_trading_day"]] if "is_trading_day" in indexes else None,
            "source_endpoint": row[indexes["source_endpoint"]] if "source_endpoint" in indexes else None,
        }
        metadata_by_date[day].append(row_meta)
        if radius_start <= current <= radius_end:
            local_rows.append({"date": day, "p_closing": close, **row_meta})
    accepted = {day: next(iter(values)) for day, values in daily.items() if len(values) == 1}
    conflicts = sorted(day for day, values in daily.items() if len(values) > 1)
    duplicates = sum(max(0, count - 1) for values in daily.values() for count in values.values())
    daily_metadata = {}
    for day, metas in metadata_by_date.items():
        unique = {json.dumps(meta, sort_keys=True, ensure_ascii=False, default=str) for meta in metas}
        daily_metadata[day] = metas[0] if len(unique) == 1 else {
            "status": "conflicting_metadata", "rows": len(metas)
        }
    return {
        "present": True,
        "status": "parsed" if not missing else "missing_required_columns",
        "columns": headers,
        "rows_with_valid_close": valid_rows,
        "invalid_or_nonpositive_close_rows": invalid,
        "date_parse_error_rows": date_errors,
        "duplicate_same_value_rows": duplicates,
        "conflicting_same_day_dates": conflicts,
        "accepted_price_observation_count": len(accepted),
        "earliest_valid_price_date": min(accepted) if accepted else None,
        "latest_valid_price_date": max(accepted) if accepted else None,
        "accepted_price_on_reported_stop": accepted.get(stop_date),
        "accepted_price_metadata_on_reported_stop": daily_metadata.get(stop_date),
        "accepted_price_dates_after_stop": [x for x in sorted(accepted) if x > stop_date][:30],
        "daily_metadata": daily_metadata,
        "data_status_counts": dict(data_status),
        "price_basis_counts": dict(price_basis),
        "is_trading_day_counts": dict(trading_flags),
        "source_endpoint_counts": dict(endpoints),
        "local_rows": sorted(local_rows, key=lambda x: x["date"]),
        "_accepted_prices": accepted,
    }


def _data_gap_summary(ws, stop_date: str) -> dict[str, Any]:
    all_rows = list(_dict_rows(ws)) if ws is not None else []
    matches = []
    for row in all_rows:
        field = str(row.get("field") or "").strip().lower()
        reason = str(row.get("reason") or "").strip().lower()
        if "price" not in field and "no_price_record_for_date" not in reason:
            continue
        start = _jalali_to_iso(row.get("date_from")) or _iso(row.get("date_from"))
        end = _jalali_to_iso(row.get("date_to")) or _iso(row.get("date_to"))
        covers = bool(start and end and start <= stop_date <= end)
        matches.append({
            "date_from": start, "date_to": end, "field": row.get("field"),
            "reason": row.get("reason"), "data_available": row.get("data_available"),
            "attempted_resolution": row.get("attempted_resolution"),
            "endpoint": row.get("endpoint"), "covers_reported_stop_date": covers,
        })
    explicit = [
        row for row in matches
        if str(row.get("reason") or "").strip().lower() == "no_price_record_for_date"
    ]
    return {
        "data_gaps_total_rows": len(all_rows),
        "price_related_gap_rows": len(matches),
        "explicit_no_price_record_rows": len(explicit),
        "price_gap_rows_covering_reported_stop_date": [x for x in matches if x["covers_reported_stop_date"]],
        "price_gap_rows_sample": matches[:25],
    }


def _max_missing_run(calendar: list[str], missing: set[str]) -> int:
    current = best = 0
    for day in calendar:
        current = current + 1 if day in missing else 0
        best = max(best, current)
    return best


def _reported_blockers(report: dict[str, Any]) -> dict[str, dict[str, Any]]:
    blockers = {}
    for group_code, group in report.get("group_results", {}).items():
        message = str(group.get("phase1_data_gap") or "")
        match = STOP_RE.search(message)
        if not match:
            continue
        instrument_id, stop_date = match.groups()
        blockers[group_code] = {
            "group_code": group_code, "ins_code": instrument_id,
            "reported_stop_date": stop_date, "phase1_data_gap": message,
            "phase3_error_source": group.get("phase3_error_source"),
            "phase3_error_date": group.get("phase3_error_date"),
            "phase3_error_symbol": group.get("phase3_error_symbol"),
        }
    return blockers


def diagnose(dataset_root: Path, manifest_path: Path, phase0_manifest_path: Path,
             sector_reference_path: Path, integration_report_path: Path) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    phase0_entries = {}
    for line in phase0_manifest_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            name, size = line.split("\t", 1)
            phase0_entries[name] = int(size)
    files = manifest.get("files", [])
    if manifest.get("dataset_repository") != "ITMAhDIK/tsetmc-affinity-test-data":
        raise RuntimeError("unexpected dataset repository")
    if len(files) != 47 or len({x["filename"] for x in files}) != 47:
        raise RuntimeError("JSON manifest must contain exactly 47 unique files")
    if len(phase0_entries) != 47 or phase0_entries != {
        x["filename"]: int(x["size_bytes"]) for x in files
    }:
        raise RuntimeError("the two 47-file manifests differ by filename or size")
    if manifest.get("dataset_commit") != "679ecac29ecf182da00c64c2400ef84664947ab2":
        raise RuntimeError("unexpected pinned dataset commit")
    if any("7938050719939504" in x["filename"] for x in files):
        raise RuntimeError("the appended 48th workbook is not permitted")

    integration = json.loads(integration_report_path.read_text(encoding="utf-8"))
    blockers = _reported_blockers(integration)
    if set(blockers) != EXPECTED_GROUPS:
        raise RuntimeError(f"expected groups {sorted(EXPECTED_GROUPS)}, got {sorted(blockers)}")

    reference = json.loads(sector_reference_path.read_text(encoding="utf-8")).get("instruments", {})
    reference_by_id = {
        str(row.get("ins_code") or key): row
        for key, row in reference.items() if isinstance(row, dict)
    }
    manifest_by_id = {str(x["ins_code"]): x for x in files}
    # Parse only the nine blocked instruments with the exact price/share helpers
    # used by WorkbookDatasetAdapter. Do not load every constituent of the nine
    # groups merely to fabricate a group calendar from a sparse sample; the
    # authoritative exchange calendar is not present in these workbooks.
    results = []

    for group_code in sorted(EXPECTED_GROUPS, key=int):
        blocker = blockers[group_code]
        instrument_id, stop_date = blocker["ins_code"], blocker["reported_stop_date"]
        if instrument_id not in manifest_by_id:
            raise RuntimeError(f"instrument {instrument_id} is outside the authorized manifest")
        item = manifest_by_id[instrument_id]
        path = dataset_root / item["filename"]
        if not path.is_file() or path.stat().st_size != int(item["size_bytes"]):
            raise RuntimeError(f"missing or size-mismatched workbook: {item['filename']}")
        blob_sha = _git_blob_sha(path)
        if blob_sha != item["blob_sha"]:
            raise RuntimeError(f"Git blob SHA mismatch: {item['filename']}")

        wb = load_workbook(path, read_only=True, data_only=True)
        warnings = []
        try:
            metadata = _metadata(wb)
            if str(metadata.get("ins_code") or instrument_id) != instrument_id:
                raise RuntimeError(f"metadata ins_code mismatch in {item['filename']}")
            workbook_sheet_names = list(wb.sheetnames)
            holdings = list(_dict_rows(wb["holdings_history"]))
            price_summary = summarize_price_rows(holdings, stop_date)
            accepted_prices = price_summary.pop("_accepted_prices")
            official_price_summary = summarize_official_prices_sheet(
                wb["prices"] if "prices" in wb.sheetnames else None, stop_date
            )
            official_prices = official_price_summary.pop("_accepted_prices")
            shares, share_conflicts = _read_share_history(wb["company_history"], warnings, instrument_id)
            shares_asof = _align_shares_asof(accepted_prices, shares, share_conflicts)
            reported_stop_share_asof = _align_shares_asof(
                {stop_date: 1.0}, shares, share_conflicts
            ).get(stop_date)
            without_asof = sorted(set(accepted_prices) - set(shares_asof))
            official_prices_asof = _align_shares_asof(official_prices, shares, share_conflicts)
            official_price_without_shares = sorted(set(official_prices) - set(official_prices_asof))
            gaps = _data_gap_summary(wb["data_gaps"] if "data_gaps" in wb.sheetnames else None, stop_date)
            if "prices" in wb.sheetnames:
                adapter_prices = _read_official_price_history(
                    wb["prices"], warnings, instrument_id
                )
                adapter_price_source = "prices.p_closing"
            else:
                adapter_prices = _read_price_history(
                    wb["holdings_history"], warnings, instrument_id
                )
                adapter_price_source = "holdings_history.price"
            adapter_shares_asof = _align_shares_asof(
                adapter_prices, shares, share_conflicts
            )
            adapter_dates = sorted(set(adapter_prices) & set(adapter_shares_asof))
            adapter_has_stop = stop_date in adapter_dates
            adapter_close_at_stop = adapter_prices.get(stop_date) if adapter_has_stop else None
            local_days = sorted({
                day for day in adapter_dates
                if abs((date.fromisoformat(day) - date.fromisoformat(stop_date)).days) <= 14
            })
            sequence = [
                {
                    "date": day,
                    "adapter_state": "fresh_accepted_price",
                    "close": adapter_prices[day],
                    "source_gap_verified": False,
                }
                for day in local_days
            ]
        finally:
            wb.close()

        ref = reference_by_id.get(instrument_id, {})
        fresh_dates = adapter_dates
        carried_dates = []
        
        explicit_at_stop = any(
            str(x.get("reason") or "").strip().lower() == "no_price_record_for_date"
            for x in gaps["price_gap_rows_covering_reported_stop_date"]
        )
        price_at_stop = accepted_prices.get(stop_date)
        share_at_stop = shares_asof.get(stop_date)
        official_price_at_stop = official_prices.get(stop_date)
        official_share_at_stop = official_prices_asof.get(stop_date)
        official_meta_at_stop = official_price_summary.get("daily_metadata", {}).get(stop_date) or {}
        official_status_at_stop = str(official_meta_at_stop.get("data_status") or "").strip().lower()
        official_trading_flag = str(official_meta_at_stop.get("is_trading_day") or "").strip().lower() in {"1", "true", "yes"}
        official_fresh_trade_at_stop = official_status_at_stop == "observed" or official_trading_flag
        if (official_price_at_stop is not None and official_share_at_stop is not None
                and not adapter_has_stop and official_fresh_trade_at_stop):
            root = "dedicated_prices_sheet_ignored_by_adapter"
            stage = "workbook_sheet_selection"
            defect = True
            action = "The dedicated prices sheet has an observed trading-day close and an as-of share count on the blocked date, but the adapter omits it. Add a focused real-workbook regression and consume the prices contract."
        elif (official_price_at_stop is not None and official_fresh_trade_at_stop
                and official_share_at_stop is None):
            root = "point_in_time_share_count_unavailable"
            stage = "historical_share_reconciliation"
            defect = False
            action = "An official daily close exists on the blocked date, but the selected workbook has no unambiguous as-of issued-share observation. Keep the price and share blockers separate."
        elif (official_price_at_stop is not None and not adapter_has_stop
                and not official_fresh_trade_at_stop):
            root = "no_trade_reference_requires_explicit_methodology"
            stage = "price_eligibility_policy"
            defect = False
            action = "The prices sheet has a no-trade reference value, not a recorded traded close. Apply only an explicitly approved no-trade/reference-price policy; do not silently treat it as a fresh traded observation."
        elif price_at_stop is not None and share_at_stop is None:
            root = "point_in_time_share_count_unavailable"
            stage = "historical_share_reconciliation"
            defect = False
            action = "Resolve dated issued-share evidence; this is not a price-parser failure."
        elif price_at_stop is not None and share_at_stop is not None and not adapter_has_stop:
            root = "adapter_dropped_valid_price_and_share_observation"
            stage = "adapter_output_construction"
            defect = True
            action = "Add a focused regression for this raw row and correct the adapter if it meets the documented contract."
        elif price_at_stop is None and stop_date in price_summary["conflicting_same_day_dates"]:
            root = "conflicting_same_day_price_values"
            stage = "same_day_deduplication"
            defect = False
            action = "Keep conflicting same-day prices rejected; obtain authoritative resolution for the exact conflict."
        elif price_at_stop is None and stop_date in price_summary["price_date_mismatch_dates"]:
            root = "price_date_does_not_match_gregorian_observation_date"
            stage = "price_date_alignment"
            defect = False
            action = "Verify source date semantics before changing normalization; do not promote a mismatched-date value to a fresh close."
        elif price_at_stop is None and stop_date in price_summary["jalali_vs_gregorian_mismatch_dates"]:
            root = "jalali_gregorian_date_mismatch"
            stage = "date_normalization"
            defect = False
            action = "Resolve the source date inconsistency from authoritative evidence; do not choose one calendar value arbitrarily."
        elif price_at_stop is None and stop_date in price_summary["invalid_price_dates"]:
            root = "invalid_or_nonpositive_price_value"
            stage = "price_numeric_validation"
            defect = False
            action = "Keep the invalid close rejected; correct only if the exact source cell proves a parser defect."
        elif price_at_stop is None and explicit_at_stop:
            root = "explicit_source_price_gap"
            stage = "source_price_observation"
            defect = False
            action = "The workbook explicitly records no price on this date; obtain an authoritative daily price or retain the block."
        elif price_at_stop is None:
            root = "no_same_day_source_price_observation_at_stop"
            stage = "source_price_observation"
            defect = False
            action = "Acquire a verified daily close for the missing group observation date; do not fabricate or extend stale carry."
        else:
            root = "requires_manual_reconciliation"
            stage = "not_isolated"
            defect = False
            action = "Inspect the source contract and adapter output before changing calculation behavior."

        after = [day for day in accepted_prices if day > stop_date]
        results.append({
            "group_code": group_code, "group_name": ref.get("lSecVal"),
            "ins_code": instrument_id, "symbol": metadata.get("symbol"),
            "workbook": item["filename"], "workbook_bytes": path.stat().st_size,
            "workbook_git_blob_sha": blob_sha, "reported_stop_date": stop_date,
            "phase1_data_gap": blocker["phase1_data_gap"],
            "phase3_error_source": blocker["phase3_error_source"],
            "phase3_error_date": blocker["phase3_error_date"],
            "phase3_error_symbol": blocker["phase3_error_symbol"],
            "current_group_mapping_source": ref.get("mapping_source"),
            "current_group_identity_verified": ref.get("identity_verified"),
            "historical_group_membership_verified": False,
            "metadata_ins_code": metadata.get("ins_code"),
            "metadata_source": metadata.get("source"),
            "metadata_retrieved_at": metadata.get("retrieved_at"),
            "workbook_sheet_names": workbook_sheet_names,
            "price_field_selection": adapter_price_source,
            "price_row_audit": price_summary,
            "official_prices_sheet_audit": {
                **official_price_summary,
                "accepted_price_dates_without_asof_shares": len(official_price_without_shares),
                "accepted_price_dates_without_asof_shares_sample": official_price_without_shares[:30],
                "official_price_and_asof_shares_on_stop": bool(
                    official_price_at_stop is not None and official_share_at_stop is not None
                ),
                "holdings_vs_prices_sheet_overlap_dates": len(set(accepted_prices) & set(official_prices)),
                "holdings_vs_prices_sheet_value_mismatch_dates": [
                    day for day in sorted(set(accepted_prices) & set(official_prices))
                    if accepted_prices[day] != official_prices[day]
                ][:30],
            },
            "share_input_status": {
                "company_history_dates_with_valid_shares": len(shares),
                "conflicting_share_dates": sorted(share_conflicts),
                "valid_price_dates_with_asof_shares": len(shares_asof),
                "valid_price_dates_without_asof_shares": len(without_asof),
                "price_dates_without_asof_shares_sample": without_asof[:30],
                "latest_share_observation_date": max(shares) if shares else None,
                "direct_share_observation_on_reported_stop": shares.get(stop_date),
                "asof_share_observation_for_reported_stop": reported_stop_share_asof,
            },
            "data_gaps_evidence": gaps,
            "adapter_reconciliation": {
                "adapter_price_source": adapter_price_source,
                "accepted_price_on_reported_stop": price_at_stop,
                "adapter_price_on_reported_stop": adapter_close_at_stop,
                "adapter_has_observation_on_reported_stop": adapter_has_stop,
                "adapter_fresh_price_dates_count": len(fresh_dates),
                "adapter_carried_stale_dates_count": len(carried_dates),
                "fresh_accepted_prices_after_stop": [x for x in fresh_dates if x > stop_date][:30],
                "raw_accepted_price_dates_after_stop": after[:30],
                "group_observation_union_calendar_count": None,
                "missing_dates_on_group_observation_union": None,
                "maximum_consecutive_missing_dates_on_group_observation_union": None,
                "missing_dates_sample": [],
                "local_instrument_observations_within_14_calendar_days": sequence,
                "calendar_warning": "No authoritative exchange calendar is included in the exact-47 workbook sample. This diagnostic does not infer missing sessions, holidays, suspensions or no-trade states from absent rows."
            },
            "first_failure_stage": stage,
            "root_cause_category": root,
            "is_code_defect": defect,
            "confirmed_source_price_gap_on_stop": bool(explicit_at_stop and price_at_stop is None),
            "accepted_prices_exist_after_reported_stop": bool(after),
            "first_accepted_price_after_reported_stop": min(after) if after else None,
            "recommended_action": action,
            "diagnostic_warnings": warnings,
        })

    return {
        "dataset_repository": manifest["dataset_repository"],
        "dataset_commit": manifest["dataset_commit"],
        "authorized_file_count": len(files),
        "phase0_manifest_count": len(phase0_entries),
        "manifests_identical_by_filename_and_size": True,
        "previously_appended_48th_workbook_excluded": True,
        "diagnostic_scope": "Only nine blocked instruments are reported; adapter data are loaded from the exact 47 selected workbooks.",
        "phase0_workbook_audit": "Structural validation only; not a price-history completeness audit.",
        "phase123_result": integration.get("overall_integration"),
        "groups_exercised": integration.get("groups_loaded"),
        "groups_completing_all_four_series": integration.get("successful_groups"),
        "blocked_instruments_inspected": len(results),
        "demonstrated_code_defects": sum(1 for row in results if row["is_code_defect"]),
        "instruments": results,
        "limitations": [
            "These are shareholder-history workbook exports, not an independently certified official daily-price archive.",
            "The group observation union is not an official exchange calendar.",
            "Current TSETMC cSecVal/lSecVal does not establish historical membership.",
            "This diagnostic does not certify price unit, raw/adjusted convention, or official benchmark methodology.",
            "Missing data are not converted to zero returns or unlimited carried closes."
        ],
    }


def write_reports(report: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path, csv_path = (
        output_dir / "price_blockers.json",
        output_dir / "price_blockers.md",
        output_dir / "price_blockers.csv",
    )
    for path in (json_path, md_path, csv_path):
        if path.exists():
            raise FileExistsError(f"refusing to overwrite {path}")
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    fields = [
        "group_code", "group_name", "ins_code", "symbol", "workbook", "reported_stop_date",
        "earliest_valid_accepted_price_date", "latest_valid_accepted_price_date",
        "accepted_price_observation_count", "positive_numeric_price_rows",
        "invalid_or_nonpositive_nonempty_price_rows", "duplicate_same_day_same_value_rows_removed",
        "conflicting_same_day_dates", "positive_price_rows_with_price_date_mismatch",
        "jalali_vs_gregorian_date_mismatch_rows", "valid_price_dates_without_asof_shares",
        "missing_dates_on_group_observation_union",
        "maximum_consecutive_missing_dates_on_group_observation_union",
        "root_cause_category", "first_failure_stage", "is_code_defect",
        "accepted_prices_exist_after_reported_stop", "first_accepted_price_after_reported_stop",
        "confirmed_source_price_gap_on_stop", "recommended_action",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in report["instruments"]:
            writer.writerow({
                **row, **row["price_row_audit"],
                **row["adapter_reconciliation"],
                "valid_price_dates_without_asof_shares": row["share_input_status"]["valid_price_dates_without_asof_shares"],
            })

    lines = [
        "# Sector Index Price Blocker Diagnostic", "",
        f"- Dataset commit: {report['dataset_commit']}",
        f"- Authorized files: {report['authorized_file_count']}; Phase 0 TSV files: {report['phase0_manifest_count']}",
        f"- Blocked instruments inspected: {report['blocked_instruments_inspected']}",
        f"- Demonstrated code defects: {report['demonstrated_code_defects']}", "",
        "This diagnostic inspects only the nine blocked IDs, each verified as part of the owner-selected 47-file manifest. Group dates below are observed-date unions, not an official exchange calendar.", "",
        "| Group | Symbol | ID | Stop | Latest accepted price | Accepted days | Missing group-observation dates | Root cause | Code defect? |",
        "|---:|---|---|---|---|---:|---:|---|---|",
    ]
    for row in report["instruments"]:
        audit, coverage = row["price_row_audit"], row["adapter_reconciliation"]
        lines.append(
            f"| {row['group_code']} | {row['symbol']} | {row['ins_code']} | {row['reported_stop_date']} | "
            f"{audit['latest_valid_accepted_price_date']} | {audit['accepted_price_observation_count']} | "
            f"{coverage['missing_dates_on_group_observation_union']} | {row['root_cause_category']} | {row['is_code_defect']} |"
        )
    for row in report["instruments"]:
        a, s, g = row["price_row_audit"], row["share_input_status"], row["data_gaps_evidence"]
        lines.extend([
            "", f"## Group {row['group_code']} — {row['symbol']} ({row['ins_code']})", "",
            f"- Workbook: {row['workbook']}",
            f"- Current group: {row['group_name']}; mapping source: {row['current_group_mapping_source']}; historical membership verified: false",
            f"- Reported stop: {row['phase1_data_gap']}",
            f"- Accepted price observations: {a['accepted_price_observation_count']}; earliest: {a['earliest_valid_accepted_price_date']}; latest: {a['latest_valid_accepted_price_date']}.",
            f"- Positive raw rows: {a['positive_numeric_price_rows']}; duplicate rows removed: {a['duplicate_same_day_same_value_rows_removed']}; conflicting dates: {len(a['conflicting_same_day_dates'])}.",
            f"- Price-date mismatch rows: {a['positive_price_rows_with_price_date_mismatch']}; Jalali/Gregorian mismatches: {a['jalali_vs_gregorian_date_mismatch_rows']}.",
            f"- Share as-of: {s['valid_price_dates_with_asof_shares']} accepted dates with shares; {s['valid_price_dates_without_asof_shares']} without.",
            f"- Price-gap entries covering stop: {len(g['price_gap_rows_covering_reported_stop_date'])}.",
            f"- First failure stage: {row['first_failure_stage']}; root cause: {row['root_cause_category']}; code defect: {row['is_code_defect']}.",
            f"- Action: {row['recommended_action']}", "",
            "| Group observation date | Adapter state | Close | Source gap verified |",
            "|---|---|---:|---|",
        ])
        for x in row["adapter_reconciliation"]["local_group_session_sequence"]:
            lines.append(f"| {x['date']} | {x['adapter_state']} | {x['close'] if x['close'] is not None else '—'} | {x['source_gap_verified']} |")
    lines.extend([
        "", "## Interpretation", "",
        "- Identical same-day prices repeated across holder rows are deduplicated; conflicting prices are rejected, not arbitrarily selected.",
        "- The adapter uses holdings_history.price only when price_date exactly equals date_gregorian.",
        "- Point-in-time shares are checked separately using company_history totals on or before each accepted price date.",
        "- The union of observed group dates is not proof that every constituent traded on every such date.",
        "- This run does not certify price currency/scale, raw-versus-adjusted methodology, historical membership, dividends, or production readiness.",
    ])
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose the nine exact-47 sector-index price blockers.")
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--phase0-manifest", type=Path, required=True)
    parser.add_argument("--sector-reference", type=Path, required=True)
    parser.add_argument("--integration-report", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    report = diagnose(
        args.dataset_root, args.manifest, args.phase0_manifest,
        args.sector_reference, args.integration_report
    )
    write_reports(report, args.output_dir)
    print(json.dumps({
        "authorized_file_count": report["authorized_file_count"],
        "blocked_instruments_inspected": report["blocked_instruments_inspected"],
        "demonstrated_code_defects": report["demonstrated_code_defects"],
        "output_dir": str(args.output_dir),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
