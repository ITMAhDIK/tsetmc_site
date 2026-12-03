"""Read-only adapter for the 147-workbook affinity test collection.

The workbook analysis is instrument-to-instrument co-holding evidence, not an
investor-to-investor Phase 4 graph. This module records its diagnostics without
promoting exact-name candidates into canonical identities or graph edges.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from typing import Any

class DatasetBenchmarkError(RuntimeError):
    pass

def load_dataset_benchmark(path: str | Path) -> dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetBenchmarkError(f"cannot read real-data benchmark: {exc}") from exc
    required = {"source_workbook_count","eligible_observation_count","distinct_composite_identities",
                "distinct_instrument_count","distinct_instrument_family_count","windows",
                "exact_legal_name_same_day_candidates"}
    if not required.issubset(payload):
        raise DatasetBenchmarkError(f"benchmark missing fields: {sorted(required-set(payload))}")
    windows = []
    for item in payload["windows"]:
        stable = item.get("verified_share_id_network", {})
        if "candidate_pair_count" not in stable:
            raise DatasetBenchmarkError("verified share_id window summary is incomplete")
        windows.append({"window_days":int(item["window_days"]),
                        "verified_share_id_candidate_pairs":int(stable["candidate_pair_count"])})
    legal = payload["exact_legal_name_same_day_candidates"]
    return {
        "source":"ITMAhDIK/tsetmc-affinity-test-data",
        "source_semantics":"instrument-to-instrument co-holding research; not investor-to-investor labels",
        "source_workbook_count":int(payload["source_workbook_count"]),
        "eligible_observation_count":int(payload["eligible_observation_count"]),
        "distinct_composite_identities":int(payload["distinct_composite_identities"]),
        "distinct_instrument_count":int(payload["distinct_instrument_count"]),
        "distinct_instrument_family_count":int(payload["distinct_instrument_family_count"]),
        "verified_share_id_windows":windows,
        "exact_legal_name_candidate_pairs":int(legal.get("candidate_pair_count",0)),
        "legal_name_candidates_promoted_to_identity":False,
        "used_as_phase4_investor_graph":False,
    }

def main() -> None:
    parser=argparse.ArgumentParser(description="Validate the real 147-workbook benchmark contract")
    parser.add_argument("--report",required=True)
    args=parser.parse_args()
    print(json.dumps(load_dataset_benchmark(args.report),ensure_ascii=False,indent=2))

if __name__ == "__main__":
    main()
