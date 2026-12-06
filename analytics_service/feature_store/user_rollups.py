"""Generation-aware longitudinal user rollups for the Phase 6 Feature Store."""
from __future__ import annotations

from psycopg.types.json import Jsonb
from analytics_service.feature_store.registry import FEATURE_DEFINITIONS, list_definitions

MAX_USER_ROLLUP_SESSIONS = 100_000
USER_ROLLUP_VERSION = "behavioral-user-rollup-v1"


def _definition_payload(item):
    return {
        "feature_key": item["feature_key"], "feature_group": item["feature_group"],
        "entity_scope": item["entity_scope"], "data_type": item["data_type"],
        "description": item["description"], "calculation_definition": item["calculation_definition"],
        "source_requirements": item["source_requirements"], "time_window": item["time_window"],
        "aggregation_method": item["aggregation_method"], "nullable": item["nullable"],
        "availability_policy": item["availability_policy"],
        "privacy_classification": item["privacy_classification"],
    }


def _ensure_user_definitions(conn):
    for item in list_definitions():
        if item["entity_scope"] != "user":
            continue
        payload = _definition_payload(item)
        conn.execute(
            """INSERT INTO analytics_feature_definitions
               (feature_key,definition_version,feature_group,entity_scope,data_type,definition,
                algorithm_version,source_schema_versions,introduced_at,deprecated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (feature_key,definition_version) DO NOTHING""",
            (item["feature_key"],item["definition_version"],item["feature_group"],item["entity_scope"],
             item["data_type"],Jsonb(payload),item["algorithm_version"],
             Jsonb({"phase3_timeline":"journey-v1","phase5_friction":"ux-friction-v1"}),
             item["introduced_at"],item["deprecated_at"]),
        )
        stored = conn.execute(
            """SELECT definition,algorithm_version FROM analytics_feature_definitions
               WHERE feature_key=%s AND definition_version=%s""",
            (item["feature_key"],item["definition_version"]),
        ).fetchone()
        if stored["definition"] != payload or stored["algorithm_version"] != item["algorithm_version"]:
            raise RuntimeError("immutable_user_feature_definition_conflict")


def enqueue_user_rollup(conn, user_id):
    conn.execute(
        """UPDATE analytics_feature_materializations
           SET freshness_status='stale',valid_to=COALESCE(valid_to,now())
           WHERE owner_user_id=%s AND entity_scope='user' AND publication_status='published'""",
        (user_id,),
    )
    conn.execute(
        """INSERT INTO analytics_user_feature_jobs(user_id,requested_generation,status)
           VALUES (%s,1,'pending')
           ON CONFLICT (user_id) DO UPDATE SET
             requested_generation=analytics_user_feature_jobs.requested_generation+1,
             status=CASE WHEN analytics_user_feature_jobs.status='running'
                         THEN 'running' ELSE 'pending' END,
             attempts=0,
             available_at=now(),last_error_code=NULL,updated_at=now()""",
        (user_id,),
    )


