#!/usr/bin/env python3
"""Synthetic detector-only benchmark for Phase 5; no production data or DB calls."""
from __future__ import annotations

import json
import os
import platform
import sys
import time
import tracemalloc
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from analytics_service.friction.detector import detect_friction
from analytics_service.semantic_registry import TARGET_IDS


def make_rows(size: int, mode: str):
    base = datetime(2026, 12, 5, tzinfo=timezone.utc)
    targets = sorted(TARGET_IDS)
    rows = []
    for index in range(size):
        within = index % 100
        repeated = mode == "high_friction" and within < 3
        sparse_click = mode == "low_friction" and within == 0
        is_click = repeated or sparse_click
        target = targets[(index // 100) % len(targets)]
        rows.append({
            "id": index + 1,
            "source_event_id": f"synthetic-{index + 1}",
            "client_instance_id": "synthetic-client",
            "client_sequence": index + 1,
            "timeline_position": index + 1,
            "event_name": "click" if is_click else "page_view",
            "target_id": target if is_click else None,
            "metadata_source": "user_action" if is_click else None,
            "effective_event_time": base + timedelta(seconds=index / 10),
            "chronology_status": "trusted",
            "sequence_gap_before": False,
            "entry_status": "observed",
        })
    return rows


def benchmark(size: int, mode: str):
    tracemalloc.start()
    rows = make_rows(size, mode)
    started = time.perf_counter()
    findings = detect_friction(
        rows, analytics_session_id="synthetic-benchmark-session", max_findings=5000,
    )
    elapsed = time.perf_counter() - started
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "entries": size, "mode": mode, "findings": len(findings),
        "elapsed_seconds": round(elapsed, 6),
        "throughput_entries_per_second": round(size / elapsed, 2) if elapsed else None,
        "peak_traced_memory_bytes_including_input": peak,
    }


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 1000, 10000, 100000])
    args = parser.parse_args()
    if any(size < 2 or size > 100000 for size in args.sizes):
        parser.error("sizes must be between 2 and 100000")
    results = [benchmark(size, mode) for size in args.sizes
               for mode in ("low_friction", "high_friction")]
    print(json.dumps({
        "benchmark": "phase5_synthetic_friction_detector",
        "algorithm_version": "ux-friction-v1",
        "policy_version": "repeated-click-burst-3-in-2s-v1",
        "environment": {
            "platform": platform.platform(), "python": platform.python_version(),
            "processor": platform.processor() or "unspecified", "cpu_count": os.cpu_count(),
        },
        "results": results,
        "interpretation": "Detector-only synthetic measurements; excludes PostgreSQL retrieval, worker leases, persistence and production network latency.",
    }, indent=2))


if __name__ == "__main__":
    main()
