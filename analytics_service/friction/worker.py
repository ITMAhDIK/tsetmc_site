"""Durable asynchronous worker for Phase 5 UX friction detection."""
from __future__ import annotations

import logging
import os
import socket
import threading
import time

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from analytics_service.friction.detector import (
    DEFAULT_MAX_ENTRIES, FrictionLimitExceeded, detect_friction,
)
from analytics_service.friction.taxonomy import (
    DETECTION_ALGORITHM_VERSION, POLICY_VERSION,
)

LOG = logging.getLogger("tloomberg.analytics.friction")
LEASE_SECONDS = 180  # Exceeds the detector hard limit plus PostgreSQL overhead.
LEASE_HEARTBEAT_SECONDS = max(5, LEASE_SECONDS // 3)


class _LeaseHeartbeat:
    """Renew a claimed job lease while database reads or detection are in progress.

    A separate PostgreSQL connection is required because the worker connection may
    be occupied by a long-running query. Renewal never resurrects an already-expired
    lease or changes ownership.
    """

    def __init__(self, conn, job, worker_id: str, *, interval_seconds=None):
        self.dsn = conn.info.dsn
        self.job_id = job["id"]
        self.worker_id = worker_id
        self.interval_seconds = (
            LEASE_HEARTBEAT_SECONDS if interval_seconds is None else interval_seconds
        )
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name=f"friction-lease-{worker_id}", daemon=True
        )

    def start(self):
        self._thread.start()

    def _run(self):
        try:
            with psycopg.connect(self.dsn, autocommit=True) as heartbeat_conn:
                while not self._stop.wait(self.interval_seconds):
                    renewed = heartbeat_conn.execute(
                        f"""UPDATE analytics_friction_jobs
                            SET lease_expires_at=now()+interval '{LEASE_SECONDS} seconds',
                                updated_at=now()
                            WHERE id=%s AND status='running' AND lease_owner=%s
                              AND lease_expires_at>now()""",
                        (self.job_id, self.worker_id),
                    ).rowcount
                    if renewed != 1:
                        LOG.warning(
                            "friction_detection_lease_lost job_id=%s worker_id=%s",
                            self.job_id, self.worker_id,
                        )
                        return
        except Exception:
            if not self._stop.is_set():
                LOG.exception(
                    "friction_detection_lease_heartbeat_failed job_id=%s",
                    self.job_id,
                )

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=max(2, self.interval_seconds + 1))


def claim_job(conn, worker_id: str):
    with conn.transaction():
        return conn.execute(
            f"""WITH candidate AS (
                 SELECT id FROM analytics_friction_jobs
                 WHERE (status='pending' AND available_at<=now())
                    OR (status='running' AND lease_expires_at<now())
                 ORDER BY available_at,id FOR UPDATE SKIP LOCKED LIMIT 1
               )
               UPDATE analytics_friction_jobs j
               SET status='running',attempts=j.attempts+1,lease_owner=%s,
                   lease_expires_at=now()+interval '{LEASE_SECONDS} seconds',updated_at=now()
               FROM candidate c WHERE j.id=c.id
               RETURNING j.id,j.analytics_session_id,j.source_timeline_generation,
                         j.source_loop_generation,j.attempts""",
            (worker_id,),
        ).fetchone()


