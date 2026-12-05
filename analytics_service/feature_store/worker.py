"""Durable Phase 6 worker; consumes only Phase 3 and validated Phase 5 projections."""
from __future__ import annotations

import logging
import os
import socket
import threading
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from analytics_service.feature_store.calculator import (
    calculate_session_features, calculate_semantic_scope_features,
)
from analytics_service.feature_store.registry import FEATURE_DEFINITIONS, list_definitions
from analytics_service.feature_store.user_rollups import (
    upsert_session_contribution, claim_user_job, process_user_job,
)

LOG = logging.getLogger("tloomberg.analytics.features")
COMPUTATION_VERSION = "behavioral-feature-store-v1"
HEARTBEAT_SECONDS = 60
MAX_TIMELINE_ROWS = 100_000
MAX_RETRIES = 5


class FeatureSourceStale(RuntimeError):
    pass


class LeaseHeartbeat:
    def __init__(self, dsn, job_id, owner, table="analytics_feature_jobs"):
        if table not in {"analytics_feature_jobs", "analytics_user_feature_jobs"}:
            raise ValueError("invalid_heartbeat_table")
        self.dsn, self.job_id, self.owner, self.table = dsn, job_id, owner, table
        self.key_column = "id" if table == "analytics_feature_jobs" else "user_id"
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def _run(self):
        try:
            with psycopg.connect(self.dsn, autocommit=True) as conn:
                while not self.stop_event.wait(HEARTBEAT_SECONDS):
                    changed = conn.execute(
                        f"""UPDATE {self.table}
                           SET lease_expires_at=now()+interval '180 seconds',updated_at=now()
                           WHERE {self.key_column}=%s AND status='running' AND lease_owner=%s
                             AND lease_expires_at>now()""",
                        (self.job_id, self.owner),
                    ).rowcount
                    if changed != 1:
                        LOG.warning("feature_job_lease_lost job_id=%s", self.job_id)
                        return
        except Exception:
            if not self.stop_event.is_set():
                LOG.exception("feature_job_heartbeat_failed job_id=%s", self.job_id)

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=HEARTBEAT_SECONDS + 2)


