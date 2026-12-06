"""Durable asynchronous worker for Phase 4 behavioral loop detection."""
from __future__ import annotations

import logging
import os
import socket
import time

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from analytics_service.loop_detection import (
    ALGORITHM_VERSION, NORMALIZATION_VERSION, POLICY_VERSION,
    DEFAULT_MAX_ENTRIES, detect_loops, loop_uuid, DetectionLimitExceeded,
)

LOG = logging.getLogger("tloomberg.analytics.loops")


def claim_job(conn, worker_id: str):
    with conn.transaction():
        job = conn.execute(
            """WITH candidate AS (
                 SELECT id FROM analytics_loop_detection_jobs
                 WHERE (status='pending' AND available_at<=now())
                    OR (status='running' AND lease_expires_at<now())
                 ORDER BY available_at,id FOR UPDATE SKIP LOCKED LIMIT 1
               )
               UPDATE analytics_loop_detection_jobs j
               SET status='running',attempts=j.attempts+1,lease_owner=%s,
                   lease_expires_at=now()+interval '120 seconds',updated_at=now()
               FROM candidate c WHERE j.id=c.id
               RETURNING j.id,j.analytics_session_id,j.source_generation,j.attempts""",
            (worker_id,),
        ).fetchone()
        if job:
            # Phase 5 may have attached old Phase 4 context to a finding.
            # Invalidate that derived projection before Phase 4 recomputes.
            conn.execute(
                "DELETE FROM analytics_friction_findings WHERE analytics_session_id=%s",
                (job["analytics_session_id"],),
            )
            conn.execute(
                """UPDATE analytics_friction_jobs
                   SET source_loop_generation=NULL,status='pending',available_at=now(),
                       lease_owner=NULL,lease_expires_at=NULL,last_error_code=NULL,updated_at=now()
                   WHERE analytics_session_id=%s""",
                (job["analytics_session_id"],),
            )
        return job


def _load_eligible_session(conn, session_id, max_entries):
    session = conn.execute(
        """SELECT s.id,s.user_id,s.identity_session_id,s.reconstruction_status,
                  s.reconstruction_version,s.event_count,c.processed_generation,
                  consent.product_analytics
           FROM analytics_sessions s
           JOIN analytics_reconstruction_checkpoints c
             ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
           LEFT JOIN analytics_consents consent ON consent.user_id=s.user_id
           WHERE s.id=%s""",
        (session_id,),
    ).fetchone()
    if not session:
        return None, []
    if not session["product_analytics"]:
        return session, []
    rows = conn.execute(
        """SELECT id,source_event_id,client_instance_id,event_name,page_key,tab_key,panel_key,
                  effective_event_time,timeline_position,chronology_status,sequence_gap_before,
                  client_sequence,entry_status
           FROM analytics_timeline_entries
           WHERE analytics_session_id=%s
           ORDER BY timeline_position,id LIMIT %s""",
        (session_id, max_entries + 1),
    ).fetchall()
    if len(rows) > max_entries:
        raise DetectionLimitExceeded("timeline_entry_limit_exceeded")
    return session, rows