def _load_valid_loop_intervals(conn, session, job):
    generation = job.get("source_loop_generation")
    if generation is None or int(generation) != int(session["processed_generation"]):
        return []
    rows = conn.execute(
        """SELECT d.loop_id,o.id AS occurrence_id,
                  (array_agg(DISTINCT te.client_instance_id))[1] AS client_instance_id,
                  MIN(te.client_sequence) AS start_sequence,
                  MAX(te.client_sequence) AS end_sequence,
                  d.source_generation
           FROM analytics_loop_detections d
           JOIN analytics_loop_detection_jobs lj
             ON lj.analytics_session_id=d.analytics_session_id
           JOIN analytics_reconstruction_checkpoints c
             ON c.user_id=%s AND c.identity_session_id=%s
           JOIN analytics_loop_occurrences o ON o.loop_id=d.loop_id
           JOIN analytics_loop_occurrence_entries oe ON oe.occurrence_id=o.id
           JOIN analytics_timeline_entries te ON te.id=oe.timeline_entry_id
           WHERE d.analytics_session_id=%s
             AND lj.status='completed'
             AND lj.source_generation=c.processed_generation
             AND c.processed_generation=%s
             AND d.source_generation=c.processed_generation
             AND d.source_timeline_version=%s
             AND d.detection_algorithm_version='behavioral-loop-v1'
             AND d.normalization_version='semantic-state-v1'
             AND d.policy_version='three-complete-occurrences-v1'
             AND d.classification='confirmed'
             AND d.chronology_status='trusted'
           GROUP BY d.loop_id,o.id,d.source_generation
           HAVING COUNT(DISTINCT te.client_instance_id)=1
              AND BOOL_AND(te.client_instance_id IS NOT NULL
                           AND te.client_sequence IS NOT NULL
                           AND te.chronology_status='trusted'
                           AND te.entry_status='observed'
                           AND NOT te.sequence_gap_before
                           AND te.event_name='tab_change')
           ORDER BY d.loop_id,o.id""",
        (session["user_id"], session["identity_session_id"], session["id"],
         int(generation), session["reconstruction_version"]),
    ).fetchall()
    return [{
        "loop_id": str(row["loop_id"]),
        "client_instance_id": str(row["client_instance_id"]),
        "start_sequence": int(row["start_sequence"]),
        "end_sequence": int(row["end_sequence"]),
        "source_generation": int(row["source_generation"]),
    } for row in rows]


def _load_session(conn, job, max_entries):
    session = conn.execute(
        """SELECT s.id,s.user_id,s.identity_session_id,s.reconstruction_status,
                  s.reconstruction_version,s.event_count,c.processed_generation,
                  consent.product_analytics
           FROM analytics_sessions s
           JOIN analytics_reconstruction_checkpoints c
             ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
           LEFT JOIN analytics_consents consent ON consent.user_id=s.user_id
           WHERE s.id=%s""",
        (job["analytics_session_id"],),
    ).fetchone()
    if not session:
        return None, [], []
    if not session["product_analytics"]:
        return session, [], []
    rows = conn.execute(
        """SELECT te.id,te.source_event_id,te.client_instance_id,te.event_name,
                  te.target_id,te.effective_event_time,te.timeline_position,
                  te.client_sequence,te.chronology_status,te.sequence_gap_before,
                  te.entry_status,e.metadata->>'source' AS metadata_source
           FROM analytics_timeline_entries te
           JOIN analytics_events e ON e.id=te.source_event_id
           WHERE te.analytics_session_id=%s
           ORDER BY te.client_instance_id,te.client_sequence,te.timeline_position
           LIMIT %s""",
        (job["analytics_session_id"], max_entries + 1),
    ).fetchall()
    if len(rows) > max_entries:
        raise FrictionLimitExceeded("timeline_entry_limit_exceeded")
    loops = _load_valid_loop_intervals(conn, session, job)
    return session, rows, loops


