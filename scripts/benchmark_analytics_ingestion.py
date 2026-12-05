#!/usr/bin/env python3
"""Synthetic PostgreSQL benchmark for Phase 1 Analytics ingestion.

Run only against a disposable Analytics database. No production data is read.
"""
from __future__ import annotations
import argparse
import json
import logging
import os
import platform
import re
import sys
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from analytics_service.ingestion import record_event_batch

DB_TRANSACTION_SAMPLES: list[float] = []

class DBTransactionCollector(logging.Handler):
    def emit(self, record):
        match = re.search(r"db_tx_ms=([0-9]+(?:\.[0-9]+)?)", record.getMessage())
        if match:
            DB_TRANSACTION_SAMPLES.append(float(match.group(1)))

def connect(dsn: str, expected_name: str):
    conn = psycopg.connect(dsn, row_factory=dict_row)
    actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
    if actual != expected_name:
        conn.close()
        raise RuntimeError(f"refusing benchmark against unexpected database {actual!r}")
    return conn

def create_actor(dsn: str, expected_name: str):
    user_id, session_id = uuid4(), uuid4()
    with connect(dsn, expected_name) as conn:
        conn.execute(
            """INSERT INTO analytics_consents
               (user_id,essential,product_analytics,consent_version)
               VALUES (%s,TRUE,TRUE,'v1')""", (user_id,)
        )
    return user_id, session_id

def build_batches(total: int, batch_size: int, instance_id):
    events = []
    for sequence in range(1, total + 1):
        events.append({
            "client_event_id": str(uuid4()),
            "event_schema_version": 1,
            "client_instance_id": str(instance_id),
            "client_sequence": sequence,
            "client_occurred_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "event_name": "page_view",
            "page_path": "/benchmark",
        })
    return [events[i:i + batch_size] for i in range(0, len(events), batch_size)]

def measure(label, batches, dsn, expected_name, user_id, session_id, workers=1):
    samples = []
    db_sample_start = len(DB_TRANSACTION_SAMPLES)
    failures = 0
    inserted = duplicates = rejected = 0
    def execute(batch):
        started = time.perf_counter()
        try:
            with connect(dsn, expected_name) as conn:
                result = record_event_batch(conn, user_id=user_id, session_id=session_id,
                                            consent_version="v1", events=batch)
            return (time.perf_counter() - started, result)
        except Exception:
            return (time.perf_counter() - started, None)
    started_all = time.perf_counter()
    if workers == 1:
        outcomes = [execute(batch) for batch in batches]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(execute, batches))
    wall = time.perf_counter() - started_all
    for latency, result in outcomes:
        samples.append(latency * 1000)
        if result is None:
            failures += 1
            continue
        inserted += result["inserted"]
        duplicates += result["duplicates"]
        rejected += result["rejected"]
    db_samples = DB_TRANSACTION_SAMPLES[db_sample_start:]
    def percentile(values, p):
        ordered = sorted(values)
        if not ordered:
            return 0.0
        index = min(len(ordered) - 1, max(0, int(round((p / 100) * (len(ordered) - 1)))))
        return round(ordered[index], 3)
    count = sum(len(batch) for batch in batches)
    return {
        "scenario": label, "requests": len(batches), "events": count, "workers": workers,
        "inserted": inserted, "duplicates": duplicates, "rejected": rejected,
        "failed_requests": failures, "throughput_events_per_second": round(count / wall, 2) if wall else 0,
        "latency_ms_p50": percentile(samples, 50), "latency_ms_p95": percentile(samples, 95),
        "latency_ms_p99": percentile(samples, 99),
        "db_transaction_ms_p50": percentile(db_samples, 50),
        "db_transaction_ms_p95": percentile(db_samples, 95),
        "db_transaction_ms_p99": percentile(db_samples, 99),
        "wall_seconds": round(wall, 3),
    }

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", type=int, default=1000)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if not 50 <= args.events <= 10000 or not 1 <= args.workers <= 16:
        raise SystemExit("--events must be 50..10000 and --workers 1..16")
    dsn = os.getenv("ANALYTICS_TEST_DATABASE_URL", "").strip()
    expected = os.getenv("ANALYTICS_TEST_DATABASE_NAME", "").strip()
    if not dsn or not expected:
        raise SystemExit("Set ANALYTICS_TEST_DATABASE_URL and ANALYTICS_TEST_DATABASE_NAME for a disposable database.")
    os.environ.setdefault("ANALYTICS_EVENTS_PER_MINUTE", "10000")
    with connect(dsn, expected) as conn:
        columns = conn.execute(
            """SELECT column_name FROM information_schema.columns
               WHERE table_schema='public' AND table_name='analytics_events'"""
        ).fetchall()
        available = {row["column_name"] for row in columns}
        required = {"client_instance_id", "client_sequence", "client_occurred_at",
                    "event_schema_version", "timestamp_validation_status",
                    "event_payload_hash", "event_order", "received_at"}
        if not required.issubset(available):
            raise SystemExit("Apply Analytics migrations before running the benchmark.")
    ingestion_logger = logging.getLogger("analytics_service.ingestion")
    ingestion_logger.setLevel(logging.INFO)
    collector = DBTransactionCollector()
    ingestion_logger.addHandler(collector)
    with connect(dsn, expected) as conn:
        postgres_version = conn.execute("SHOW server_version").fetchone()["server_version"]
    results = []

    user, session = create_actor(dsn, expected)
    single = build_batches(min(args.events, 1000), 1, uuid4())
    results.append(measure("single_event", single, dsn, expected, user, session))

    user, session = create_actor(dsn, expected)
    full_batches = build_batches(args.events, 50, uuid4())
    results.append(measure("full_batch", full_batches, dsn, expected, user, session))

    user, session = create_actor(dsn, expected)
    duplicate_batches = build_batches(args.events, 50, uuid4())
    seed_result = measure("duplicate_seed", duplicate_batches, dsn, expected, user, session)
    if seed_result["failed_requests"]:
        raise SystemExit("duplicate seed failed; benchmark is invalid")
    results.append(measure("duplicate_heavy", duplicate_batches, dsn, expected, user, session))

    user, session = create_actor(dsn, expected)
    mixed = build_batches(args.events, 50, uuid4())
    mixed = [
        [({**event, "private_test_field": "synthetic-invalid"} if index % 10 == 0 else event)
         for index, event in enumerate(batch)]
        for batch in mixed
    ]
    results.append(measure("mixed_valid_invalid", mixed, dsn, expected, user, session))

    user, session = create_actor(dsn, expected)
    concurrent_batches = build_batches(args.events, 50, uuid4())
    results.append(measure("concurrent_ingestion", concurrent_batches, dsn, expected,
                           user, session, workers=args.workers))

    try:
        import resource
        max_rss_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except Exception:
        max_rss_kb = None
    print(json.dumps({
        "database": expected, "postgres_version": postgres_version,
        "python_version": platform.python_version(), "platform": platform.platform(),
        "synthetic_events_per_scenario": args.events,
        "python_max_rss_kb": max_rss_kb, "results": results,
        "note": "Run only on a disposable Analytics PostgreSQL database; results are environment-specific."
    }, indent=2))
    ingestion_logger.removeHandler(collector)
    if any(item["failed_requests"] for item in results):
        raise SystemExit("one or more benchmark scenarios failed")

if __name__ == "__main__":
    main()
