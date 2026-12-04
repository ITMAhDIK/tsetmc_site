#!/usr/bin/env python3
"""Download and structurally audit the fixed Phase 0 workbook sample."""
from __future__ import annotations
import hashlib, json, os, urllib.parse, urllib.request
from pathlib import Path
from openpyxl import load_workbook

DATA_REPO = "ITMAhDIK/tsetmc-affinity-test-data"
DATA_REF = "main"

def audit(manifest_path: str, output_path: str, download_dir: str) -> dict:
    root = Path(download_dir)
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for line in Path(manifest_path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        name, expected_size = line.split("\t", 1)
        expected_size = int(expected_size)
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
        if destination.stat().st_size != expected_size:
            raise AssertionError(f"{name}: local size mismatch")
        digest = hashlib.sha256(destination.read_bytes()).hexdigest()
        workbook = load_workbook(destination, read_only=True, data_only=False)
        sheets = []
        for ws in workbook.worksheets:
            first_rows = []
            for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, 8), values_only=True):
                first_rows.append([str(v).strip()[:120] if v is not None else None for v in row[:30]])
            sheets.append({"name": ws.title, "max_row": ws.max_row, "max_column": ws.max_column,
                           "sample": first_rows})
        workbook.close()
        if not sheets:
            raise AssertionError(f"{name}: workbook has no worksheets")
        rows.append({"file": name, "bytes": expected_size, "sha256": digest, "sheets": sheets})
    report = {
        "dataset_repository": DATA_REPO, "dataset_ref": DATA_REF,
        "selection_policy": "47 smallest .xlsx files by Git tree blob size, plus the explicitly requested file if not already included",
        "selected_count": len(rows), "total_bytes": sum(x["bytes"] for x in rows),
        "workbooks": rows,
    }
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    Path(output_path).write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"selected_count": len(rows), "total_bytes": report["total_bytes"],
                      "report": output_path, "workbooks_opened": len(rows)}, ensure_ascii=False))
    return report

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="tests/fixtures/sector_index_phase0_workbooks.tsv")
    parser.add_argument("--output", default="output/sector_index_phase0/workbook_sample_audit.json")
    parser.add_argument("--download-dir", default="output/sector_index_phase0/workbooks")
    args = parser.parse_args()
    report = audit(args.manifest, args.output, args.download_dir)
    if report["selected_count"] != 48:
        raise SystemExit(f"Expected 48 workbooks, got {report['selected_count']}")
