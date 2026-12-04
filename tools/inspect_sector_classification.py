from __future__ import annotations

import json
import re
from pathlib import Path
from openpyxl import load_workbook


def norm(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().casefold())


def inspect(path: Path) -> dict:
    wb = load_workbook(path, read_only=True, data_only=True)
    output = {"filename": path.name, "sheets": {}}
    id_names = {"inscode", "instrumentid", "insid", "securityid", "شناسه", "شناسهنماد", "کدنماد"}
    group_names = {"csecval", "sectorcode", "groupcode", "industrycode", "کدگروه", "کدصنعت"}
    symbol_names = {"symbol", "ticker", "نماد"}
    name_names = {"lsecval", "sectorname", "groupname", "نامگروه", "نامصنعت"}
    for ws in wb.worksheets:
        rows = ws.iter_rows(values_only=True)
        header = next(rows, ())
        headers = [str(x).strip() if x is not None else "" for x in header]
        normalized = [norm(x) for x in headers]
        def find(candidates):
            for i, key in enumerate(normalized):
                if key in candidates:
                    return i
            return None
        id_idx = find(id_names)
        group_idx = find(group_names)
        symbol_idx = find(symbol_names)
        name_idx = find(name_names)
        samples = []
        matches = []
        for n, row in enumerate(rows):
            if n < 5:
                samples.append([str(x) if x is not None else None for x in row[:min(len(headers), 15)]])
            if id_idx is not None and group_idx is not None and len(row) > max(id_idx, group_idx):
                if row[id_idx] is not None and row[group_idx] is not None:
                    matches.append({
                        "ins_code": str(row[id_idx]).strip(),
                        "group_code": str(row[group_idx]).strip(),
                        "symbol": str(row[symbol_idx]).strip() if symbol_idx is not None and row[symbol_idx] is not None else None,
                        "group_name": str(row[name_idx]).strip() if name_idx is not None and row[name_idx] is not None else None,
                    })
            elif symbol_idx is not None and group_idx is not None and len(row) > max(symbol_idx, group_idx):
                if row[symbol_idx] is not None and row[group_idx] is not None:
                    matches.append({
                        "ins_code": None,
                        "group_code": str(row[group_idx]).strip(),
                        "symbol": str(row[symbol_idx]).strip(),
                        "group_name": str(row[name_idx]).strip() if name_idx is not None and row[name_idx] is not None else None,
                    })
        output["sheets"][ws.title] = {
            "max_row": ws.max_row,
            "headers": headers,
            "candidate_columns": {
                "instrument_id": headers[id_idx] if id_idx is not None else None,
                "group_code": headers[group_idx] if group_idx is not None else None,
                "symbol": headers[symbol_idx] if symbol_idx is not None else None,
                "group_name": headers[name_idx] if name_idx is not None else None,
            },
            "sample_rows": samples,
            "mapping_row_count": len(matches),
            "mapping_samples": matches[:20],
        }
    wb.close()
    return output


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = inspect(args.workbook)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
