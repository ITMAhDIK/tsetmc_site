#!/usr/bin/env python3
"""Measure pure sector-index engine time and peak traced memory."""
from __future__ import annotations

import argparse
import json
import time
import tracemalloc
import sys
from pathlib import Path

REPOSITORY_ROOT = str(Path(__file__).resolve().parents[1])
if REPOSITORY_ROOT not in sys.path:
    sys.path.insert(0, REPOSITORY_ROOT)

from sector_index_service.engine.index_calculator import PriceObservation, calculate_price_indices
from sector_index_service.models.constituent import Constituent


def benchmark_size(size: int) -> dict:
    members = [Constituent(f"I{index:05d}", "BENCH", "2026-01-01") for index in range(size)]
    observations = []
    for index in range(size):
        code = f"I{index:05d}"
        observations.append(PriceObservation("2026-01-01", code, 100 + index / 100, 1_000, "BENCH"))
        observations.append(PriceObservation("2026-01-02", code, 100.5 + index / 100, 1_000, "BENCH"))
    tracemalloc.start()
    started = time.perf_counter()
    result = calculate_price_indices(
        "BENCH", observations, members, base_date="2026-01-01"
    )
    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "constituents": size,
        "sessions": 2,
        "elapsed_seconds": round(elapsed, 6),
        "peak_traced_memory_bytes": peak,
        "output_rows": sum(len(rows) for rows in result.values()),
        "input_fingerprint": result["BENCH:sector_cap_price"][0].input_fingerprint,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="output/sector_index_phase1_benchmark.json")
    args = parser.parse_args()
    report = {
        "algorithm_version": "1.1",
        "scope": "pure synthetic calculation; no database or network I/O",
        "benchmarks": [benchmark_size(size) for size in (10, 100, 500, 1000, 3000)],
    }
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
