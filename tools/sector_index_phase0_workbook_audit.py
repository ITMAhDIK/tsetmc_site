#!/usr/bin/env python3
"""Download and structurally/data-quality audit the fixed Phase 0 workbook sample."""
from __future__ import annotations
import collections
import hashlib
import json
import urllib.parse
import urllib.request
from pathlib import Path
from openpyxl import load_workbook

DATA_REPO = "ITMAhDIK/tsetmc-affinity-test-data"
DATA_REF = "679ecac29ecf182da00c64c2400ef84664947ab2"
REQUIRED_SHEETS = {
    "company_history": {"symbol", "date", "total_company_shares", "total_shares_basis"},
    "shareholders": {"symbol", "shareholder_id", "id_scheme", "identity_verification_status"},
    "holdings_history": {"symbol", "date", "shareholder_id", "shares", "total_company_shares",
                         "id_scheme", "identity_status", "data_availability_status"},
    "corporate_actions": {"symbol", "event_date", "action_type", "old_total_shares",
                          "new_total_shares", "effective_date", "verification_status"},
    "reconciliation": {"symbol", "category", "severity", "date"},
    "data_gaps": {"symbol", "date_from", "date_to", "field", "reason"},
    "errors": {"kind", "severity", "symbol", "code", "message"},
    "metadata": {"key", "value"},
}

def _is_positive(value):
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False

def _audit_workbook(path: Path, expected_name: str, expected_size: int) -> dict:
    if path.stat().st_size != expected_size:
        raise AssertionError(f"{expected_name}: file size mismatch")
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        actual_sheets = set(workbook.sheetnames)
        missing_sheets = sorted(set(REQUIRED_SHEETS) - actual_sheets)
        if missing_sheets:
            raise AssertionError(f"{expected_name}: missing sheets {missing_sheets}")
        detail = {"file": expected_name, "bytes": expected_size,
                  "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                  "sheets": {}, "quality": {}}
        for sheet_name, required_headers in REQUIRED_SHEETS.items():
            ws = workbook[sheet_name]
            iterator = ws.iter_rows(values_only=True)
            raw_header = next(iterator, None)
            headers = [str(x).strip() if x is not None else "" for x in (raw_header or ())]
            header_set = set(headers)
            missing_headers = sorted(required_headers - header_set)
            if missing_headers:
                raise AssertionError(f"{expected_name}/{sheet_name}: missing columns {missing_headers}")
            indexes = {name: headers.index(name) for name in required_headers}
            row_count = 0
            null_counts = collections.Counter()
            duplicate_keys = set()
            duplicate_count = 0
            positive_shares = 0
            nonpositive_shares = 0
            action_types = collections.Counter()
            statuses = collections.Counter()
            dates = []
            symbols = set()
            for row in iterator:
                values = list(row)
                if not any(v is not None for v in values):
                    continue
                row_count += 1
                def get(column):
                    idx = indexes.get(column)
                    return values[idx] if idx is not None and idx < len(values) else None
                for column in required_headers:
                    if get(column) is None:
                        null_counts[column] += 1
                symbol = get("symbol")
                if symbol is not None:
                    symbols.add(str(symbol))
                date = get("date") or get("event_date") or get("date_from")
                if date is not None:
                    dates.append(str(date))
                if sheet_name == "company_history":
                    key = (symbol, get("date"))
                    if key in duplicate_keys:
                        duplicate_count += 1
                    duplicate_keys.add(key)
                    if _is_positive(get("total_company_shares")):
                        positive_shares += 1
                    else:
                        nonpositive_shares += 1
                elif sheet_name == "holdings_history":
                    key = (symbol, get("date"), get("shareholder_id"))
                    if key in duplicate_keys:
                        duplicate_count += 1
                    duplicate_keys.add(key)
                    if _is_positive(get("shares")):
                        positive_shares += 1
                    else:
                        nonpositive_shares += 1
                    statuses[str(get("data_availability_status") or "UNKNOWN")] += 1
                    statuses["identity:" + str(get("identity_status") or "UNKNOWN")] += 1
                elif sheet_name == "corporate_actions":
                    action_types[str(get("action_type") or "UNKNOWN")] += 1
                    statuses[str(get("verification_status") or "UNKNOWN")] += 1
                elif sheet_name in ("reconciliation", "data_gaps", "errors"):
                    statuses[str(get("severity") or get("category") or get("field") or "UNKNOWN")] += 1
            detail["sheets"][sheet_name] = {
                "data_rows": row_count, "columns": len(headers), "headers": headers,
                "date_min": min(dates) if dates else None,
                "date_max": max(dates) if dates else None,
                "symbols": sorted(symbols),
            }
            if sheet_name in ("company_history", "holdings_history"):
                detail["quality"][sheet_name] = {
                    "duplicate_key_rows": duplicate_count,
                    "positive_value_rows": positive_shares,
                    "nonpositive_or_missing_value_rows": nonpositive_shares,
                    "required_field_null_counts": dict(null_counts),
                }
            if action_types:
                detail["quality"]["corporate_action_types"] = dict(action_types)
            if statuses:
                detail["quality"][sheet_name + "_categories"] = dict(statuses)
        return detail
    finally:
        workbook.close()

def audit(manifest_path: str, output_path: str, download_dir: str) -> dict:
    root = Path(download_dir)
    root.mkdir(parents=True, exist_ok=True)
    entries = []
    for line in Path(manifest_path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        name, expected_size = line.split("\t", 1)
        entries.append((name, int(expected_size)))
    if len(entries) != 48 or len({name for name, _ in entries}) != 48:
        raise AssertionError(f"manifest must contain exactly 48 unique files; found {len(entries)}")
    rows = []
    for name, expected_size in entries:
        encoded = urllib.parse.quote(name, safe="/")
        url = f"https://raw.githubusercontent.com/{DATA_REPO}/{DATA_REF}/{encoded}"
        destination = root / Path(name).name
        if not destination.exists() or destination.stat().st_size != expected_size:
            request = urllib.request.Request(url, headers={"User-Agent": "sector-index-phase0-audit"})
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = response.read()
            if len(payload) != expected_size:
                raise AssertionError(f"{name}: downloaded {len(payload)} bytes; expected {expected_size}")
            destination.write_bytes(payload)
        rows.append(_audit_workbook(destination, name, expected_size))
    report = {
        "dataset_repository": DATA_REPO, "dataset_ref": DATA_REF,
        "selection_policy": "47 smallest .xlsx files by Git tree blob size, plus the explicitly requested file if not already included",
        "selected_count": len(rows), "total_bytes": sum(x["bytes"] for x in rows),
        "required_sheets_checked": sorted(REQUIRED_SHEETS),
        "all_workbooks_schema_valid": True,
        "workbooks": rows,
        "scope_limitations": [
            "These workbooks primarily contain shareholder, issued-share, and reconciliation history.",
            "They do not replace the live SQLite audit or establish complete daily adjusted price history, full market universe coverage, or verified cash-dividend history.",
            "An issued-share change is not automatically proof of a capital increase, bonus issue, or split; event semantics require independent verification.",
        ],
    }
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"selected_count": len(rows), "total_bytes": report["total_bytes"],
                      "all_workbooks_schema_valid": True, "report": output_path}, ensure_ascii=False))
    return report

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="tests/fixtures/sector_index_phase0_workbooks.tsv")
    parser.add_argument("--output", default="output/sector_index_phase0/workbook_sample_audit.json")
    parser.add_argument("--download-dir", default="output/sector_index_phase0/workbooks")
    args = parser.parse_args()
    audit(args.manifest, args.output, args.download_dir)