def upsert_session_contribution(conn, *, session, job, session_values, source_generations):
    dimensions = conn.execute(
        """SELECT
             COALESCE(array_agg(DISTINCT page_key) FILTER (WHERE page_key IS NOT NULL),'{}'::text[]) AS page_keys,
             COALESCE(array_agg(DISTINCT tab_key) FILTER (WHERE tab_key IS NOT NULL),'{}'::text[]) AS tab_keys,
             COALESCE(array_agg(DISTINCT panel_key) FILTER (WHERE panel_key IS NOT NULL),'{}'::text[]) AS panel_keys
           FROM analytics_timeline_entries
           WHERE analytics_session_id=%s AND entry_status='observed'
             AND chronology_status NOT IN ('ambiguous','incomplete','clock_skew_suspect','legacy_unavailable')""",
        (session["id"],),
    ).fetchone()
    def value(key):
        item=session_values.get(key) or {}
        return item.get("value") if item.get("availability_status")=="available" else None
    friction_count=value("session_friction_occurrence_count")
    quality=(session_values.get("session_navigation_count") or {}).get("quality") or {}
    conn.execute(
        """INSERT INTO analytics_user_feature_contributions
           (analytics_session_id,user_id,session_started_at,session_last_activity_at,session_start_day,
            source_timeline_generation,source_friction_generation,event_count,page_keys,tab_keys,
            panel_keys,feature_view_count,interaction_count,repeated_click_candidate_count,
            friction_available,quality_status,updated_at)
           VALUES (%s,%s,%s,%s,(%s AT TIME ZONE 'UTC')::date,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now())
           ON CONFLICT (analytics_session_id) DO UPDATE SET
             user_id=EXCLUDED.user_id,session_started_at=EXCLUDED.session_started_at,
             session_last_activity_at=EXCLUDED.session_last_activity_at,
             session_start_day=EXCLUDED.session_start_day,
             source_timeline_generation=EXCLUDED.source_timeline_generation,
             source_friction_generation=EXCLUDED.source_friction_generation,
             event_count=EXCLUDED.event_count,page_keys=EXCLUDED.page_keys,
             tab_keys=EXCLUDED.tab_keys,panel_keys=EXCLUDED.panel_keys,
             feature_view_count=EXCLUDED.feature_view_count,
             interaction_count=EXCLUDED.interaction_count,
             repeated_click_candidate_count=EXCLUDED.repeated_click_candidate_count,
             friction_available=EXCLUDED.friction_available,
             quality_status=EXCLUDED.quality_status,updated_at=now()""",
        (session["id"],session["user_id"],session["started_at"],session["last_activity_at"],
         session["started_at"],int(job["source_timeline_generation"]),
         int(source_generations.get("phase5_friction",0)),int(session["event_count"]),
         dimensions["page_keys"],dimensions["tab_keys"],dimensions["panel_keys"],
         int(value("session_feature_view_count") or 0),int(value("session_feature_interaction_count") or 0),
         int(friction_count or 0),friction_count is not None,quality.get("status","unknown")),
    )
    enqueue_user_rollup(conn,session["user_id"])


def claim_user_job(conn, owner, *, user_id=None):
    """Claim the next eligible rollup, optionally fencing the claim to one user."""
    with conn.transaction():
        return conn.execute(
            """WITH candidate AS (
                 SELECT user_id FROM analytics_user_feature_jobs
                 WHERE ((status='pending' AND available_at<=now())
                    OR (status='running' AND lease_expires_at<now()))
                   AND (%s::uuid IS NULL OR user_id=%s::uuid)
                 ORDER BY available_at,user_id FOR UPDATE SKIP LOCKED LIMIT 1
               )
               UPDATE analytics_user_feature_jobs j
               SET status='running',attempts=j.attempts+1,lease_owner=%s,
                   lease_expires_at=now()+interval '180 seconds',updated_at=now()
               FROM candidate c WHERE j.user_id=c.user_id RETURNING j.*""",
            (user_id,user_id,owner),
        ).fetchone()


def _count_distinct_dimension(conn,user_id,column):
    if column not in {"page_keys","tab_keys","panel_keys"}:
        raise ValueError("invalid_semantic_dimension")
    row=conn.execute(
        f"""SELECT count(DISTINCT item)::bigint AS n
            FROM analytics_user_feature_contributions c
            CROSS JOIN LATERAL unnest(c.{column}) AS valueset(item)
            WHERE c.user_id=%s""",(user_id,),
    ).fetchone()
    return int(row["n"])


