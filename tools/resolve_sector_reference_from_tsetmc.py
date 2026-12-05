from __future__ import annotations

import argparse
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable


ID_SUFFIX = re.compile(r"_([0-9]{10,25})\.xlsx$", re.I)
BASE = "https://cdn.tsetmc.com/api"


def _fetch_json(url: str, timeout: float = 20.0) -> dict:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
            "Origin": "https://www.tsetmc.com",
            "Referer": "https://www.tsetmc.com/",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _sector_payload(payload: dict, key: str) -> tuple[str | None, str | None, str | None]:
    root = payload.get(key) if isinstance(payload, dict) else None
    if not isinstance(root, dict):
        return None, None, None
    ins_code = str(root.get("insCode") or "").strip()
    sector = root.get("sector")
    if not isinstance(sector, dict):
        return ins_code or None, None, None
    code = str(sector.get("cSecVal") or "").strip()
    name = str(sector.get("lSecVal") or "").strip()
    return ins_code or None, code or None, name or None


def resolve_instrument(ins_code: str, fetch_json: Callable[[str], dict] = _fetch_json) -> dict:
    attempts = []
    for endpoint, key in (
        (f"{BASE}/Instrument/GetInstrumentInfo/{ins_code}", "instrumentInfo"),
        (f"{BASE}/Instrument/GetInstrumentIdentity/{ins_code}", "instrumentIdentity"),
    ):
        try:
            payload = fetch_json(endpoint)
            returned_id, group_code, group_name = _sector_payload(payload, key)
            if returned_id != ins_code:
                attempts.append({"endpoint": endpoint, "status": "identity_not_verified", "returned_ins_code": returned_id})
                continue
            if group_code and group_name:
                attempts.append({"endpoint": endpoint, "status": "resolved", "returned_ins_code": returned_id})
                return {
                    "ins_code": ins_code,
                    "cSecVal": group_code,
                    "lSecVal": group_name,
                    "mapping_source": "tsetmc_current_instrument_metadata",
                    "source_endpoint": endpoint,
                    "identity_verified": returned_id == ins_code,
                    "resolution_attempts": attempts,
                }
            attempts.append({"endpoint": endpoint, "status": "sector_unavailable", "returned_ins_code": returned_id})
        except (OSError, ValueError, urllib.error.URLError, TimeoutError) as exc:
            attempts.append({"endpoint": endpoint, "status": "request_error", "error": f"{type(exc).__name__}: {exc}"})
    return {"ins_code": ins_code, "status": "unresolved", "resolution_attempts": attempts}


def resolve_dataset(
    dataset_root: Path,
    sector_reference_path: Path,
    output_path: Path,
    audit_path: Path,
    *,
    fetch_json: Callable[[str], dict] = _fetch_json,
    request_delay: float = 0.5,
) -> dict:
    payload = json.loads(sector_reference_path.read_text(encoding="utf-8"))
    instruments = payload.get("instruments")
    if not isinstance(instruments, dict):
        raise ValueError("sector reference instruments must be an object")

    missing = []
    for workbook in sorted(dataset_root.glob("*.xlsx")):
        if workbook.name == "instrument_classification.xlsx" or workbook.name.startswith("~$"):
            continue
        match = ID_SUFFIX.search(workbook.name)
        if not match:
            continue
        ins_code = match.group(1)
        existing = instruments.get(ins_code)
        if (
            not isinstance(existing, dict)
            or not str(existing.get("cSecVal") or "").strip()
            or not str(existing.get("lSecVal") or "").strip()
        ):
            missing.append((ins_code, workbook.name))

    resolved, unresolved = [], []
    for index, (ins_code, filename) in enumerate(missing):
        result = resolve_instrument(ins_code, fetch_json)
        result["filename"] = filename
        if result.get("cSecVal") and result.get("lSecVal"):
            instruments[ins_code] = {
                "ins_code": ins_code,
                "symbol": filename[: -len("_" + ins_code + ".xlsx")],
                "cSecVal": result["cSecVal"],
                "lSecVal": result["lSecVal"],
                "mapping_source": result["mapping_source"],
                "source_endpoint": result["source_endpoint"],
                "identity_verified": result["identity_verified"],
            }
            resolved.append(result)
        else:
            unresolved.append(result)
        if request_delay > 0 and index + 1 < len(missing):
            time.sleep(request_delay)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    audit = {
        "dataset_repository": "ITMAhDIK/tsetmc-affinity-test-data",
        "sector_reference_input": str(sector_reference_path),
        "workbooks_missing_reference_mapping": len(missing),
        "resolved_count": len(resolved),
        "unresolved_count": len(unresolved),
        "resolved": resolved,
        "unresolved": unresolved,
        "source_policy": (
            "Only explicit cSecVal/lSecVal fields returned by TSETMC instrument metadata are accepted. "
            "No ticker-text, company-name, or neighboring-group inference is performed. "
            "Mappings are current snapshots, not historical membership intervals."
        ),
    }
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    return audit


def main() -> int:
    parser = argparse.ArgumentParser(description="Resolve missing current sector codes from TSETMC instrument metadata")
    parser.add_argument("--dataset-root", type=Path, required=True)
    parser.add_argument("--sector-reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--request-delay", type=float, default=0.5)
    args = parser.parse_args()
    audit = resolve_dataset(
        args.dataset_root, args.sector_reference, args.output, args.audit,
        request_delay=args.request_delay,
    )
    print(json.dumps({
        "result": "completed",
        "missing_reference": audit["workbooks_missing_reference_mapping"],
        "resolved": audit["resolved_count"],
        "unresolved": audit["unresolved_count"],
        "enriched_reference": str(args.output),
        "audit": str(args.audit),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
