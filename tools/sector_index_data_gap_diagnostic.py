from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from openpyxl import load_workbook


ID_SUFFIX = re.compile(r"_([0-9]{10,25})\.xlsx$", re.I)


def inspect(dataset_root: Path, instrument_ids: set[str]) -> dict:
    results = {}
    for path in sorted(dataset_root.glob("*.xlsx")):
        match = ID_SUFFIX.search(path.name)
        if not match or match.group(1) not in instrument_ids:
            continue
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            if "data_gaps" not in workbook.sheetnames:
                results[match.group(1)] = {"file": path.name, "data_gaps_sheet": False, "rows": []}
                continue
            ws = workbook["data_gaps"]
            iterator = ws.iter_rows(values_only=True)
            headers = [str(x).strip() if x is not None else "" for x in (next(iterator, ()) or ())]
            rows = []
            for row in iterator:
                item = {headers[i]: row[i] if i < len(row) else None for i in range(len(headers))}
                if any(value is not None for value in item.values()):
                    rows.append(item)
            results[match.group(1)] = {
                "file": path.name,
                "data_gaps_sheet": True,
                "headers": headers,
                "rows": rows,
            }
        finally:
            workbook.close()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect explicit workbook data-gap evidence for blocked sector groups")
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--instrument-ids", nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = inspect(args.dataset_root, set(args.instrument_ids))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({
        "instruments_found": len(result),
        "data_gap_rows": sum(len(x.get("rows", [])) for x in result.values()),
        "instruments_with_explicit_gap_rows": sum(bool(x.get("rows")) for x in result.values()),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
