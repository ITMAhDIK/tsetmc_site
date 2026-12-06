"""Deterministic, privacy-minimized Analytics journey projection builder."""
from __future__ import annotations

import os
from collections import defaultdict
from uuid import NAMESPACE_URL, uuid5

from analytics_service.feature_store.user_rollups import enqueue_user_rollup

RECONSTRUCTION_VERSION = "journey-v1"
SESSION_POLICY_VERSION = "identity-session-v1/no-inactivity-timeout"
DESCRIPTIONS = {
    "page_view":"page_view","navigation":"navigation","tab_view":"tab_view",
    "tab_change":"tab_change","panel_view":"panel_view","click":"click",
    "feature_view":"feature_view","filter_apply":"filter_apply","sort_change":"sort_change",
    "search_submit":"search_submit","export_start":"export_start","export_complete":"export_complete",
    "scroll":"scroll_milestone","active_time":"active_time","error_view":"sanitized_error",
    "empty_state_view":"empty_state","loading_timeout":"loading_timeout",
    "form_validation_error":"form_validation_error",
}
ACTION_EVENTS={"tab_change","filter_apply","sort_change","search_submit","export_start","click"}


class ReconstructionLimitExceeded(RuntimeError):
    pass


class ReconstructionLeaseLost(RuntimeError):
    """Raised when a reconstruction worker no longer owns its generation lease."""


def _assert_reconstruction_lease(conn, job_id, lease_owner, expected_generation):
    job = conn.execute(
        """SELECT generation,status,lease_owner,
                  lease_expires_at > clock_timestamp() AS lease_valid
           FROM analytics_reconstruction_jobs WHERE id=%s FOR UPDATE""",
        (job_id,),
    ).fetchone()
    if (not job or job["status"] != "running" or job["lease_owner"] != lease_owner
            or not job["lease_valid"] or int(job["generation"]) != int(expected_generation)):
        raise ReconstructionLeaseLost("reconstruction_job_lease_or_generation_lost")


def _complete_reconstruction_job(conn, job_id, lease_owner, expected_generation):
    if job_id is None:
        return
    changed = conn.execute(
        """UPDATE analytics_reconstruction_jobs
           SET status='completed',lease_owner=NULL,lease_expires_at=NULL,
               last_error_code=NULL,updated_at=now()
           WHERE id=%s AND generation=%s AND status='running' AND lease_owner=%s
             AND lease_expires_at > clock_timestamp()""",
        (job_id, expected_generation, lease_owner),
    ).rowcount
    if changed != 1:
        raise ReconstructionLeaseLost("reconstruction_job_lease_lost_before_commit")


def analytics_session_id(user_id, identity_session_id):
    return uuid5(NAMESPACE_URL,f"tloomberg-analytics-session:{user_id}:{identity_session_id}")


def _entry_status(row, multi_instance, ambiguous):
    if row["event_schema_version"] == 0:
        return "legacy_unavailable"
    if row["timestamp_validation_status"] == "clock_skew_suspect":
        return "clock_skew_suspect"
    if ambiguous:
        return "ambiguous"
    return "best_effort" if multi_instance else "trusted"


def _sequence_gaps(rows):
    grouped=defaultdict(list)
    for row in rows:
        if row["client_instance_id"] is not None and row["client_sequence"] is not None:
            grouped[row["client_instance_id"]].append(row)
    gaps=set()
    for values in grouped.values():
        values.sort(key=lambda r:(r["client_sequence"],r["event_order"]))
        previous=None
        for row in values:
            seq=int(row["client_sequence"])
            if (previous is None and seq>1) or (previous is not None and seq>previous+1):
                gaps.add(row["id"])
            previous=seq
    return gaps