def _persist(conn, job, session, rows, candidates):
    session_id = session["id"]
    with conn.transaction():
        # Consent is rechecked while holding a row lock immediately before writes.
        consent = conn.execute(
            "SELECT product_analytics FROM analytics_consents WHERE user_id=%s FOR SHARE",
            (session["user_id"],),
        ).fetchone()
        if not consent or not consent["product_analytics"]:
            conn.execute("DELETE FROM analytics_sessions WHERE id=%s", (session_id,))
            return "consent_inactive"

        checkpoint = conn.execute(
            """SELECT processed_generation FROM analytics_reconstruction_checkpoints
               WHERE user_id=%s AND identity_session_id=%s""",
            (session["user_id"], session["identity_session_id"]),
        ).fetchone()
        locked_job = conn.execute(
            """SELECT source_generation FROM analytics_loop_detection_jobs
               WHERE id=%s AND status='running' AND lease_owner=%s
                 AND lease_expires_at > clock_timestamp() FOR UPDATE""",
            (job["id"], job["lease_owner"]),
        ).fetchone()
        if (not checkpoint or not locked_job
                or int(checkpoint["processed_generation"]) != int(job["source_generation"])
                or int(locked_job["source_generation"]) != int(job["source_generation"])):
            if locked_job and checkpoint:
                conn.execute(
                    """UPDATE analytics_loop_detection_jobs
                       SET source_generation=%s,status='pending',available_at=now(),
                           lease_owner=NULL,lease_expires_at=NULL,updated_at=now()
                       WHERE id=%s""",
                    (checkpoint["processed_generation"], job["id"]),
                )
            return "stale_generation"

        # Replacement is atomic: readers see either the previous complete set or
        # the new complete set, never a partially materialized projection.
        conn.execute("DELETE FROM analytics_loop_detections WHERE analytics_session_id=%s", (session_id,))
        for candidate in candidates:
            loop_id = loop_uuid(str(session_id), candidate)
            starts = [occ[0].occurred_at for occ in candidate.occurrences]
            ends = [occ[-1].occurred_at for occ in candidate.occurrences]
            canonical = [state.canonical() for state in candidate.pattern]
            conn.execute(
                """INSERT INTO analytics_loop_detections
                   (loop_id,analytics_session_id,pattern_hash,canonical_pattern,pattern_length,
                    occurrence_count,first_observed_at,last_observed_at,total_elapsed_seconds,
                    average_cycle_duration_seconds,minimum_cycle_duration_seconds,
                    maximum_cycle_duration_seconds,duration_unavailable_reason,chronology_status,
                    classification,detection_algorithm_version,normalization_version,policy_version,
                    source_timeline_version,source_generation)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (loop_id,session_id,candidate.pattern_hash,Jsonb(canonical),len(candidate.pattern),
                 len(candidate.occurrences),min(starts) if all(starts) else None,
                 max(ends) if all(ends) else None,candidate.total_elapsed_seconds,
                 candidate.average_cycle_duration_seconds,candidate.minimum_cycle_duration_seconds,
                 candidate.maximum_cycle_duration_seconds,candidate.duration_unavailable_reason,
                 candidate.chronology_status,candidate.classification,ALGORITHM_VERSION,
                 NORMALIZATION_VERSION,POLICY_VERSION,session["reconstruction_version"],
                 job["source_generation"]),
            )
            for index, occurrence in enumerate(candidate.occurrences, 1):
                cur = conn.execute(
                    """INSERT INTO analytics_loop_occurrences
                       (loop_id,occurrence_index,start_timeline_entry_id,end_timeline_entry_id,started_at,ended_at)
                       VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                    (loop_id,index,occurrence[0].timeline_entry_id,
                     occurrence[-1].timeline_entry_id,occurrence[0].occurred_at,
                     occurrence[-1].occurred_at),
                )
                occurrence_id = cur.fetchone()["id"]
                for position, observation in enumerate(occurrence, 1):
                    conn.execute(
                        """INSERT INTO analytics_loop_occurrence_entries
                           (occurrence_id,timeline_entry_id,position_in_occurrence)
                           VALUES (%s,%s,%s)""",
                        (occurrence_id,observation.timeline_entry_id,position),
                    )
        completed = conn.execute(
            """UPDATE analytics_loop_detection_jobs
               SET status='completed',lease_owner=NULL,lease_expires_at=NULL,
                   last_error_code=NULL,updated_at=now()
               WHERE id=%s AND source_generation=%s AND status='running' AND lease_owner=%s
                 AND lease_expires_at > clock_timestamp()""",
            (job["id"],job["source_generation"],job["lease_owner"]),
        ).rowcount
        if completed != 1:
            raise RuntimeError("loop_detection_lease_lost_before_commit")
        # Re-run Phase 5 against the same timeline generation now that a
        # versioned Phase 4 projection has completed. Loop evidence is context only.
        conn.execute(
            """INSERT INTO analytics_friction_jobs
               (analytics_session_id,source_timeline_generation,source_loop_generation,status,available_at)
               VALUES (%s,%s,%s,'pending',now())
               ON CONFLICT(analytics_session_id) DO UPDATE SET
                 source_timeline_generation=EXCLUDED.source_timeline_generation,
                 source_loop_generation=EXCLUDED.source_loop_generation,
                 status='pending',available_at=now(),attempts=0,lease_owner=NULL,
                 lease_expires_at=NULL,last_error_code=NULL,updated_at=now()""",
            (session_id,job["source_generation"],job["source_generation"]),
        )
    return "completed"


