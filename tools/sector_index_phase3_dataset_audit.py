from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


INSTRUMENT_ID_RE = re.compile(r"_([0-9]{8,})\.xlsx$", re.IGNORECASE)


def _iso(value):
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.year >= 1600:
            return parsed.date().isoformat()
    except ValueError:
        pass
    return None


def _number(value):
    if value is None or value == "":
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    if number <= 0 or number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _headers(ws):
    row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
    return [str(value).strip() if value is not None else "" for value in row]


def _metadata(ws):
    result = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if len(row) >= 2 and row[0] is not None:
            result[str(row[0]).strip()] = "" if row[1] is None else str(row[1]).strip()
    return result


def _instrument_id(path: Path, metadata: dict) -> str:
    if metadata.get("ins_code"):
        return metadata["ins_code"]
    match = INSTRUMENT_ID_RE.search(path.name)
    return match.group(1) if match else ""


def audit_dataset(dataset_root: Path, sector_reference_path: Path) -> dict:
    reference_payload = json.loads(sector_reference_path.read_text(encoding="utf-8"))
    reference = reference_payload.get("instruments", {})
    sector_by_id = {
        str(row.get("ins_code") or key).strip(): {
            "group_code": str(row.get("cSecVal") or "").strip(),
            "group_name": str(row.get("lSecVal") or "").strip(),
            "symbol": str(row.get("symbol") or "").strip(),
            "mapping_source": str(row.get("mapping_source") or "sector_reference").strip(),
        }
        for key, row in reference.items() if isinstance(row, dict)
    }

    workbooks = sorted(
        path for path in dataset_root.glob("*.xlsx")
        if path.name != "instrument_classification.xlsx" and not path.name.startswith("~$")
    )
    instruments = []
    errors = []
    group_counts = Counter()
    unmapped = []
    total_price_records = 0
    total_share_dates = 0
    total_common_dates = 0
    corporate_action_types = Counter()
    corporate_action_statuses = Counter()
    verified_share_events = 0
    verified_dividend_events = 0
    corporate_action_rows = 0
    price_schema_ok = 0
    shares_schema_ok = 0

    for path in workbooks:
        try:
            workbook = load_workbook(path, read_only=True, data_only=True)
            metadata = _metadata(workbook["metadata"]) if "metadata" in workbook.sheetnames else {}
            ins_code = _instrument_id(path, metadata)
            sector = sector_by_id.get(ins_code)
            metadata_group = str(
                metadata.get("cSecVal") or metadata.get("group_code") or metadata.get("sector_code") or ""
            ).strip()
            group_code = (sector["group_code"] if sector else "") or metadata_group
            group_name = (sector["group_name"] if sector else "") or metadata.get("lSecVal") or ""
            group_source = (sector.get("mapping_source") if sector and sector["group_code"] else None) or (
                "workbook_metadata" if metadata_group else None
            )
            if group_code:
                group_counts[group_code] += 1
            else:
                unmapped.append({"file": path.name, "ins_code": ins_code})

            holdings_headers = _headers(workbook["holdings_history"]) if "holdings_history" in workbook.sheetnames else []
            company_headers = _headers(workbook["company_history"]) if "company_history" in workbook.sheetnames else []
            action_headers = _headers(workbook["corporate_actions"]) if "corporate_actions" in workbook.sheetnames else []
            required_price = {"date_gregorian", "price", "price_date"}
            required_shares = {"date_gregorian", "total_company_shares"}
            has_price_schema = required_price.issubset(set(holdings_headers))
            has_shares_schema = required_shares.issubset(set(company_headers))
            price_schema_ok += int(has_price_schema)
            shares_schema_ok += int(has_shares_schema)

            price_records = int(float(metadata.get("run.price_records") or 0))
            share_dates = int(float(metadata.get("coverage.issued_shares_dates_available") or 0))
            common_dates = min(price_records, share_dates)
            total_price_records += price_records
            total_share_dates += share_dates
            total_common_dates += common_dates

            action_rows = 0
            if "corporate_actions" in workbook.sheetnames:
                ws = workbook["corporate_actions"]
                headers = _headers(ws)
                indexes = {name: index for index, name in enumerate(headers) if name}
                for row in ws.iter_rows(min_row=2, values_only=True):
                    if not any(value is not None and value != "" for value in row):
                        continue
                    action_rows += 1
                    corporate_action_rows += 1
                    action_type = str(row[indexes["action_type"]] or "unknown").strip() if "action_type" in indexes else "unknown"
                    status = str(row[indexes["verification_status"]] or "missing").strip().lower() if "verification_status" in indexes else "missing"
                    corporate_action_types[action_type] += 1
                    corporate_action_statuses[status] += 1
                    if status in {"verified", "confirmed", "approved"}:
                        if "dividend" in action_type.lower():
                            verified_dividend_events += 1
                        else:
                            verified_share_events += 1

            cash_dividend_columns = {
                "cash_per_share", "dividend_per_share", "cash_dividend_per_share"
            }
            has_dividend_amount = bool(cash_dividend_columns & set(action_headers))
            instrument_report = {
                "file": path.name,
                "ins_code": ins_code,
                "symbol": sector["symbol"] if sector else metadata.get("company_name", ""),
                "group_code": group_code or None,
                "group_name": group_name or None,
                "group_code_source": group_source,
                "price_schema_ready": has_price_schema,
                "shares_schema_ready": has_shares_schema,
                "price_records_from_metadata": price_records,
                "issued_shares_dates_from_metadata": share_dates,
                "price_first_date": metadata.get("coverage.price_first_date"),
                "price_last_date": metadata.get("coverage.price_last_date"),
                "shares_first_date": metadata.get("coverage.issued_shares_first_date"),
                "shares_last_date": metadata.get("coverage.issued_shares_last_date"),
                "data_gap_rows": int(float(metadata.get("coverage.data_gap_rows") or 0)),
                "validation_issues": int(float(metadata.get("coverage.validation_issues") or 0)),
                "corporate_action_rows": action_rows,
                "has_cash_dividend_amount_field": has_dividend_amount,
                "membership_basis": (
                    "current_sector_reference" if group_source == "sector_reference" else
                    "current_sector_tsetmc_metadata" if group_source == "tsetmc_current_instrument_metadata" else
                    "current_sector_workbook_metadata" if group_source == "workbook_metadata" else "unresolved"
                ),
            }
            instruments.append(instrument_report)
            workbook.close()
        except Exception as exc:
            errors.append({"file": path.name, "error": f"{type(exc).__name__}: {exc}"})

    classification_path = dataset_root / "instrument_classification.xlsx"
    classification = {"present": classification_path.is_file(), "sheets": {}}
    if classification_path.is_file():
        try:
            wb = load_workbook(classification_path, read_only=True, data_only=True)
            for sheet in wb.sheetnames:
                ws = wb[sheet]
                classification["sheets"][sheet] = max(0, (ws.max_row or 1) - 1)
            wb.close()
        except Exception as exc:
            classification["error"] = f"{type(exc).__name__}: {exc}"

    mapped_count = sum(1 for item in instruments if item["group_code"])
    price_ready_count = sum(1 for item in instruments if item["price_schema_ready"] and item["price_records_from_metadata"] > 0)
    shares_ready_count = sum(1 for item in instruments if item["shares_schema_ready"] and item["issued_shares_dates_from_metadata"] > 0)
    both_ready_count = sum(
        1 for item in instruments
        if item["group_code"] and item["price_schema_ready"] and item["shares_schema_ready"]
        and item["price_records_from_metadata"] > 0 and item["issued_shares_dates_from_metadata"] > 0
    )
    return {
        "dataset_repository": "ITMAhDIK/tsetmc-affinity-test-data",
        "sector_reference": str(sector_reference_path),
        "instrument_workbook_count": len(workbooks),
        "instrument_classification": classification,
        "sector_reference_instrument_count": len(sector_by_id),
        "mapped_instrument_count": mapped_count,
        "unmapped_instrument_count": len(unmapped),
        "group_count_represented": len(group_counts),
        "group_instrument_counts": dict(sorted(group_counts.items())),
        "price_schema_ready_count": price_schema_ok,
        "shares_schema_ready_count": shares_schema_ok,
        "price_history_present_count": price_ready_count,
        "issued_shares_history_present_count": shares_ready_count,
        "mapped_price_and_shares_ready_count": both_ready_count,
        "metadata_price_records_sum": total_price_records,
        "metadata_issued_shares_dates_sum": total_share_dates,
        "metadata_minimum_possible_common_dates_sum": total_common_dates,
        "corporate_action_rows": corporate_action_rows,
        "corporate_action_type_counts": dict(corporate_action_types),
        "corporate_action_verification_status_counts": dict(corporate_action_statuses),
        "verified_share_action_count": verified_share_events,
        "verified_cash_dividend_event_count": verified_dividend_events,
        "cash_dividend_amount_field_available": any(
            item["has_cash_dividend_amount_field"] for item in instruments
        ),
        "historical_group_membership_available": False,
        "historical_group_membership_note": (
            "The supplied instrument workbooks and current sector reference do not expose "
            "effective-dated cSecVal membership intervals. Explicit current cSecVal metadata "
            "may fill missing reference mappings, but must not be silently treated as "
            "verified historical membership."
        ),
        "total_return_data_ready": False,
        "total_return_readiness_note": (
            "A complete, verified cash-dividend-per-share history has not been established "
            "by the workbook contract; do not certify total-return series from missing events."
        ),
        "unmapped_instruments": unmapped,
        "instruments": instruments,
        "workbook_errors": errors,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit the designated workbook dataset for sector-index backfill readiness.")
    parser.add_argument("dataset_root", type=Path)
    parser.add_argument("--sector-reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("output/sector_index_phase3_dataset_audit.json"))
    parser.add_argument("--deep", action="store_true", help="stream every mapped workbook and validate daily close/share observations")
    args = parser.parse_args()
    report = audit_dataset(args.dataset_root, args.sector_reference)
    if args.deep:
        from sector_index_service.adapters.workbook_dataset_adapter import load_workbook_dataset
        groups = load_workbook_dataset(args.dataset_root, args.sector_reference)
        group_summary = {}
        warning_count = 0
        observation_count = 0
        action_count = 0
        for group_code, group in sorted(groups.items()):
            warning_count += len(group.warnings)
            observation_count += len(group.observations)
            action_count += len(group.actions)
            group_summary[group_code] = {
                "constituent_count": len(group.constituents),
                "observation_count": len(group.observations),
                "action_count": len(group.actions),
                "common_base_date": min((item.effective_from for item in group.constituents), default=None),
                "warning_count": len(group.warnings),
                "warning_examples": list(group.warnings[:10]),
                "membership_basis": group.membership_basis,
                "historical_membership_ready": group.historical_membership_ready,
                "total_return_ready": group.total_return_ready,
            }
        report["deep_daily_data_validation"] = {
            "group_count_loaded": len(groups),
            "total_constituents_loaded": sum(x["constituent_count"] for x in group_summary.values()),
            "total_daily_observations": observation_count,
            "verified_corporate_actions_loaded": action_count,
            "warning_count": warning_count,
            "groups": group_summary,
            "calculation_gate": "blocked: historical membership and complete verified dividend history are not certified",
        }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        key: report[key] for key in (
            "instrument_workbook_count", "mapped_instrument_count",
            "unmapped_instrument_count", "group_count_represented",
            "price_schema_ready_count", "shares_schema_ready_count",
            "mapped_price_and_shares_ready_count", "corporate_action_rows",
            "verified_share_action_count", "verified_cash_dividend_event_count",
            "historical_group_membership_available", "total_return_data_ready",
            "workbook_errors",
        )
    }, ensure_ascii=False, indent=2))
    if args.deep:
        print(json.dumps(report["deep_daily_data_validation"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