def reconstruct_identity_session(conn, *, user_id, identity_session_id, generation, max_events=None,
                                 job_id=None, lease_owner=None, expected_generation=None):
    """Replace one bounded projection; optionally fence it to a claimed durable job."""
    limit=max_events or int(os.getenv("ANALYTICS_RECONSTRUCTION_MAX_SESSION_EVENTS","10000"))
    if not 1<=limit<=100000:
        raise ValueError("invalid reconstruction event limit")
    with conn.transaction():
        if job_id is not None:
            if lease_owner is None or expected_generation is None:
                raise ValueError("job_id requires lease_owner and expected_generation")
            _assert_reconstruction_lease(conn, job_id, lease_owner, expected_generation)
        rows=conn.execute(
            """SELECT id,user_id,session_id,event_name,occurred_at,received_at,event_order,
                      client_instance_id,client_sequence,timestamp_validation_status,event_schema_version,
                      navigation_id,interaction_id,page_key,tab_key,panel_key,target_id,
                      scroll_container_id,metadata
               FROM analytics_events WHERE user_id=%s AND session_id=%s
               ORDER BY occurred_at,client_instance_id NULLS FIRST,
                        CASE WHEN timestamp_validation_status='trusted' THEN client_sequence END NULLS FIRST,
                        received_at,event_order,id LIMIT %s""",
            (user_id,identity_session_id,limit+1)).fetchall()
        if len(rows)>limit:
            raise ReconstructionLimitExceeded("session_event_limit_exceeded")
        sid=analytics_session_id(user_id,identity_session_id)
        if not rows:
            enqueue_user_rollup(conn,user_id)
            conn.execute("DELETE FROM analytics_sessions WHERE id=%s",(sid,))
            conn.execute("DELETE FROM analytics_reconstruction_checkpoints WHERE user_id=%s AND identity_session_id=%s",
                         (user_id,identity_session_id))
            _complete_reconstruction_job(conn, job_id, lease_owner, expected_generation)
            return {"session_id":str(sid),"event_count":0,"status":"empty"}
        consent=conn.execute("SELECT product_analytics FROM analytics_consents WHERE user_id=%s FOR SHARE",
                             (user_id,)).fetchone()
        if not consent or not consent["product_analytics"]:
            conn.execute("DELETE FROM analytics_feature_materializations WHERE owner_user_id=%s AND entity_scope='user'",(user_id,))
            conn.execute("DELETE FROM analytics_user_feature_jobs WHERE user_id=%s",(user_id,))
            conn.execute("DELETE FROM analytics_sessions WHERE id=%s",(sid,))
            _complete_reconstruction_job(conn, job_id, lease_owner, expected_generation)
            return {"session_id":str(sid),"event_count":0,"status":"consent_inactive"}

        # The previous session contribution cascades with the old session row.
        # Mark the longitudinal projection stale in the same reconstruction transaction.
        enqueue_user_rollup(conn,user_id)
        conn.execute("DELETE FROM analytics_sessions WHERE id=%s",(sid,))
        instances={r["client_instance_id"] for r in rows if r["client_instance_id"] is not None}
        multi=len(instances)>1
        by_time=defaultdict(set)
        for row in rows:
            if row["timestamp_validation_status"]=="trusted" and row["client_instance_id"] is not None:
                by_time[row["occurred_at"]].add(row["client_instance_id"])
        ambiguous_times={t for t,ids in by_time.items() if len(ids)>1}
        gaps=_sequence_gaps(rows)
        statuses=[_entry_status(r,multi,r["occurred_at"] in ambiguous_times) for r in rows]
        if any(s=="legacy_unavailable" for s in statuses):
            overall="legacy_unavailable"
        elif any(s in {"clock_skew_suspect","ambiguous"} for s in statuses):
            overall="incomplete"
        elif multi:
            overall="best_effort"
        else:
            overall="trusted"
        first=min(r["occurred_at"] for r in rows)
        last=max(r["occurred_at"] for r in rows)
        conn.execute(
            """INSERT INTO analytics_sessions
               (id,user_id,identity_session_id,started_at,last_activity_at,ended_at,session_status,
                session_policy_version,reconstruction_status,reconstruction_version,event_count)
               VALUES (%s,%s,%s,%s,%s,NULL,'open_unknown',%s,%s,%s,%s)""",
            (sid,user_id,identity_session_id,first,last,SESSION_POLICY_VERSION,overall,
             RECONSTRUCTION_VERSION,len(rows)))
        grouped=defaultdict(list)
        for row in rows:
            if row["client_instance_id"] is not None:
                grouped[row["client_instance_id"]].append(row)
        for instance,values in grouped.items():
            quality="best_effort" if multi else "trusted"
            if any(r["timestamp_validation_status"]=="clock_skew_suspect" for r in values):
                quality="clock_skew_suspect"
            conn.execute(
                """INSERT INTO analytics_client_instances
                   (analytics_session_id,client_instance_id,first_seen_at,last_seen_at,event_count,chronology_quality)
                   VALUES (%s,%s,%s,%s,%s,%s)""",
                (sid,instance,min(r["occurred_at"] for r in values),max(r["occurred_at"] for r in values),
                 len(values),quality))
        navs=defaultdict(list)
        interactions=defaultdict(list)
        for row in rows:
            if row["navigation_id"] is not None: navs[row["navigation_id"]].append(row)
            if row["interaction_id"] is not None: interactions[row["interaction_id"]].append(row)
        for nav,values in navs.items():
            conn.execute(
                """INSERT INTO analytics_navigations
                   (analytics_session_id,navigation_id,page_key,started_at,ended_at,navigation_source,
                    chronology_status,reconstruction_version)
                   VALUES (%s,%s,%s,%s,%s,'unknown',%s,%s)""",
                (sid,nav,next((r["page_key"] for r in values if r["page_key"]),None),
                 min(r["occurred_at"] for r in values),max(r["occurred_at"] for r in values),
                 "best_effort" if multi else "trusted",RECONSTRUCTION_VERSION))
        for interaction,values in interactions.items():
            ordered=sorted(values,key=lambda r:(r["occurred_at"],r["received_at"],r["event_order"]))
            primary=next((r for r in ordered if r["event_name"] in ACTION_EVENTS),ordered[0])
            terminal=next((r for r in ordered if r["event_name"]=="export_complete"),None)
            tab_result=primary["event_name"]=="tab_change" and any(
                r["event_name"]=="tab_view" and r["tab_key"]==primary["tab_key"] for r in values)
            outcome=(terminal["metadata"] or {}).get("result") if terminal else ("success" if tab_result else "incomplete")
            completed=terminal["occurred_at"] if terminal else (max(r["occurred_at"] for r in values) if tab_result else None)
            conn.execute(
                """INSERT INTO analytics_interactions
                   (analytics_session_id,interaction_id,client_instance_id,navigation_id,primary_event_id,
                    started_at,completed_at,interaction_type,outcome_status,reconstruction_status,reconstruction_version)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (sid,interaction,primary["client_instance_id"],primary["navigation_id"],primary["id"],
                 min(r["occurred_at"] for r in values),completed,primary["event_name"],outcome,
                 "incomplete" if outcome=="incomplete" else ("best_effort" if multi else "trusted"),
                 RECONSTRUCTION_VERSION))
        # Bulk materialize the ordered timeline in one PostgreSQL statement.
        # The previous per-event INSERT loop caused 100k network round trips for
        # a 100k-event session; typed UNNEST arrays preserve row order and nulls.
        conn.execute(
            """INSERT INTO analytics_timeline_entries
               (analytics_session_id,source_event_id,user_id,identity_session_id,client_instance_id,
                navigation_id,interaction_id,event_name,page_key,tab_key,panel_key,target_id,
                scroll_container_id,effective_event_time,received_at,event_order,client_sequence,
                timeline_position,chronology_status,sequence_gap_before,description_code,
                reconstruction_version,entry_status)
               SELECT %s,src.source_event_id,%s,%s,src.client_instance_id,
                      src.navigation_id,src.interaction_id,src.event_name,src.page_key,src.tab_key,
                      src.panel_key,src.target_id,src.scroll_container_id,src.effective_event_time,
                      src.received_at,src.event_order,src.client_sequence,src.timeline_position,
                      src.chronology_status,src.sequence_gap_before,src.description_code,%s,
                      src.entry_status
               FROM unnest(
                 %s::uuid[],%s::uuid[],%s::uuid[],%s::uuid[],%s::text[],%s::text[],%s::text[],
                 %s::text[],%s::text[],%s::text[],%s::timestamptz[],%s::timestamptz[],
                 %s::bigint[],%s::bigint[],%s::integer[],%s::text[],%s::boolean[],%s::text[],
                 %s::text[]
               ) AS src(source_event_id,client_instance_id,navigation_id,interaction_id,event_name,
                       page_key,tab_key,panel_key,target_id,scroll_container_id,effective_event_time,
                       received_at,event_order,client_sequence,timeline_position,chronology_status,
                       sequence_gap_before,description_code,entry_status)""",
            (
                sid,user_id,identity_session_id,RECONSTRUCTION_VERSION,
                [row["id"] for row in rows],
                [row["client_instance_id"] for row in rows],
                [row["navigation_id"] for row in rows],
                [row["interaction_id"] for row in rows],
                [row["event_name"] for row in rows],
                [row["page_key"] for row in rows],
                [row["tab_key"] for row in rows],
                [row["panel_key"] for row in rows],
                [row["target_id"] for row in rows],
                [row["scroll_container_id"] for row in rows],
                [row["occurred_at"] for row in rows],
                [row["received_at"] for row in rows],
                [row["event_order"] for row in rows],
                [row["client_sequence"] for row in rows],
                list(range(1,len(rows)+1)),
                statuses,
                [row["id"] in gaps for row in rows],
                [DESCRIPTIONS.get(row["event_name"],"unknown_event") for row in rows],
                ["legacy" if status=="legacy_unavailable"
                 else ("incomplete" if status in {"ambiguous","clock_skew_suspect"} else "observed")
                 for status in statuses],
            ),
        )
        conn.execute(
            """INSERT INTO analytics_reconstruction_checkpoints
               (user_id,identity_session_id,processed_generation,last_event_order,reconstruction_version,processed_at)
               VALUES (%s,%s,%s,%s,%s,now())
               ON CONFLICT(user_id,identity_session_id) DO UPDATE SET
                 processed_generation=EXCLUDED.processed_generation,last_event_order=EXCLUDED.last_event_order,
                 reconstruction_version=EXCLUDED.reconstruction_version,processed_at=now()""",
            (user_id,identity_session_id,generation,max(int(r["event_order"]) for r in rows),RECONSTRUCTION_VERSION))
        # Phase 4 is notified transactionally only after the new timeline
        # projection and checkpoint have been materialized.
        conn.execute(
            """INSERT INTO analytics_loop_detection_jobs
               (analytics_session_id,source_generation,status,available_at)
               VALUES (%s,%s,'pending',now())
               ON CONFLICT(analytics_session_id) DO UPDATE SET
                 source_generation=GREATEST(analytics_loop_detection_jobs.source_generation,
                                            EXCLUDED.source_generation),
                 status='pending',available_at=now(),lease_owner=NULL,lease_expires_at=NULL,
                 last_error_code=NULL,updated_at=now()""",
            (sid,generation))
        # Phase 5 is queued only after the new Phase 3 timeline and checkpoint exist.
        conn.execute(
            """INSERT INTO analytics_friction_jobs
               (analytics_session_id,source_timeline_generation,source_loop_generation,status,available_at)
               VALUES (%s,%s,NULL,'pending',now())
               ON CONFLICT(analytics_session_id) DO UPDATE SET
                 source_timeline_generation=EXCLUDED.source_timeline_generation,
                 source_loop_generation=NULL,status='pending',available_at=now(),
                 attempts=0,lease_owner=NULL,lease_expires_at=NULL,last_error_code=NULL,updated_at=now()""",
            (sid,generation))
        _complete_reconstruction_job(conn, job_id, lease_owner, expected_generation)
        return {"session_id":str(sid),"event_count":len(rows),"status":overall}


def claim_job(conn,worker_id):
    with conn.transaction():
        return conn.execute(
            """WITH candidate AS (
                 SELECT id FROM analytics_reconstruction_jobs
                 WHERE (status='pending' AND available_at<=now())
                    OR (status='running' AND lease_expires_at<now())
                 ORDER BY available_at,id FOR UPDATE SKIP LOCKED LIMIT 1
               )
               UPDATE analytics_reconstruction_jobs j
               SET status='running',attempts=j.attempts+1,lease_owner=%s,
                   lease_expires_at=now()+interval '120 seconds',updated_at=now()
               FROM candidate c WHERE j.id=c.id
               RETURNING j.id,j.user_id,j.identity_session_id,j.generation,j.attempts""",
            (worker_id,)).fetchone()


def run_once(conn,worker_id="analytics-timeline-worker"):
    job=claim_job(conn,worker_id)
    if not job: return False
    try:
        reconstruct_identity_session(
            conn, user_id=job["user_id"], identity_session_id=job["identity_session_id"],
            generation=int(job["generation"]), job_id=job["id"], lease_owner=worker_id,
            expected_generation=int(job["generation"]),
        )
        return True
    except ReconstructionLimitExceeded:
        with conn.transaction():
            conn.execute(
                """UPDATE analytics_reconstruction_jobs SET status='failed',
                   last_error_code='session_event_limit_exceeded',lease_owner=NULL,
                   lease_expires_at=NULL,updated_at=now() WHERE id=%s AND lease_owner=%s""",
                (job["id"],worker_id))
        return True
    except Exception:
        with conn.transaction():
            conn.execute(
                """UPDATE analytics_reconstruction_jobs SET
                   status=CASE WHEN attempts>=8 THEN 'failed' ELSE 'pending' END,
                   available_at=now()+(LEAST(300,power(2,LEAST(attempts,8))*interval '1 second')),
                   last_error_code='reconstruction_failed',lease_owner=NULL,lease_expires_at=NULL,updated_at=now()
                   WHERE id=%s AND lease_owner=%s""",(job["id"],worker_id))
        raise