def _feature_value(key,value,generation,*,eligible,quality_status="valid",missing=0,notes=()):
    definition=FEATURE_DEFINITIONS[key]
    return {
        "value":value,"value_type":definition.data_type if value is not None else "null",
        "availability_status":"available" if value is not None else "unavailable",
        "reason_code":None if value is not None else "phase5_coverage_incomplete",
        "quality":{"status":quality_status,"eligible_observation_count":eligible,
                   "excluded_observation_count":0,"missing_source_count":missing,
                   "coverage_ratio":((eligible-missing)/eligible if eligible else None),
                   "coverage_denominator":eligible,"notes":list(notes)},
        "source_generations":{"user_rollup_generation":generation},
        "definition_version":definition.definition_version,
        "algorithm_version":definition.algorithm_version,
    }


def process_user_job(conn,job,owner):
    user_id=job["user_id"]
    with conn.transaction():
        locked=conn.execute(
            """SELECT requested_generation,status,lease_owner
               FROM analytics_user_feature_jobs WHERE user_id=%s FOR UPDATE""",(user_id,)
        ).fetchone()
        if not locked or locked["status"]!="running" or locked["lease_owner"]!=owner:
            return False
        if int(locked["requested_generation"])!=int(job["requested_generation"]):
            conn.execute(
                """UPDATE analytics_user_feature_jobs SET status='pending',lease_owner=NULL,
                   lease_expires_at=NULL,available_at=now(),
                   last_error_code='requested_generation_changed_before_rollup',updated_at=now()
                   WHERE user_id=%s""",(user_id,)
            )
            return False
        missing=conn.execute(
            """SELECT count(*)::bigint AS n
               FROM analytics_sessions s
               JOIN analytics_reconstruction_checkpoints c
                 ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
               JOIN analytics_consents co ON co.user_id=s.user_id AND co.product_analytics=TRUE
               LEFT JOIN analytics_friction_jobs fj
                 ON fj.analytics_session_id=s.id
               LEFT JOIN analytics_user_feature_contributions uc
                 ON uc.analytics_session_id=s.id
                AND uc.source_timeline_generation=c.processed_generation
                AND uc.source_friction_generation=CASE
                    WHEN fj.status='completed'
                     AND fj.source_timeline_generation=c.processed_generation
                    THEN fj.source_timeline_generation ELSE 0 END
               WHERE s.user_id=%s AND c.processed_generation>0
                 AND (uc.analytics_session_id IS NULL OR EXISTS (
                   SELECT 1 FROM analytics_reconstruction_jobs r
                   WHERE r.user_id=s.user_id AND r.identity_session_id=s.identity_session_id
                     AND r.status IN ('pending','running','failed')
                 ))""",(user_id,)
        ).fetchone()["n"]
        pending_reconstruction=conn.execute(
            """SELECT EXISTS(
                 SELECT 1 FROM analytics_reconstruction_jobs
                 WHERE user_id=%s AND status IN ('pending','running','failed')
               ) AS pending""",(user_id,)
        ).fetchone()["pending"]
        if int(missing)>0 or pending_reconstruction:
            conn.execute(
                """UPDATE analytics_user_feature_jobs SET
                   status=CASE WHEN attempts>=20 THEN 'failed' ELSE 'pending' END,
                   available_at=now()+interval '5 seconds',lease_owner=NULL,lease_expires_at=NULL,
                   last_error_code='session_contributions_pending',updated_at=now()
                   WHERE user_id=%s AND lease_owner=%s""",(user_id,owner)
            )
            return False
    state=conn.execute(
        """SELECT session_count,event_count,feature_view_count,interaction_count,
                  repeated_click_candidate_count,friction_covered_session_count,
                  partial_session_count,max_timeline_generation,max_friction_generation
           FROM analytics_user_feature_rollup_state WHERE user_id=%s""",(user_id,),
    ).fetchone()
    dimension_counts=conn.execute(
        """SELECT count(*) FILTER (WHERE dimension='page')::bigint AS pages,
                  count(*) FILTER (WHERE dimension='tab')::bigint AS tabs,
                  count(*) FILTER (WHERE dimension='panel')::bigint AS panels,
                  count(*) FILTER (WHERE dimension='session_start_day')::bigint AS session_start_days
           FROM analytics_user_feature_dimension_members WHERE user_id=%s""",(user_id,),
    ).fetchone()
    window=conn.execute(
        """SELECT
             (SELECT session_started_at FROM analytics_user_feature_contributions
              WHERE user_id=%s ORDER BY session_started_at ASC LIMIT 1) AS window_start,
             (SELECT session_last_activity_at FROM analytics_user_feature_contributions
              WHERE user_id=%s ORDER BY session_last_activity_at DESC LIMIT 1) AS window_end""",
        (user_id,user_id),
    ).fetchone()
    aggregate={
        "session_count":int(state["session_count"]) if state else 0,
        "event_count":int(state["event_count"]) if state else 0,
        "feature_view_count":int(state["feature_view_count"]) if state else 0,
        "interaction_count":int(state["interaction_count"]) if state else 0,
        "repeated_click_count":int(state["repeated_click_candidate_count"]) if state else 0,
        "friction_covered":int(state["friction_covered_session_count"]) if state else 0,
        "partial_sessions":int(state["partial_session_count"]) if state else 0,
        "session_start_days":int(dimension_counts["session_start_days"]),
        "window_start":window["window_start"],"window_end":window["window_end"],
        "max_timeline_generation":int(state["max_timeline_generation"]) if state else 0,
        "max_friction_generation":int(state["max_friction_generation"]) if state else 0,
    }
    count=aggregate["session_count"]
    if count>MAX_USER_ROLLUP_SESSIONS:
        raise ValueError("user_rollup_session_limit_exceeded")
    dims={
        "user_unique_page_count":int(dimension_counts["pages"]),
        "user_unique_tab_count":int(dimension_counts["tabs"]),
        "user_unique_panel_count":int(dimension_counts["panels"]),
    }
    partial=int(aggregate["partial_sessions"])>0
    generation=int(job["requested_generation"])
    base={
        "user_observed_session_count":count,
        "user_observed_event_count":int(aggregate["event_count"]),
        "user_feature_view_count":int(aggregate["feature_view_count"]),
        "user_feature_interaction_count":int(aggregate["interaction_count"]),
        "user_session_start_days_count":int(aggregate["session_start_days"]),
        **dims,
    }
    values={}
    for key,value in base.items():
        producer_partial=key in {"user_feature_view_count","user_feature_interaction_count"}
        values[key]=_feature_value(
            key,value,generation,eligible=count,
            quality_status="partial" if partial or producer_partial else "valid",
            notes=("producer_coverage_surface_limited",) if producer_partial else (),
        )
    friction_covered=int(aggregate["friction_covered"])
    values["user_repeated_click_candidate_count"]=_feature_value(
        "user_repeated_click_candidate_count",
        int(aggregate["repeated_click_count"]) if friction_covered==count and count else None,
        generation,eligible=count,missing=count-friction_covered,
        quality_status="partial" if friction_covered<count or partial else "valid",
        notes=("phase5_candidate_only",),
    )
    generations={
        "user_rollup_generation":generation,
        "phase3_timeline_max":int(aggregate["max_timeline_generation"] or 0),
        "phase5_friction_max":int(aggregate["max_friction_generation"] or 0),
    }
    with conn.transaction():
        consent=conn.execute(
            "SELECT product_analytics FROM analytics_consents WHERE user_id=%s FOR SHARE",(user_id,)
        ).fetchone()
        locked=conn.execute(
            """SELECT requested_generation,status,lease_owner,lease_expires_at
               FROM analytics_user_feature_jobs WHERE user_id=%s FOR UPDATE""",(user_id,)
        ).fetchone()
        if not locked or locked["status"]!="running" or locked["lease_owner"]!=owner:
            return False
        if not consent or not consent["product_analytics"]:
            conn.execute("DELETE FROM analytics_feature_materializations WHERE owner_user_id=%s AND entity_scope='user'",(user_id,))
            conn.execute("DELETE FROM analytics_user_feature_contributions WHERE user_id=%s",(user_id,))
            conn.execute(
                """UPDATE analytics_user_feature_jobs SET status='cancelled',lease_owner=NULL,
                   lease_expires_at=NULL,last_error_code='consent_inactive',updated_at=now()
                   WHERE user_id=%s""",(user_id,),
            )
            return True
        if int(locked["requested_generation"])!=generation:
            conn.execute(
                """UPDATE analytics_user_feature_jobs SET status='pending',lease_owner=NULL,
                   lease_expires_at=NULL,available_at=now(),
                   last_error_code='requested_generation_changed_before_publish',updated_at=now()
                   WHERE user_id=%s""",(user_id,),
            )
            return False
        now=conn.execute("SELECT now() AS ts").fetchone()["ts"]
        if not locked["lease_expires_at"] or locked["lease_expires_at"]<=now:
            raise RuntimeError("user_feature_job_lease_lost")
        if count==0:
            conn.execute("DELETE FROM analytics_feature_materializations WHERE owner_user_id=%s AND entity_scope='user'",(user_id,))
            conn.execute(
                """UPDATE analytics_user_feature_jobs SET status='completed',completed_generation=%s,
                   lease_owner=NULL,lease_expires_at=NULL,last_error_code=NULL,updated_at=now()
                   WHERE user_id=%s AND requested_generation=%s""",(generation,user_id,generation),
            )
            return True
        _ensure_user_definitions(conn)
        conn.execute(
            """UPDATE analytics_feature_materializations
               SET publication_status='superseded',
                   valid_to=COALESCE(valid_to,GREATEST(%s,valid_from))
               WHERE owner_user_id=%s AND entity_scope='user' AND computation_version=%s
                 AND publication_status='published'""",(now,user_id,USER_ROLLUP_VERSION),
        )
        previous=conn.execute(
            """SELECT COALESCE(max(materialization_version),0) AS v
               FROM analytics_feature_materializations
               WHERE owner_user_id=%s AND entity_scope='user' AND entity_id=%s AND computation_version=%s""",
            (user_id,str(user_id),USER_ROLLUP_VERSION),
        ).fetchone()["v"]
        mat_id=conn.execute(
            """INSERT INTO analytics_feature_materializations
               (owner_user_id,analytics_session_id,entity_scope,entity_id,observation_window_start,
                observation_window_end,knowledge_cutoff,source_generations,source_schema_versions,
                computation_version,materialization_version,data_quality,publication_status,
                computed_at,published_at,valid_from)
               VALUES (%s,NULL,'user',%s,%s,%s,%s,%s,%s,%s,%s,%s,'published',%s,%s,%s)
               RETURNING id""",
            (user_id,str(user_id),aggregate["window_start"],aggregate["window_end"],now,
             Jsonb(generations),Jsonb({"phase3_timeline":"journey-v1","phase5_friction":"ux-friction-v1"}),
             USER_ROLLUP_VERSION,int(previous)+1,
             Jsonb({"status":"partial" if partial or friction_covered<count else "valid",
                    "contributed_sessions":count,"friction_covered_sessions":friction_covered}),
             now,now,now),
        ).fetchone()["id"]
        for key,item in values.items():
            conn.execute(
                """INSERT INTO analytics_feature_values
                   (materialization_id,feature_key,definition_version,value,value_type,
                    availability_status,reason_code,quality,source_generation_refs)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (mat_id,key,item["definition_version"],
                 Jsonb(item["value"]) if item["value"] is not None else None,
                 item["value_type"],item["availability_status"],item["reason_code"],
                 Jsonb(item["quality"]),Jsonb(item["source_generations"])),
            )
        conn.execute(
            """UPDATE analytics_user_feature_jobs SET status='completed',completed_generation=%s,
               lease_owner=NULL,lease_expires_at=NULL,last_error_code=NULL,updated_at=now()
               WHERE user_id=%s AND requested_generation=%s""",(generation,user_id,generation),
        )
    return True