def _persist(conn, job, session, findings):
    session_id = session["id"]
    with conn.transaction():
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
            """SELECT source_timeline_generation,source_loop_generation
               FROM analytics_friction_jobs
               WHERE id=%s AND status='running' AND lease_owner=%s
                 AND lease_expires_at>now()
               FOR UPDATE""",
            (job["id"], job["lease_owner"]),
        ).fetchone()
        if not checkpoint or not locked_job:
            return "lease_or_source_changed"
        if (
            int(checkpoint["processed_generation"]) != int(job["source_timeline_generation"])
            or int(locked_job["source_timeline_generation"]) != int(job["source_timeline_generation"])
            or locked_job["source_loop_generation"] != job["source_loop_generation"]
        ):
            current_generation = int(checkpoint["processed_generation"])
            phase4 = conn.execute(
                """SELECT source_generation,status FROM analytics_loop_detection_jobs
                   WHERE analytics_session_id=%s""",
                (session_id,),
            ).fetchone()
            current_loop_generation = (
                current_generation if phase4 and phase4["status"] == "completed"
                and int(phase4["source_generation"]) == current_generation else None
            )
            conn.execute(
                """UPDATE analytics_friction_jobs
                   SET source_timeline_generation=%s,source_loop_generation=%s,
                       status='pending',available_at=now(),lease_owner=NULL,
                       lease_expires_at=NULL,last_error_code='stale_generation',
                       updated_at=now() WHERE id=%s AND lease_owner=%s""",
                (current_generation,current_loop_generation,job["id"],job["lease_owner"]),
            )
            return "stale_generation"

        # Atomic replacement: readers see the previous complete set or this one.
        conn.execute(
            "DELETE FROM analytics_friction_findings WHERE analytics_session_id=%s",
            (session_id,),
        )
        for finding in findings:
            evidence_count = len(finding.timeline_entry_ids) + len(finding.associated_loop_ids)
            conn.execute(
                """INSERT INTO analytics_friction_findings
                   (friction_id,analytics_session_id,finding_key,client_instance_id,signal_code,
                    target_id,classification,severity,first_observed_at,last_observed_at,
                    occurrence_count,evidence_count,evidence_completeness,
                    detection_algorithm_version,policy_version,source_timeline_generation,
                    source_loop_generation)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (finding.friction_id,session_id,finding.finding_key,finding.client_instance_id,
                 finding.signal_code,finding.target_id,finding.classification,finding.severity,
                 finding.first_observed_at,finding.last_observed_at,finding.occurrence_count,
                 evidence_count,finding.evidence_completeness,DETECTION_ALGORITHM_VERSION,
                 POLICY_VERSION,job["source_timeline_generation"],finding.source_loop_generation),
            )
            position = 1
            for timeline_entry_id in finding.timeline_entry_ids:
                conn.execute(
                    """INSERT INTO analytics_friction_evidence
                       (friction_id,evidence_type,timeline_entry_id,evidence_position)
                       VALUES (%s,'event',%s,%s)""",
                    (finding.friction_id,timeline_entry_id,position),
                )
                position += 1
            for loop_id in finding.associated_loop_ids:
                conn.execute(
                    """INSERT INTO analytics_friction_evidence
                       (friction_id,evidence_type,loop_id,evidence_position)
                       VALUES (%s,'loop',%s,%s)""",
                    (finding.friction_id,loop_id,position),
                )
                position += 1

        conn.execute(
            """UPDATE analytics_friction_jobs
               SET status='completed',lease_owner=NULL,lease_expires_at=NULL,
                   last_error_code=NULL,updated_at=now()
               WHERE id=%s AND source_timeline_generation=%s
                 AND source_loop_generation IS NOT DISTINCT FROM %s
                 AND status='running' AND lease_owner=%s""",
            (job["id"],job["source_timeline_generation"],job["source_loop_generation"],
             job["lease_owner"]),
        )
    return "completed"


def run_once(conn, worker_id="analytics-friction-worker", *, max_entries=None):
    limit = max_entries if max_entries is not None else int(
        os.getenv("ANALYTICS_FRICTION_MAX_TIMELINE_ENTRIES", str(DEFAULT_MAX_ENTRIES))
    )
    if not 1 <= limit <= DEFAULT_MAX_ENTRIES:
        raise ValueError("ANALYTICS_FRICTION_MAX_TIMELINE_ENTRIES must be between 1 and 100000")
    try:
        max_seconds = float(os.getenv("ANALYTICS_FRICTION_MAX_PROCESSING_SECONDS", "30"))
    except ValueError as exc:
        raise ValueError("ANALYTICS_FRICTION_MAX_PROCESSING_SECONDS must be numeric") from exc
    if not 0.1 <= max_seconds <= 120.0:
        raise ValueError("ANALYTICS_FRICTION_MAX_PROCESSING_SECONDS must be between 0.1 and 120")
    job = claim_job(conn, worker_id)
    if not job:
        return False
    job["lease_owner"] = worker_id
    started_at = time.perf_counter()
    heartbeat = _LeaseHeartbeat(conn, job, worker_id)
    heartbeat.start()
    try:
        with conn.transaction():
            session, rows, loops = _load_session(conn, job, limit)
        if session is None:
            return True
        if not session["product_analytics"]:
            with conn.transaction():
                conn.execute("DELETE FROM analytics_sessions WHERE id=%s", (job["analytics_session_id"],))
            return True
        if int(session["processed_generation"]) != int(job["source_timeline_generation"]):
            with conn.transaction():
                conn.execute(
                    """UPDATE analytics_friction_jobs
                       SET source_timeline_generation=%s,source_loop_generation=NULL,
                           status='pending',available_at=now(),lease_owner=NULL,
                           lease_expires_at=NULL,last_error_code='stale_timeline_generation',
                           updated_at=now() WHERE id=%s AND lease_owner=%s""",
                    (session["processed_generation"],job["id"],worker_id),
                )
            return True
        findings = detect_friction(
            rows, analytics_session_id=str(session["id"]), valid_loop_intervals=loops,
            max_entries=limit,max_processing_seconds=max_seconds,
        )
        result = _persist(conn, job, session, findings)
        LOG.info(
            "friction_detection_materialized entries=%d findings=%d associated_loops=%d result=%s elapsed_seconds=%.6f",
            len(rows),len(findings),sum(len(item.associated_loop_ids) for item in findings),
            result,time.perf_counter()-started_at,
        )
        return True
    except FrictionLimitExceeded as exc:
        LOG.warning("friction_detection_job_failed error_code=%s",str(exc)[:64])
        with conn.transaction():
            conn.execute(
                """UPDATE analytics_friction_jobs
                   SET status='failed',last_error_code=%s,lease_owner=NULL,
                       lease_expires_at=NULL,updated_at=now()
                   WHERE id=%s AND lease_owner=%s""",
                (str(exc)[:64],job["id"],worker_id),
            )
        return True
    except Exception:
        LOG.exception("friction_detection_job_retry error_code=friction_detection_failed")
        with conn.transaction():
            conn.execute(
                """UPDATE analytics_friction_jobs
                   SET status=CASE WHEN attempts>=8 THEN 'failed' ELSE 'pending' END,
                       available_at=now()+(LEAST(300,power(2,LEAST(attempts,8))*interval '1 second')),
                       last_error_code='friction_detection_failed',lease_owner=NULL,
                       lease_expires_at=NULL,updated_at=now()
                   WHERE id=%s AND lease_owner=%s""",
                (job["id"],worker_id),
            )
        raise
    finally:
        heartbeat.stop()


def _validate_connection(dsn):
    params = conninfo_to_dict(dsn)
    hosts = [part.strip().lower() for part in params.get("host","localhost").split(",") if part.strip()]
    remote = any(host not in {"localhost","127.0.0.1","::1"} for host in hosts)
    sslmode = params.get("sslmode","prefer").lower()
    production = os.getenv("APP_ENV","development").strip().lower() in {"prod","production"}
    if (remote or production) and sslmode != "verify-full":
        raise RuntimeError("Remote/production Analytics friction worker connections require sslmode=verify-full")


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"))
    dsn=os.getenv("ANALYTICS_DATABASE_URL","").strip()
    expected=os.getenv("ANALYTICS_EXPECTED_DATABASE_NAME","").strip()
    if not dsn or not expected:
        raise RuntimeError("Analytics database URL and expected database name are required")
    _validate_connection(dsn)
    if expected in {
        os.getenv("SAAS_EXPECTED_DATABASE_NAME","").strip(),
        os.getenv("IDENTITY_EXPECTED_DATABASE_NAME","").strip(),
        os.getenv("COMMERCE_EXPECTED_DATABASE_NAME","").strip(),
    }:
        raise RuntimeError("Analytics friction worker requires a dedicated Analytics database")
    try:
        interval=int(os.getenv("ANALYTICS_FRICTION_POLL_SECONDS","3"))
    except ValueError as exc:
        raise RuntimeError("ANALYTICS_FRICTION_POLL_SECONDS must be an integer") from exc
    if not 1 <= interval <= 60:
        raise RuntimeError("ANALYTICS_FRICTION_POLL_SECONDS must be between 1 and 60")
    worker_id=f"{socket.gethostname()}:{os.getpid()}"
    while True:
        try:
            with psycopg.connect(dsn,row_factory=dict_row,connect_timeout=5) as conn:
                actual=conn.execute("SELECT current_database() AS name").fetchone()["name"]
                if actual!=expected:
                    raise RuntimeError("friction worker connected to an unexpected database")
                worked=run_once(conn,worker_id)
                if not worked:
                    time.sleep(interval)
        except Exception:
            LOG.exception("friction_worker_iteration_failed")
            time.sleep(interval)


if __name__ == "__main__":
    main()
