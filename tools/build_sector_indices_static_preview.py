from __future__ import annotations

import argparse
import json
from pathlib import Path


def build_preview(fixture_path: Path, sector_reference_path: Path) -> dict:
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    reference = json.loads(sector_reference_path.read_text(encoding="utf-8"))
    if fixture.get("test_only") is not True:
        raise ValueError("static preview accepts only a test_only dataset fixture")
    if fixture.get("historical_membership_ready") is not False:
        raise ValueError("preview must not claim historical membership certification")
    if fixture.get("total_return_ready") is not False:
        raise ValueError("preview must not claim total-return certification")

    items = fixture.get("list", {}).get("items", [])
    forbidden = {
        "sector_cap_total_return", "sector_equal_total_return",
    }
    if any(str(row.get("index_type")) in forbidden for row in items):
        raise ValueError("static preview must not publish uncertified total-return series")

    names = {}
    for row in reference.get("instruments", {}).values():
        if isinstance(row, dict) and row.get("cSecVal") and row.get("lSecVal"):
            names[str(row["cSecVal"])] = str(row["lSecVal"])

    return {
        "source_dataset_commit": fixture.get("source_dataset_commit"),
        "test_only": True,
        "membership_basis": fixture.get("membership_basis", "unverified_current_snapshot"),
        "historical_membership_ready": False,
        "total_return_ready": False,
        "total_return_block_reason": fixture.get(
            "total_return_block_reason",
            "verified cash-dividend-per-share history is unavailable",
        ),
        "successful_group_codes": fixture.get("successful_group_codes", []),
        "list": fixture.get("list", {"items": [], "total": 0}),
        "rankings": fixture.get("rankings", {"rankings": {}}),
        "analytics": fixture.get("analytics", {"items": [], "momentum_rankings": {}, "volatility_rankings": []}),
        "analytics_total": fixture.get("analytics_total", {"items": [], "rotation": []}),
        "histories": fixture.get("histories", {}),
        "equal_histories": fixture.get("equal_histories", {}),
        "details": fixture.get("details", {}),
        "constituents": fixture.get("constituents", {}),
        "names": names,
        "provisional": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a guarded static GitHub Pages preview from real sector-index dataset output")
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--sector-reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    payload = build_preview(args.fixture, args.sector_reference)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        "/* Generated from the designated real workbook dataset. Provisional; not live market data. */\n"
        "window.SectorIndicesPreview = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "result": "written",
        "source_dataset_commit": payload["source_dataset_commit"],
        "groups": len(payload["successful_group_codes"]),
        "price_index_rows": payload["list"].get("total", 0),
        "historical_membership_ready": False,
        "total_return_ready": False,
        "output": str(args.output),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