def enqueue_pending_jobs(conn, *, limit=100):
    if not 1 <= limit <= 1000:
        raise ValueError("invalid_enqueue_limit")
    rows = conn.execute(
        """SELECT s.id,c.processed_generation,
                  COALESCE(f.source_timeline_generation,0) AS friction_generation
           FROM analytics_sessions s
           JOIN analytics_reconstruction_checkpoints c
             ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
           JOIN analytics_consents co ON co.user_id=s.user_id AND co.product_analytics=TRUE
           LEFT JOIN analytics_friction_jobs f
             ON f.analytics_session_id=s.id AND f.status='completed'
            AND f.source_timeline_generation=c.processed_generation
           LEFT JOIN analytics_feature_jobs j
             ON j.analytics_session_id=s.id
            AND j.source_timeline_generation=c.processed_generation
            AND j.source_friction_generation=COALESCE(f.source_timeline_generation,0)
            AND j.computation_version=%s
           WHERE c.processed_generation > 0 AND j.id IS NULL
           ORDER BY s.started_at,s.id LIMIT %s""",
        (COMPUTATION_VERSION, limit),
    ).fetchall()
    created = 0
    with conn.transaction():
        for row in rows:
            created += conn.execute(
                """INSERT INTO analytics_feature_jobs
                   (analytics_session_id,source_timeline_generation,source_friction_generation,computation_version)
                   VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                (row["id"], row["processed_generation"], row["friction_generation"], COMPUTATION_VERSION),
            ).rowcount
    return created


def claim_job(conn, owner):
    with conn.transaction():
        return conn.execute(
            """WITH candidate AS (
                 SELECT id FROM analytics_feature_jobs
                 WHERE (status='pending' AND available_at<=now())
                    OR (status='running' AND lease_expires_at<now())
                 ORDER BY available_at,id FOR UPDATE SKIP LOCKED LIMIT 1
               )
               UPDATE analytics_feature_jobs j
               SET status='running',attempts=j.attempts+1,lease_owner=%s,
                   lease_expires_at=now()+interval '180 seconds',updated_at=now()
               FROM candidate c WHERE j.id=c.id
               RETURNING j.*""",
            (owner,),
        ).fetchone()


def _load_source(conn, job):
    session = conn.execute(
        """SELECT s.*,c.processed_generation,co.product_analytics
           FROM analytics_sessions s
           JOIN analytics_reconstruction_checkpoints c
             ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
           JOIN analytics_consents co ON co.user_id=s.user_id
           WHERE s.id=%s""",
        (job["analytics_session_id"],),
    ).fetchone()
    if not session:
        return None, []
    if int(session["processed_generation"]) != int(job["source_timeline_generation"]):
        raise FeatureSourceStale("timeline_generation_changed")
    rows = conn.execute(
        """SELECT id,source_event_id,client_instance_id,event_name,page_key,tab_key,
                  panel_key,target_id,effective_event_time,received_at,event_order,
                  client_sequence,chronology_status,entry_status
           FROM analytics_timeline_entries
           WHERE analytics_session_id=%s
           ORDER BY effective_event_time,received_at,event_order,id LIMIT %s""",
        (job["analytics_session_id"], MAX_TIMELINE_ROWS + 1),
    ).fetchall()
    if len(rows) > MAX_TIMELINE_ROWS:
        raise ValueError("timeline_entry_limit_exceeded")
    if len(rows) != int(session["event_count"]):
        raise FeatureSourceStale("timeline_projection_incomplete")
    return session, rows


def _definition_payload(definition):
    return {
        "feature_key": definition["feature_key"], "feature_group": definition["feature_group"],
        "entity_scope": definition["entity_scope"], "data_type": definition["data_type"],
        "description": definition["description"],
        "calculation_definition": definition["calculation_definition"],
        "source_requirements": definition["source_requirements"],
        "time_window": definition["time_window"],
        "aggregation_method": definition["aggregation_method"],
        "nullable": definition["nullable"], "availability_policy": definition["availability_policy"],
        "privacy_classification": definition["privacy_classification"],
    }


def _ensure_definitions(conn):
    for definition in list_definitions():
        conn.execute(
            """INSERT INTO analytics_feature_definitions
               (feature_key,definition_version,feature_group,entity_scope,data_type,definition,
                algorithm_version,source_schema_versions,introduced_at,deprecated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (feature_key,definition_version) DO NOTHING""",
            (definition["feature_key"],definition["definition_version"],definition["feature_group"],
             definition["entity_scope"],definition["data_type"],Jsonb(_definition_payload(definition)),
             definition["algorithm_version"],Jsonb({"phase3_timeline":"journey-v1","phase5_friction":"ux-friction-v1"}),
             definition["introduced_at"],definition["deprecated_at"]),
        )
        stored = conn.execute(
            """SELECT definition,algorithm_version FROM analytics_feature_definitions
               WHERE feature_key=%s AND definition_version=%s""",
            (definition["feature_key"],definition["definition_version"]),
        ).fetchone()
        if stored["definition"] != _definition_payload(definition) or stored["algorithm_version"] != definition["algorithm_version"]:
            raise RuntimeError("immutable_feature_definition_conflict")


def _make_materializations(session, rows, job, friction_rows):
    generations = {"phase3_timeline": int(job["source_timeline_generation"])}
    friction_ready = bool(friction_rows["ready"])
    if friction_ready:
        generations["phase5_friction"] = int(job["source_friction_generation"])
    values = calculate_session_features(
        rows, session_id=str(session["id"]), source_generations=generations,
        session_status=session["session_status"],
        reconstruction_status=session["reconstruction_status"],
    )
    if friction_ready:
        values["session_repeated_click_burst_count"] = _feature_value(
            len(friction_rows["findings"]), "session_repeated_click_burst_count", generations
        )
        values["session_friction_occurrence_count"] = _feature_value(
            sum(int(r["occurrence_count"]) for r in friction_rows["findings"]),
            "session_friction_occurrence_count", generations, eligible_count=len(friction_rows["findings"])
        )
        values["session_unique_friction_target_count"] = _feature_value(
            len({r["target_id"] for r in friction_rows["findings"]}),
            "session_unique_friction_target_count", generations, eligible_count=len(friction_rows["findings"])
        )
    else:
        for key in ("session_repeated_click_burst_count","session_friction_occurrence_count","session_unique_friction_target_count"):
            values[key] = _unavailable(key, "phase5_generation_not_current", generations)
    result = [{
        "scope": "session", "entity_id": str(session["id"]), "values": values,
    }]
    for item in calculate_semantic_scope_features(rows, source_generations=generations):
        result.append({
            "scope": item["entity_scope"],
            "entity_id": str(session["id"]) + ":" + item["entity_id"],
            "values": {item["feature_key"]: item},
        })
    if friction_ready:
        by_target = {}
        for finding in friction_rows["findings"]:
            by_target[finding["target_id"]] = by_target.get(finding["target_id"], 0) + 1
        for target, count in sorted(by_target.items()):
            result.append({
                "scope": "target", "entity_id": str(session["id"]) + ":" + target,
                "values": {"target_repeated_click_burst_count":
                    _feature_value(count, "target_repeated_click_burst_count", generations, eligible_count=count)},
            })
    return result, generations


def _feature_value(value, key, generations, *, eligible_count=None):
    definition = FEATURE_DEFINITIONS[key]
    return {
        "value": value, "value_type": definition.data_type,
        "availability_status": "available", "reason_code": None,
        "quality": {"status": "partial", "eligible_observation_count": value if eligible_count is None else eligible_count,
                    "excluded_observation_count": 0, "missing_source_count": 0,
                    "coverage_ratio": None, "coverage_denominator": None,
                    "notes": ["phase5_candidate_only"]},
        "source_generations": generations, "definition_version": definition.definition_version,
        "algorithm_version": definition.algorithm_version,
    }


def _unavailable(key, reason, generations):
    definition = FEATURE_DEFINITIONS[key]
    return {
        "value": None, "value_type": "null", "availability_status": "unavailable",
        "reason_code": reason, "quality": {"status": "unknown",
        "eligible_observation_count": None,"excluded_observation_count": None,
        "missing_source_count": 1,"coverage_ratio": None,"coverage_denominator": None,
        "notes": []}, "source_generations": generations,
        "definition_version": definition.definition_version,
        "algorithm_version": definition.algorithm_version,
    }


def _load_friction(conn, session_id, generation, expected_friction_generation):
    job = conn.execute(
        """SELECT source_timeline_generation,status FROM analytics_friction_jobs
           WHERE analytics_session_id=%s""", (session_id,),
    ).fetchone()
    if (expected_friction_generation <= 0 or not job or job["status"] != "completed"
        or int(job["source_timeline_generation"]) != int(generation)
        or int(job["source_timeline_generation"]) != int(expected_friction_generation)):
        return {"ready": False, "findings": []}
    findings = conn.execute(
        """SELECT friction_id,target_id,classification,signal_code,severity,occurrence_count
           FROM analytics_friction_findings
           WHERE analytics_session_id=%s AND source_timeline_generation=%s
             AND signal_code='repeated_click_burst' AND classification='candidate' AND severity='low'
           ORDER BY first_observed_at,friction_id""",
        (session_id, generation),
    ).fetchall()
    return {"ready": True, "findings": findings}


def _publish(conn, job, owner, session, materializations, generations):
    with conn.transaction():
        consent = conn.execute(
            "SELECT product_analytics FROM analytics_consents WHERE user_id=%s FOR SHARE",
            (session["user_id"],),
        ).fetchone()
        if not consent or not consent["product_analytics"]:
            conn.execute("DELETE FROM analytics_sessions WHERE id=%s",(session["id"],))
            return "consent_inactive"
        locked_session = conn.execute(
            "SELECT id FROM analytics_sessions WHERE id=%s AND user_id=%s FOR UPDATE",
            (session["id"],session["user_id"]),
        ).fetchone()
        if not locked_session:
            raise FeatureSourceStale("session_deleted_before_publish")
        checkpoint = conn.execute(
            """SELECT processed_generation FROM analytics_reconstruction_checkpoints
               WHERE user_id=%s AND identity_session_id=%s FOR SHARE""",
            (session["user_id"],session["identity_session_id"]),
        ).fetchone()
        if not checkpoint or int(checkpoint["processed_generation"]) != int(job["source_timeline_generation"]):
            raise FeatureSourceStale("timeline_generation_changed_before_publish")
        locked = conn.execute(
            """SELECT id FROM analytics_feature_jobs
               WHERE id=%s AND status='running' AND lease_owner=%s
                 AND lease_expires_at>now() FOR UPDATE""",
            (job["id"],owner),
        ).fetchone()
        if not locked:
            raise FeatureSourceStale("feature_job_lease_lost")
        friction_generation = generations.get("phase5_friction")
        current_friction = conn.execute(
            """SELECT source_timeline_generation,status FROM analytics_friction_jobs
               WHERE analytics_session_id=%s FOR SHARE""",(session["id"],),
        ).fetchone()
        if friction_generation is None:
            if (int(job["source_friction_generation"]) != 0
                or (current_friction and current_friction["status"] == "completed"
                    and int(current_friction["source_timeline_generation"]) == int(job["source_timeline_generation"]))):
                raise FeatureSourceStale("friction_generation_changed_before_publish")
        elif (not current_friction or current_friction["status"] != "completed"
              or int(current_friction["source_timeline_generation"]) != friction_generation
              or int(job["source_friction_generation"]) != friction_generation):
            raise FeatureSourceStale("friction_generation_changed_before_publish")
        _ensure_definitions(conn)
        now = conn.execute("SELECT now() AS ts").fetchone()["ts"]
        for item in materializations:
            scope, entity_id, values = item["scope"], item["entity_id"], item["values"]
            conn.execute(
                """UPDATE analytics_feature_materializations
                   SET publication_status='superseded',valid_to=GREATEST(%s,valid_from)
                   WHERE owner_user_id=%s AND entity_scope=%s AND entity_id=%s
                     AND computation_version=%s AND publication_status='published'""",
                (now,session["user_id"],scope,entity_id,COMPUTATION_VERSION),
            )
            previous = conn.execute(
                """SELECT COALESCE(MAX(materialization_version),0) AS v
                   FROM analytics_feature_materializations
                   WHERE owner_user_id=%s AND entity_scope=%s AND entity_id=%s
                     AND computation_version=%s""",
                (session["user_id"],scope,entity_id,COMPUTATION_VERSION),
            ).fetchone()["v"]
            mat_id = conn.execute(
                """INSERT INTO analytics_feature_materializations
                   (owner_user_id,analytics_session_id,entity_scope,entity_id,
                    observation_window_start,observation_window_end,knowledge_cutoff,
                    source_generations,source_schema_versions,computation_version,
                    materialization_version,data_quality,publication_status,computed_at,
                    published_at,valid_from)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'published',%s,%s,%s)
                   RETURNING id""",
                (session["user_id"],session["id"],scope,entity_id,session["started_at"],
                 session["last_activity_at"],now,Jsonb(generations),
                 Jsonb({"phase3_timeline":"journey-v1","phase5_friction":"ux-friction-v1"}),
                 COMPUTATION_VERSION,int(previous)+1,Jsonb({"source":"phase3_timeline",
                 "status":"partial" if session["session_status"]!="ended_observed" else "valid"}),
                 now,now,session["started_at"]),
            ).fetchone()["id"]
            for key, value in values.items():
                conn.execute(
                    """INSERT INTO analytics_feature_values
                       (materialization_id,feature_key,definition_version,value,value_type,
                        availability_status,reason_code,quality,source_generation_refs)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (mat_id,key,value["definition_version"],
                     Jsonb(value["value"]) if value["value"] is not None else None,
                     value["value_type"],value["availability_status"],value["reason_code"],
                     Jsonb(value["quality"]),Jsonb(value["source_generations"])),
                )
        session_item=next(item for item in materializations if item["scope"]=="session")
        upsert_session_contribution(
            conn,session=session,job=job,session_values=session_item["values"],
            source_generations=generations,
        )
        conn.execute(
            """UPDATE analytics_feature_jobs SET status='completed',lease_owner=NULL,
               lease_expires_at=NULL,last_error_code=NULL,updated_at=now() WHERE id=%s""",
            (job["id"],),
        )
        return "completed"