def run_once(conn, worker_id="analytics-loop-worker", *, max_entries=None):
    limit = max_entries or int(os.getenv("ANALYTICS_LOOP_MAX_TIMELINE_ENTRIES", str(DEFAULT_MAX_ENTRIES)))
    if not 1 <= limit <= DEFAULT_MAX_ENTRIES:
        raise ValueError("ANALYTICS_LOOP_MAX_TIMELINE_ENTRIES must be between 1 and 100000")
    job = claim_job(conn, worker_id)
    if not job:
        return False
    job["lease_owner"] = worker_id
    started_at = time.perf_counter()
    try:
        with conn.transaction():
            session, rows = _load_eligible_session(conn, job["analytics_session_id"], limit)
        if session is None:
            return True
        if not session["product_analytics"]:
            with conn.transaction():
                conn.execute("DELETE FROM analytics_sessions WHERE id=%s", (job["analytics_session_id"],))
            return True
        if int(session["processed_generation"]) != int(job["source_generation"]):
            with conn.transaction():
                conn.execute(
                    """UPDATE analytics_loop_detection_jobs
                       SET source_generation=%s,status='pending',available_at=now(),
                           lease_owner=NULL,lease_expires_at=NULL,updated_at=now()
                       WHERE id=%s AND lease_owner=%s""",
                    (session["processed_generation"],job["id"],worker_id),
                )
            return True
        candidates = detect_loops(rows, max_entries=limit)
        result = _persist(conn, job, session, rows, candidates)
        LOG.info(
            "loop_detection_materialized entries=%d patterns=%d confirmed=%d candidate=%d ambiguous=%d incomplete=%d result=%s elapsed_seconds=%.6f",
            len(rows), len(candidates),
            sum(item.classification == "confirmed" for item in candidates),
            sum(item.classification == "candidate" for item in candidates),
            sum(item.classification == "ambiguous" for item in candidates),
            sum(item.classification == "incomplete" for item in candidates),
            result, time.perf_counter() - started_at,
        )
        return True
    except DetectionLimitExceeded as exc:
        LOG.warning("loop_detection_job_failed error_code=%s", str(exc)[:64])
        with conn.transaction():
            conn.execute(
                """UPDATE analytics_loop_detection_jobs SET status='failed',
                   last_error_code=%s,lease_owner=NULL,lease_expires_at=NULL,updated_at=now()
                   WHERE id=%s AND lease_owner=%s""",
                (str(exc)[:64],job["id"],worker_id),
            )
        return True
    except Exception:
        LOG.exception("loop_detection_job_retry error_code=loop_detection_failed")
        with conn.transaction():
            conn.execute(
                """UPDATE analytics_loop_detection_jobs
                   SET status=CASE WHEN attempts>=8 THEN 'failed' ELSE 'pending' END,
                       available_at=now()+(LEAST(300,power(2,LEAST(attempts,8))*interval '1 second')),
                       last_error_code='loop_detection_failed',lease_owner=NULL,
                       lease_expires_at=NULL,updated_at=now()
                   WHERE id=%s AND lease_owner=%s""",
                (job["id"],worker_id),
            )
        raise


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"))
    dsn=os.getenv("ANALYTICS_DATABASE_URL","").strip()
    expected=os.getenv("ANALYTICS_EXPECTED_DATABASE_NAME","").strip()
    if not dsn or not expected:
        raise RuntimeError("Analytics database URL and expected database name are required")
    params = conninfo_to_dict(dsn)
    hosts = [part.strip().lower() for part in params.get("host", "localhost").split(",") if part.strip()]
    remote = any(host not in {"localhost", "127.0.0.1", "::1"} for host in hosts)
    if remote and params.get("sslmode", "prefer").lower() != "verify-full":
        raise RuntimeError("Remote Analytics loop worker connections require sslmode=verify-full")
    if os.getenv("APP_ENV", "development").strip().lower() in {"prod", "production"}:
        if params.get("sslmode", "prefer").lower() != "verify-full":
            raise RuntimeError("Production Analytics loop worker connections require sslmode=verify-full")
    if expected in {
        os.getenv("SAAS_EXPECTED_DATABASE_NAME", "").strip(),
        os.getenv("IDENTITY_EXPECTED_DATABASE_NAME", "").strip(),
        os.getenv("COMMERCE_EXPECTED_DATABASE_NAME", "").strip(),
    }:
        raise RuntimeError("Analytics loop worker requires a dedicated Analytics database")
    interval=int(os.getenv("ANALYTICS_LOOP_POLL_SECONDS","3"))
    if not 1 <= interval <= 60:
        raise RuntimeError("ANALYTICS_LOOP_POLL_SECONDS must be between 1 and 60")
    worker_id=f"{socket.gethostname()}:{os.getpid()}"
    while True:
        try:
            with psycopg.connect(dsn,row_factory=dict_row,connect_timeout=5) as conn:
                actual=conn.execute("SELECT current_database() AS name").fetchone()["name"]
                if actual != expected:
                    raise RuntimeError("loop worker connected to an unexpected database")
                worked=run_once(conn,worker_id)
                if not worked:
                    time.sleep(interval)
        except Exception:
            LOG.exception("loop_detection_worker_iteration_failed")
            time.sleep(interval)


if __name__ == "__main__":
    main()
