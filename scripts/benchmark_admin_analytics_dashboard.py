#!/usr/bin/env python3
"""Benchmark Phase 7 aggregate dashboard queries on disposable PostgreSQL only."""
from __future__ import annotations

import json
import os
import platform
import time
from datetime import datetime, timedelta, timezone
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from analytics_service.admin_dashboard import (
    _aggregate_feature_values_sql,
    _base_population,
    aggregate_feature_values,
    present_metric,
)
from analytics_service.feature_store.worker import COMPUTATION_VERSION, _ensure_definitions

SIZES = (1_000, 10_000, 100_000)
FEATURE_KEY = "session_navigation_count"


class _RollbackBenchmark(Exception):
    pass


def _query_sql():
    return _aggregate_feature_values_sql(group_by_entity=False)


def _plan_summary(plan):
    root = plan.get("Plan", {})
    nodes = []

    def walk(node):
        nodes.append({
            "node_type": node.get("Node Type"),
            "actual_rows": node.get("Actual Rows"),
            "actual_loops": node.get("Actual Loops"),
            "shared_hit_blocks": node.get("Shared Hit Blocks"),
            "shared_read_blocks": node.get("Shared Read Blocks"),
            "temp_read_blocks": node.get("Temp Read Blocks"),
            "temp_written_blocks": node.get("Temp Written Blocks"),
        })
        for child in node.get("Plans", []):
            walk(child)

    if root:
        walk(root)
    return {
        "planning_time_ms": plan.get("Planning Time"),
        "execution_time_ms": plan.get("Execution Time"),
        "nodes": nodes,
    }


def _seed_size(conn, *, size: int, period_start: datetime):
    observation_end = period_start + timedelta(hours=12)
    window_end = period_start + timedelta(days=1)
    conn.execute(
        """CREATE TEMP TABLE IF NOT EXISTS phase7_dashboard_bench_sessions (
               user_id uuid NOT NULL,
               session_id uuid NOT NULL,
               period_start timestamptz NOT NULL,
               period_end timestamptz NOT NULL
           ) ON COMMIT DROP"""
    )
    conn.execute("TRUNCATE phase7_dashboard_bench_sessions")
    conn.execute(
        """INSERT INTO phase7_dashboard_bench_sessions(user_id,session_id,period_start,period_end)
           SELECT gen_random_uuid(),gen_random_uuid(),%s,%s
             FROM generate_series(1,%s)""",
        (period_start, observation_end, size),
    )
    conn.execute(
        """INSERT INTO analytics_sessions
           (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
            session_policy_version,reconstruction_status,reconstruction_version,event_count)
           SELECT session_id,user_id,gen_random_uuid(),period_start,
                  period_end,'ended_observed','phase7-dashboard-benchmark-v1',
                  'trusted','phase7-dashboard-benchmark-v1',3
             FROM phase7_dashboard_bench_sessions"""
    )
    conn.execute(
        """WITH inserted AS (
             INSERT INTO analytics_feature_materializations
               (owner_user_id,analytics_session_id,entity_scope,entity_id,
                observation_window_start,observation_window_end,knowledge_cutoff,
                source_generations,source_schema_versions,computation_version,
                materialization_version,data_quality,publication_status,computed_at,
                published_at,valid_from)
             SELECT user_id,session_id,'session',session_id::text,period_start,
                    period_end,period_end,
                    %s,%s,%s,1,%s,'published',
                    now(),now(),period_start
               FROM phase7_dashboard_bench_sessions
             RETURNING id
           )
           INSERT INTO analytics_feature_values
             (materialization_id,feature_key,definition_version,value,value_type,
              availability_status,reason_code,quality,source_generation_refs)
           SELECT id,%s,1,to_jsonb(1),'integer','available',NULL,%s,%s
             FROM inserted""",
        (
            Jsonb({"phase3_timeline": 1, "phase5_friction": 0}),
            Jsonb({"phase3_timeline": "phase7-dashboard-benchmark-v1"}),
            COMPUTATION_VERSION,
            Jsonb({"status": "valid"}),
            FEATURE_KEY,
            Jsonb({"status": "valid"}),
            Jsonb({"phase3_timeline": 1}),
        ),
    )
    return period_start, window_end


def run():
    dsn = os.getenv("ANALYTICS_TEST_DATABASE_URL", "").strip()
    expected = os.getenv("ANALYTICS_TEST_DATABASE_NAME", "").strip()
    if not dsn or not expected:
        raise SystemExit("ANALYTICS_TEST_DATABASE_URL and ANALYTICS_TEST_DATABASE_NAME are required")

    results = []
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != expected:
            raise SystemExit("refusing Phase 7 benchmark against an unexpected database")
        server_version = conn.execute("SHOW server_version").fetchone()["server_version"]
        try:
            with conn.transaction():
                conn.execute("SET LOCAL work_mem = '24MB'")
                conn.execute("SET LOCAL max_parallel_workers_per_gather = 0")
                _ensure_definitions(conn)
                for index, size in enumerate(SIZES):
                    period_start = datetime(2090, 1, 1, tzinfo=timezone.utc) + timedelta(days=index)
                    start, end = _seed_size(conn, size=size, period_start=period_start)
                    conn.execute("ANALYZE analytics_feature_materializations")
                    conn.execute("ANALYZE analytics_feature_values")

                    params = ("session", COMPUTATION_VERSION, start, end, [FEATURE_KEY])
                    explain = conn.execute(
                        "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + _query_sql(),
                        params,
                    ).fetchone()["QUERY PLAN"][0]

                    started = time.perf_counter()
                    rows = aggregate_feature_values(
                        conn, scope="session", feature_keys=(FEATURE_KEY,),
                        start=start, end=end,
                    )
                    elapsed_ms = (time.perf_counter() - started) * 1000
                    metric = present_metric(rows.get(FEATURE_KEY), feature_key=FEATURE_KEY)
                    population_started = time.perf_counter()
                    population = _base_population(conn, start=start, end=end)
                    population_elapsed_ms = (time.perf_counter() - population_started) * 1000
                    results.append({
                        "sessions_seeded": size,
                        "distinct_users": metric.get("distinct_users"),
                        "aggregate_value": metric.get("value"),
                        "query_elapsed_ms": round(elapsed_ms, 3),
                        "population_query_ms": round(population_elapsed_ms, 3),
                        "population_sessions": population.get("sessions"),
                        "population_users": population.get("users"),
                        "explain": _plan_summary(explain),
                    })
                raise _RollbackBenchmark()
        except _RollbackBenchmark:
            pass

    print(json.dumps({
        "database": expected,
        "postgres_version": server_version,
        "python_version": platform.python_version(),
        "runner_platform": platform.platform(),
        "benchmark": "Phase 7 current session Feature Store aggregate query",
        "scope": "disposable PostgreSQL; all synthetic rows rolled back",
        "results": results,
    }, indent=2, default=str))


if __name__ == "__main__":
    run()