def run_once(dsn, owner=None):
    owner = owner or f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex[:8]}"
    with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5, autocommit=True) as conn:
        enqueue_pending_jobs(conn)
        job = claim_job(conn, owner)
        if not job:
            user_job=claim_user_job(conn,owner)
            if not user_job:
                return False
            heartbeat=LeaseHeartbeat(dsn,user_job["user_id"],owner,table="analytics_user_feature_jobs")
            heartbeat.start()
            try:
                process_user_job(conn,user_job,owner)
                return True
            except Exception:
                LOG.exception("user_feature_rollup_failed user_id=%s",user_job["user_id"])
                with conn.transaction():
                    conn.execute(
                        """UPDATE analytics_user_feature_jobs SET
                           status=CASE WHEN attempts >= %s THEN 'failed' ELSE 'pending' END,
                           available_at=now()+(LEAST(300,POWER(2,LEAST(attempts,8))) * interval '1 second'),
                           lease_owner=NULL,lease_expires_at=NULL,last_error_code='user_rollup_failed',updated_at=now()
                           WHERE user_id=%s AND status='running' AND lease_owner=%s""",
                        (MAX_RETRIES,user_job["user_id"],owner),
                    )
                return True
            finally:
                heartbeat.close()
        heartbeat = LeaseHeartbeat(dsn, job["id"], owner)
        heartbeat.start()
        try:
            session, rows = _load_source(conn, job)
            if session is None:
                with conn.transaction():
                    conn.execute("UPDATE analytics_feature_jobs SET status='cancelled',last_error_code='session_missing',lease_owner=NULL,lease_expires_at=NULL WHERE id=%s",(job["id"],))
                return True
            if not session["product_analytics"]:
                with conn.transaction():
                    consent = conn.execute(
                        "SELECT product_analytics FROM analytics_consents WHERE user_id=%s FOR UPDATE",
                        (session["user_id"],),
                    ).fetchone()
                    if consent and consent["product_analytics"]:
                        session["product_analytics"] = True
                    else:
                        conn.execute("DELETE FROM analytics_sessions WHERE id=%s",(session["id"],))
                        conn.execute("UPDATE analytics_feature_jobs SET status='cancelled',last_error_code='consent_inactive',lease_owner=NULL,lease_expires_at=NULL WHERE id=%s",(job["id"],))
                        return True
            friction = _load_friction(conn, session["id"], job["source_timeline_generation"],
                                       job["source_friction_generation"])
            materializations, generations = _make_materializations(session, rows, job, friction)
            status = _publish(conn, job, owner, session, materializations, generations)
            LOG.info("feature_job_finished job_id=%s status=%s materializations=%s",
                     job["id"],status,len(materializations))
            return True
        except FeatureSourceStale as exc:
            with conn.transaction():
                conn.execute(
                    """UPDATE analytics_feature_jobs SET status='cancelled',
                       lease_owner=NULL,lease_expires_at=NULL,last_error_code=%s,updated_at=now()
                       WHERE id=%s AND status='running' AND lease_owner=%s
                         AND lease_expires_at>now()""",
                    (str(exc)[:64],job["id"],owner),
                )
            return True
        except Exception as exc:
            code = "feature_computation_failed"
            LOG.exception("feature_job_failed job_id=%s",job["id"])
            with conn.transaction():
                conn.execute(
                    """UPDATE analytics_feature_jobs SET
                       status=CASE WHEN attempts >= %s THEN 'failed' ELSE 'pending' END,
                       available_at=now()+(LEAST(300,POWER(2,LEAST(attempts,8))) * interval '1 second'),
                       lease_owner=NULL,lease_expires_at=NULL,last_error_code=%s,updated_at=now()
                       WHERE id=%s AND status='running' AND lease_owner=%s""",
                    (MAX_RETRIES,code,job["id"],owner),
                )
            return True
        finally:
            heartbeat.close()


