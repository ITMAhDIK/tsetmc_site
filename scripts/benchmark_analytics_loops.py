#!/usr/bin/env python3
"""Synthetic bounded benchmark for the Phase 4 loop detector (not a capacity SLO)."""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
import tracemalloc
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Running a script by path sets sys.path[0] to scripts/, not the repository root.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analytics_service.loop_detection import detect_loops

PAGES = ("market", "stock_detail", "shareholders", "portfolio",
         "investor_history", "watchlist", "account", "admin")


def make_rows(size: int, mode: str):
    base = datetime(2026, 12, 5, tzinfo=timezone.utc)
    rows = []
    for index in range(size):
        if mode == "high_repetition":
            page = "market" if index % 2 == 0 else "stock_detail"
        else:
            page = PAGES[index % len(PAGES)]
        rows.append({
            "id": index + 1,
            "source_event_id": f"synthetic-{index + 1}",
            "client_instance_id": "benchmark-client",
            "client_sequence": index + 1,
            "event_name": "page_view",
            "page_key": page,
            "tab_key": None,
            "panel_key": None,
            "effective_event_time": base + timedelta(milliseconds=index * 100),
            "timeline_position": index + 1,
            "chronology_status": "trusted",
            "sequence_gap_before": False,
            "entry_status": "observed",
        })
    return rows


def benchmark(size: int, mode: str):
    # Include the materialized input timeline in peak memory, not just detector
    # allocations, so the reported peak is a more useful per-job estimate.
    tracemalloc.start()
    rows = make_rows(size, mode)
    started = time.perf_counter()
    candidates = detect_loops(rows, max_entries=100_000)
    elapsed = time.perf_counter() - started
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "size": size,
        "mode": mode,
        "elapsed_seconds": round(elapsed, 6),
        "throughput_entries_per_second": round(size / elapsed, 2) if elapsed else None,
        "peak_traced_memory_bytes": peak,
        "candidate_count": len(candidates),
        "classifications": {
            name: sum(item.classification == name for item in candidates)
            for name in ("candidate", "confirmed", "ambiguous", "incomplete")
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 1000, 10000, 100000])
    args = parser.parse_args()
    if any(size < 2 or size > 100_000 for size in args.sizes):
        parser.error("benchmark sizes must be between 2 and 100000")
    results = []
    for size in args.sizes:
        for mode in ("low_repetition", "high_repetition"):
            results.append(benchmark(size, mode))
    print(json.dumps({
        "benchmark": "synthetic_phase4_loop_detection",
        "algorithm_version": "behavioral-loop-v1",
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "processor": platform.processor() or "unspecified",
            "cpu_count": os.cpu_count(),
            "physical_memory_bytes": (
                os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
                if hasattr(os, "sysconf") else None
            ),
        },
        "pattern_length_limit": 8,
        "candidate_limit": 500,
        "work_unit_limit": 1_000_000,
        "results": results,
        "interpretation": "Synthetic Python-process measurements only; not production capacity or SLO evidence.",
    }, indent=2))


if __name__ == "__main__":
    main()
