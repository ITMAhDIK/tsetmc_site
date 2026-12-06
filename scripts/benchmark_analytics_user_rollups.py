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
                seed_started = time.perf_counter()
                with conn.transaction():
                    conn.execute("SET LOCAL session_replication_role='replica'")
                    conn.execute(
                        "DELETE FROM analytics_feature_materializations WHERE owner_user_id=%s AND entity_scope='user'",
                        (user_id,),
                    )
                    conn.execute("DELETE FROM analytics_user_feature_jobs WHERE user_id=%s", (user_id,))
                    conn.execute(
                        "DELETE FROM analytics_feature_jobs WHERE analytics_session_id IN "
                        "(SELECT id FROM analytics_sessions WHERE user_id=%s)",(user_id,),
                    )
                    conn.execute("DELETE FROM analytics_user_feature_contributions WHERE user_id=%s",(user_id,))
                    conn.execute("DELETE FROM analytics_reconstruction_checkpoints WHERE user_id=%s",(user_id,))
                    conn.execute("DELETE FROM analytics_sessions WHERE user_id=%s", (user_id,))
                    conn.execute("DELETE FROM analytics_user_feature_rollup_state WHERE user_id=%s",(user_id,))
                    conn.execute("DELETE FROM analytics_user_feature_dimension_members WHERE user_id=%s",(user_id,))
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
                        """INSERT INTO analytics_reconstruction_checkpoints
                           (user_id,identity_session_id,processed_generation,last_event_order,reconstruction_version)
                           SELECT user_id,identity_session_id,1,5,'journey-v1'
                           FROM analytics_sessions WHERE user_id=%s""",(user_id,),
                    )
                    conn.execute(
                        """INSERT INTO analytics_user_feature_contributions
                           (analytics_session_id,user_id,session_started_at,session_last_activity_at,session_start_day,
                            source_timeline_generation,source_friction_generation,event_count,page_keys,
                            tab_keys,panel_keys,feature_view_count,interaction_count,
                            repeated_click_candidate_count,friction_available,quality_status,updated_at)
                           SELECT id,user_id,started_at,last_activity_at,(started_at AT TIME ZONE 'UTC')::date,
                                  1,0,5,ARRAY['market','stock_detail']::text[],
                                  ARRAY['overview','holders']::text[],
                                  ARRAY['stock_overview_panel']::text[],
                                  1,2,0,FALSE,'valid',now()
                           FROM analytics_sessions WHERE user_id=%s""",(user_id,),
                    )
                    conn.execute(
                        """INSERT INTO analytics_user_feature_rollup_state
                           (user_id,session_count,event_count,feature_view_count,interaction_count,
                            repeated_click_candidate_count,friction_covered_session_count,partial_session_count,
                            max_timeline_generation,max_friction_generation)
                           SELECT user_id,count(*)::bigint,sum(event_count)::bigint,
                                  sum(feature_view_count)::bigint,sum(interaction_count)::bigint,
                                  sum(repeated_click_candidate_count)::bigint,
                                  count(*) FILTER (WHERE friction_available)::bigint,
                                  count(*) FILTER (WHERE quality_status<>'valid')::bigint,
                                  max(source_timeline_generation)::bigint,max(source_friction_generation)::bigint
                           FROM analytics_user_feature_contributions WHERE user_id=%s GROUP BY user_id""",
                        (user_id,),
                    )
                    conn.execute(
                        """INSERT INTO analytics_user_feature_dimension_members
                           (user_id,dimension,dimension_value,reference_count)
                           SELECT user_id,dimension,dimension_value,count(*)::bigint
                           FROM (
                             SELECT user_id,'page'::varchar AS dimension,value AS dimension_value
                               FROM analytics_user_feature_contributions c CROSS JOIN LATERAL unnest(c.page_keys) AS x(value)
                             UNION ALL
                             SELECT user_id,'tab'::varchar,value FROM analytics_user_feature_contributions c
                               CROSS JOIN LATERAL unnest(c.tab_keys) AS x(value)
                             UNION ALL
                             SELECT user_id,'panel'::varchar,value FROM analytics_user_feature_contributions c
                               CROSS JOIN LATERAL unnest(c.panel_keys) AS x(value)
                             UNION ALL
                             SELECT user_id,'session_start_day'::varchar,session_start_day::text
                               FROM analytics_user_feature_contributions
                           ) dimensions WHERE user_id=%s GROUP BY user_id,dimension,dimension_value""",
                        (user_id,),
                    )
                    conn.execute("SET LOCAL session_replication_role='origin'")
                    conn.execute(
                        """INSERT INTO analytics_user_feature_jobs(user_id,requested_generation,status)
                           VALUES (%s,1,'pending')""",
                        (user_id,),
                    )
                seed_elapsed = time.perf_counter() - seed_started
                job = claim_user_job(conn, f"phase6-benchmark-{size}", user_id=user_id)
                if not job:
                    raise RuntimeError(f"could_not_claim_user_rollup_{size}")
                claimed_state = conn.execute(
                    """SELECT user_id,requested_generation,completed_generation,status,lease_owner,
                              lease_expires_at,last_error_code
                       FROM analytics_user_feature_jobs WHERE user_id=%s""",
                    (job["user_id"],),
                ).fetchone()
                conn.commit()
                started = time.perf_counter()
                owner = f"phase6-benchmark-{size}"
                if not process_user_job(conn, job, owner):
                    diagnostics = {
                        "claimed_job": {
                            "user_id": str(job["user_id"]),
                            "target_user_id": str(user_id),
                            "requested_generation": job["requested_generation"],
                            "status": job["status"],
                            "lease_owner": job["lease_owner"],
                            "owner_argument": owner,
                            "row_immediately_after_claim": claimed_state,
                        },
                        "job_triggers": conn.execute(
                            """SELECT tgname,pg_get_triggerdef(oid) AS definition
                               FROM pg_trigger
                               WHERE tgrelid='analytics_user_feature_jobs'::regclass AND NOT tgisinternal
                               ORDER BY tgname"""
                        ).fetchall(),
                        "job": conn.execute(
                            "SELECT requested_generation,completed_generation,status,lease_owner,lease_expires_at,last_error_code "
                            "FROM analytics_user_feature_jobs WHERE user_id=%s", (user_id,)
                        ).fetchone(),
                        "contributions": conn.execute(
                            "SELECT count(*)::bigint AS n FROM analytics_user_feature_contributions WHERE user_id=%s",
                            (user_id,),
                        ).fetchone(),
                        "checkpoints": conn.execute(
                            "SELECT count(*)::bigint AS n FROM analytics_reconstruction_checkpoints WHERE user_id=%s",
                            (user_id,),
                        ).fetchone(),
                        "rollup_state": conn.execute(
                            "SELECT session_count,event_count FROM analytics_user_feature_rollup_state WHERE user_id=%s",
                            (user_id,),
                        ).fetchone(),
                        "consent": conn.execute(
                            "SELECT product_analytics FROM analytics_consents WHERE user_id=%s", (user_id,)
                        ).fetchone(),
                        "pending_reconstruction": conn.execute(
                            "SELECT EXISTS(SELECT 1 FROM analytics_reconstruction_jobs WHERE user_id=%s "
                            "AND status IN ('pending','running','failed')) AS pending", (user_id,)
                        ).fetchone(),
                    }
                    raise RuntimeError(
                        f"user_rollup_not_published_{size}: "
                        + json.dumps(diagnostics, default=str, sort_keys=True)
                    )
                elapsed = time.perf_counter() - started
                aggregate_plan = _plan(conn, aggregate_query, user_id)
                distinct_plan = _plan(conn, distinct_query, user_id)
                results.append({
                    "sessions": size,
                    "seed_elapsed_seconds": round(seed_elapsed, 6),
                    "rollup_elapsed_seconds": round(elapsed, 6),
                    "aggregate_query": aggregate_plan,
                    "distinct_page_query": distinct_plan,
                })
                conn.commit()
        finally:
            with conn.transaction():
                conn.execute("SET LOCAL session_replication_role='replica'")
                conn.execute("DELETE FROM analytics_feature_materializations WHERE owner_user_id=%s", (user_id,))
                conn.execute("DELETE FROM analytics_user_feature_jobs WHERE user_id=%s", (user_id,))
                conn.execute(
                    "DELETE FROM analytics_feature_jobs WHERE analytics_session_id IN "
                    "(SELECT id FROM analytics_sessions WHERE user_id=%s)",(user_id,),
                )
                conn.execute("DELETE FROM analytics_user_feature_contributions WHERE user_id=%s",(user_id,))
                conn.execute("DELETE FROM analytics_reconstruction_checkpoints WHERE user_id=%s",(user_id,))
                conn.execute("DELETE FROM analytics_sessions WHERE user_id=%s", (user_id,))
                conn.execute("DELETE FROM analytics_user_feature_rollup_state WHERE user_id=%s",(user_id,))
                conn.execute("DELETE FROM analytics_user_feature_dimension_members WHERE user_id=%s",(user_id,))
                conn.execute("DELETE FROM analytics_consents WHERE user_id=%s", (user_id,))
    print(json.dumps({
        "database": expected,
        "database_engine": "PostgreSQL",
        "sizes": list(SIZES),
        "results": results,
    }, default=str, separators=(",", ":")))


if __name__ == "__main__":
    run()
