#!/usr/bin/env python3
"""Benchmark the Phase 6 longitudinal user rollup on disposable PostgreSQL."""
from __future__ import annotations

import json
import os
import time
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from analytics_service.feature_store.user_rollups import claim_user_job, process_user_job

SIZES = (100, 1_000, 10_000, 100_000)


def _plan(conn, query, user_id):
    payload = conn.execute(
        "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query,
        (user_id,),
    ).fetchone()["QUERY PLAN"][0]
    return {
        "planning_time_ms": payload.get("Planning Time"),
        "execution_time_ms": payload.get("Execution Time"),
        "plan": payload.get("Plan"),
    }


def run():
    dsn = os.getenv("ANALYTICS_TEST_DATABASE_URL", "").strip()
    expected = os.getenv("ANALYTICS_TEST_DATABASE_NAME", "").strip()
    if not dsn or not expected:
        raise SystemExit("ANALYTICS_TEST_DATABASE_URL and ANALYTICS_TEST_DATABASE_NAME are required")
    user_id = uuid4()
    results = []
    aggregate_query = """SELECT session_count,event_count,feature_view_count,interaction_count,
                                repeated_click_candidate_count,friction_covered_session_count,
                                partial_session_count
                         FROM analytics_user_feature_rollup_state WHERE user_id=%s"""
    distinct_query = """SELECT count(*)::bigint
                        FROM analytics_user_feature_dimension_members
                        WHERE user_id=%s AND dimension='page'"""
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if actual != expected:
            raise SystemExit("refusing benchmark against an unexpected database")
        conn.execute(
            """INSERT INTO analytics_consents(user_id,essential,product_analytics,consent_version,updated_at)
               VALUES (%s,TRUE,TRUE,'benchmark-v1',now())""",
            (user_id,),
        )
        conn.commit()
        try:
            for size in SIZES:
                with conn.transaction():
                    conn.execute(
                        "DELETE FROM analytics_feature_materializations WHERE owner_user_id=%s AND entity_scope='user'",
                        (user_id,),
                    )
                    conn.execute("DELETE FROM analytics_user_feature_rollup_state WHERE user_id=%s",(user_id,))
                    conn.execute("DELETE FROM analytics_user_feature_dimension_members WHERE user_id=%s",(user_id,))
                    conn.execute("DELETE FROM analytics_user_feature_jobs WHERE user_id=%s", (user_id,))
                    conn.execute("DELETE FROM analytics_sessions WHERE user_id=%s", (user_id,))
                    conn.execute(
                        """INSERT INTO analytics_sessions
                           (id,user_id,identity_session_id,started_at,last_activity_at,session_status,
                            session_policy_version,reconstruction_status,reconstruction_version,event_count)
                           SELECT gen_random_uuid(),%s,gen_random_uuid(),
                                  now()-make_interval(secs=>g),now()-make_interval(secs=>g)+interval '30 seconds',
                                  'ended_observed','identity-session-v1/no-inactivity-timeout',
                                  'trusted','journey-v1',5
                           FROM generate_series(1,%s) AS series(g)""",
                        (user_id,size),
                    )
                    conn.execute(
                        """INSERT INTO analytics_user_feature_contributions
                           (analytics_session_id,user_id,session_started_at,session_last_activity_at,
                            source_timeline_generation,source_friction_generation,event_count,page_keys,
                            tab_keys,panel_keys,feature_view_count,interaction_count,
                            repeated_click_candidate_count,friction_available,quality_status,updated_at)
                           SELECT id,user_id,started_at,last_activity_at,1,1,5,
                                  ARRAY['market','stock_detail']::text[],
                                  ARRAY['overview','holders']::text[],
                                  ARRAY['stock_overview_panel']::text[],
                                  1,2,1,TRUE,'valid',now()
                           FROM analytics_sessions WHERE user_id=%s""",
                        (user_id,),
                    )
                    conn.execute(
                        """INSERT INTO analytics_user_feature_jobs(user_id,requested_generation,status)
                           VALUES (%s,1,'pending')""",
                        (user_id,),
                    )
                job = claim_user_job(conn, f"phase6-benchmark-{size}")
                if not job:
                    raise RuntimeError(f"could_not_claim_user_rollup_{size}")
                started = time.perf_counter()
                if not process_user_job(conn, job, f"phase6-benchmark-{size}"):
                    raise RuntimeError(f"user_rollup_not_published_{size}")
                elapsed = time.perf_counter() - started
                aggregate_plan = _plan(conn, aggregate_query, user_id)
                distinct_plan = _plan(conn, distinct_query, user_id)
                results.append({
                    "sessions": size,
                    "rollup_elapsed_seconds": round(elapsed, 6),
                    "aggregate_query": aggregate_plan,
                    "distinct_page_query": distinct_plan,
                })
                conn.commit()
        finally:
            with conn.transaction():
                conn.execute("DELETE FROM analytics_feature_materializations WHERE owner_user_id=%s", (user_id,))
                conn.execute("DELETE FROM analytics_user_feature_jobs WHERE user_id=%s", (user_id,))
                conn.execute("DELETE FROM analytics_user_feature_rollup_state WHERE user_id=%s",(user_id,))
                conn.execute("DELETE FROM analytics_user_feature_dimension_members WHERE user_id=%s",(user_id,))
                conn.execute("DELETE FROM analytics_sessions WHERE user_id=%s", (user_id,))
                conn.execute("DELETE FROM analytics_consents WHERE user_id=%s", (user_id,))
    print(json.dumps({
        "database": expected,
        "database_engine": "PostgreSQL",
        "sizes": list(SIZES),
        "results": results,
    }, default=str, separators=(",", ":")))


if __name__ == "__main__":
    run()
