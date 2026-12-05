from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
import re

from openpyxl import load_workbook


ID_SUFFIX = re.compile(r"_([0-9]{8,})\\.xlsx$", re.I)


def iso(value):
    if isinstance(value, date):
        return value.isoformat()
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw[:10]).isoformat()
    except ValueError:
        return None


def inspect(path: Path, instrument_id: str, target_dates: list[str], radius: int = 12) -> dict:
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        result = {"file": path.name, "instrument_id": instrument_id, "targets": {}}
        for target in target_dates:
            target_day = date.fromisoformat(target)
            start, end = target_day - timedelta(days=radius), target_day + timedelta(days=radius)
            prices = defaultdict(set)
            shares = defaultdict(set)
            price_date_mismatches = []
            if "holdings_history" in wb.sheetnames:
                ws = wb["holdings_history"]
                headers = [str(x).strip() if x is not None else "" for x in next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())]
                idx = {name: i for i, name in enumerate(headers) if name}
                for row in ws.iter_rows(min_row=2, values_only=True):
                    if not {"date_gregorian", "price", "price_date"}.issubset(idx):
                        continue
                    day = iso(row[idx["date_gregorian"]])
                    price_day = iso(row[idx["price_date"]])
                    if not day:
                        continue
                    d = date.fromisoformat(day)
                    if start <= d <= end:
                        try:
                            value = float(str(row[idx["price"]]).replace(",", ""))
                        except (TypeError, ValueError):
                            value = None
                        if value and value > 0 and price_day == day:
                            prices[day].add(value)
                        elif value and value > 0:
                            price_date_mismatches.append({"date": day, "price_date": price_day, "price": value})
            if "company_history" in wb.sheetnames:
                ws = wb["company_history"]
                headers = [str(x).strip() if x is not None else "" for x in next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())]
                idx = {name: i for i, name in enumerate(headers) if name}
                for row in ws.iter_rows(min_row=2, values_only=True):
                    if not {"date_gregorian", "total_company_shares"}.issubset(idx):
                        continue
                    day = iso(row[idx["date_gregorian"]])
                    if not day:
                        continue
                    d = date.fromisoformat(day)
                    if start <= d <= end:
                        try:
                            value = float(str(row[idx["total_company_shares"]]).replace(",", ""))
                        except (TypeError, ValueError):
                            value = None
                        if value and value > 0:
                            shares[day].add(value)
            days = sorted(set(prices) | set(shares))
            result["targets"][target] = {
                "window": [start.isoformat(), end.isoformat()],
                "price_rows": {day: sorted(values) for day, values in sorted(prices.items())},
                "share_rows": {day: sorted(values) for day, values in sorted(shares.items())},
                "dates_with_price_but_no_same_day_share": [day for day in prices if day not in shares],
                "dates_with_share_but_no_price": [day for day in shares if day not in prices],
                "conflicting_price_dates": [day for day, values in prices.items() if len(values) > 1],
                "conflicting_share_dates": [day for day, values in shares.items() if len(values) > 1],
                "price_date_mismatches": price_date_mismatches,
                "same_day_overlap_dates": sorted(set(prices) & set(shares)),
            }
        return result
    finally:
        wb.close()


def main():
    parser = argparse.ArgumentParser(description="Diagnose price/share observation coverage around known sector-index gaps")
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--targets", type=Path, required=True, help="JSON object mapping instrument IDs to target dates")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    targets = json.loads(args.targets.read_text(encoding="utf-8"))
    results = {}
    for path in sorted(args.dataset_root.glob("*.xlsx")):
        match = ID_SUFFIX.search(path.name)
        if match and match.group(1) in targets:
            results[match.group(1)] = inspect(path, match.group(1), targets[match.group(1]))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"instruments_inspected": len(results), "target_windows": sum(len(x["targets"]) for x in results.values())}, ensure_ascii=False))


if __name__ == "__main__":
    main()