def main():
    import signal

    logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"))
    dsn=os.getenv("ANALYTICS_DATABASE_URL","").strip()
    if not dsn:
        raise SystemExit("ANALYTICS_DATABASE_URL is required")
    expected=os.getenv("ANALYTICS_EXPECTED_DATABASE_NAME","").strip()
    if os.getenv("APP_ENV","development").lower() == "production" and not expected:
        raise SystemExit("ANALYTICS_EXPECTED_DATABASE_NAME is required in production")
    with psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row) as conn:
        actual=conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if expected and actual != expected:
            raise SystemExit("refusing to run against an unexpected Analytics database")
    idle=float(os.getenv("ANALYTICS_FEATURE_WORKER_IDLE_SECONDS","2"))
    if not 0.1 <= idle <= 60:
        raise SystemExit("invalid ANALYTICS_FEATURE_WORKER_IDLE_SECONDS")
    shutdown=threading.Event()
    def request_shutdown(signum, frame):
        LOG.info("feature_worker_shutdown_requested signal=%s",signum)
        shutdown.set()
    signal.signal(signal.SIGTERM,request_shutdown)
    signal.signal(signal.SIGINT,request_shutdown)
    while not shutdown.is_set():
        if not run_once(dsn):
            shutdown.wait(idle)


if __name__ == "__main__":
    main()
