#!/usr/bin/env python3
"""PostgreSQL reconstruction benchmark for Phase 3.

Runs only against a disposable Analytics test database. Measures projection
throughput, Python peak memory, SQL execute calls, indexed retrieval latency,
and a late-arrival rebuild at 1k/10k/100k total events.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import statistics
import time
import tracemalloc
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from analytics_service.timeline import analytics_session_id, reconstruct_identity_session


class CountingConnection:
    """Count SQL execute calls made by the projection and downstream enqueue path."""
    def __init__(self, connection):
        self.connection = connection
        self.execute_calls = 0

    def execute(self, *args, **kwargs):
        self.execute_calls += 1
        return self.connection.execute(*args, **kwargs)

    def __getattr__(self, name):
        return getattr(self.connection, name)


def connect(dsn: str, expected_name: str):
    conn = psycopg.connect(dsn, row_factory=dict_row)
    actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
    if actual != expected_name:
        conn.close()
        raise RuntimeError(f"refusing benchmark against unexpected database {actual!r}")
    return conn


def percentile(values, p):
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, int(round((p / 100) * (len(ordered) - 1)))))
    return round(ordered[index], 3)


def seed_events(conn, *, user_id, identity_session_id, instance_id, navigation_id,
                base_time, count):
    if count <= 0:
        return
    conn.execute(
        """INSERT INTO analytics_events
           (user_id,session_id,event_name,page_path,page_key,navigation_id,
            occurred_at,received_at,client_event_id,client_instance_id,
            client_sequence,client_occurred_at,event_schema_version,
            timestamp_validation_status,event_payload_hash,event_payload_hash_version)
           SELECT %s,%s,'page_view','/phase3-benchmark','market',%s,
                  %s + g * interval '1 millisecond',now(),gen_random_uuid(),%s,
                  g,%s + g * interval '1 millisecond',1,'trusted',
                  repeat(md5(g::text),2),1
           FROM generate_series(1,%s) AS g""",
        (user_id, identity_session_id, navigation_id, base_time,
         instance_id, base_time, count),
    )


def measure_reconstruction(conn, *, user_id, identity_session_id, generation, max_events):
    counted = CountingConnection(conn)
    tracemalloc.start()
    started = time.perf_counter()
    result = reconstruct_identity_session(
        counted, user_id=user_id, identity_session_id=identity_session_id,
        generation=generation, max_events=max_events,
    )
    elapsed = time.perf_counter() - started
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {
        "event_count": result["event_count"],
        "status": result["status"],
        "wall_seconds": round(elapsed, 4),
        "events_per_second": round(result["event_count"] / elapsed, 2) if elapsed else 0,
        "sql_execute_calls": counted.execute_calls,
        "python_peak_mib": round(peak_bytes / (1024 * 1024), 2),
    }


def retrieval_metrics(conn, session_id):
    sql = """SELECT timeline_position,source_event_id,event_name,effective_event_time
             FROM analytics_timeline_entries
             WHERE analytics_session_id=%s
             ORDER BY timeline_position LIMIT 1000"""
    samples = []
    for _ in range(20):
        started = time.perf_counter()
        rows = conn.execute(sql, (session_id,)).fetchall()
        samples.append((time.perf_counter() - started) * 1000)
        if not rows:
            raise RuntimeError("timeline retrieval returned no rows")
    plan = conn.execute(
        """EXPLAIN (ANALYZE,BUFFERS,FORMAT JSON)
           SELECT timeline_position,source_event_id,event_name,effective_event_time
           FROM analytics_timeline_entries
           WHERE analytics_session_id=%s
           ORDER BY timeline_position LIMIT 1000""",
        (session_id,),
    ).fetchone()["QUERY PLAN"][0]["Plan"]
    return {
        "p50_ms": percentile(samples, 50),
        "p95_ms": percentile(samples, 95),
        "p99_ms": percentile(samples, 99),
        "rows_returned": 1000,
        "plan_node": plan.get("Node Type"),
        "plan_actual_total_ms": round(float(plan.get("Actual Total Time", 0)), 3),
        "shared_hit_blocks": plan.get("Shared Hit Blocks", 0),
        "shared_read_blocks": plan.get("Shared Read Blocks", 0),
    }


def benchmark_size(conn, size):
    user_id, identity_session_id = uuid4(), uuid4()
    instance_id, navigation_id = uuid4(), uuid4()
    base_time = datetime.now(timezone.utc) - timedelta(days=2)
    conn.execute(
        """INSERT INTO analytics_consents
           (user_id,essential,product_analytics,consent_version)
           VALUES (%s,TRUE,TRUE,'phase3-benchmark-v1')""",
        (user_id,),
    )
    seed_events(
        conn, user_id=user_id, identity_session_id=identity_session_id,
        instance_id=instance_id, navigation_id=navigation_id,
        base_time=base_time, count=size - 1,
    )
    conn.commit()

    first = measure_reconstruction(
        conn, user_id=user_id, identity_session_id=identity_session_id,
        generation=1, max_events=size,
    )
    session_id = analytics_session_id(user_id, identity_session_id)
    conn.execute(
        """INSERT INTO analytics_events
           (user_id,session_id,event_name,page_path,page_key,navigation_id,
            occurred_at,received_at,client_event_id,client_instance_id,
            client_sequence,client_occurred_at,event_schema_version,
            timestamp_validation_status,event_payload_hash,event_payload_hash_version)
           VALUES (%s,%s,'page_view','/phase3-benchmark','market',%s,
                   %s,now(),%s,%s,%s,%s,1,'trusted',%s,1)""",
        (user_id, identity_session_id, navigation_id, base_time - timedelta(seconds=1),
         uuid4(), instance_id, size, base_time - timedelta(seconds=1),
         "f" * 64),
    )
    conn.commit()
    replay = measure_reconstruction(
        conn, user_id=user_id, identity_session_id=identity_session_id,
        generation=2, max_events=size,
    )
    stored = conn.execute(
        "SELECT count(*) AS n FROM analytics_timeline_entries WHERE analytics_session_id=%s",
        (session_id,),
    ).fetchone()["n"]
    if stored != size or replay["event_count"] != size:
        raise RuntimeError(f"size={size}: expected {size} timeline rows, got {stored}")
    retrieval = retrieval_metrics(conn, session_id)
    return {
        "target_events": size,
        "initial_reconstruction": first,
        "late_arrival_replay": replay,
        "retrieval": retrieval,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", nargs="+", type=int, default=[1000, 10000, 100000])
    args = parser.parse_args()
    if not args.sizes or any(size not in {1000, 10000, 100000} for size in args.sizes):
        raise SystemExit("--sizes accepts only 1000, 10000, and 100000")
    dsn = os.getenv("ANALYTICS_TEST_DATABASE_URL", "").strip()
    expected = os.getenv("ANALYTICS_TEST_DATABASE_NAME", "").strip()
    if not dsn or not expected or "test" not in expected.lower():
        raise SystemExit("Set ANALYTICS_TEST_DATABASE_URL and a disposable *_test database name.")
    with connect(dsn, expected) as conn:
        version = conn.execute("SHOW server_version").fetchone()["server_version"]
        required = conn.execute(
            """SELECT column_name FROM information_schema.columns
               WHERE table_schema='public' AND table_name='analytics_events'"""
        ).fetchall()
        columns = {row["column_name"] for row in required}
        needed = {
            "client_instance_id", "client_sequence", "client_occurred_at",
            "event_schema_version", "timestamp_validation_status",
            "event_payload_hash", "event_payload_hash_version", "navigation_id",
        }
        if not needed.issubset(columns):
            raise SystemExit("Apply Analytics event-time and Phase 3 migrations first.")
        results = [benchmark_size(conn, size) for size in args.sizes]
    print(json.dumps({
        "database": expected,
        "postgres_version": version,
        "python_version": platform.python_version(),
        "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "results": results,
        "note": "Synthetic PostgreSQL measurements; not a production capacity guarantee.",
    }, indent=2))


if __name__ == "__main__":
    main()
