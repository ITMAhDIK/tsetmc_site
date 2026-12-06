"""Self-scoped, bounded Phase 6 Feature Store read APIs."""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from analytics_service.db import get_conn
from analytics_service.identity import current_user
from analytics_service.feature_store.calculator import calculate_session_features
from analytics_service.feature_store.registry import FEATURE_DEFINITIONS, list_definitions

MAX_POINT_IN_TIME_ROWS = 100_000

router = APIRouter(prefix="/features", tags=["analytics-features"])


@router.get("/definitions")
def definitions():
    items = list_definitions()
    return {"items": items, "count": len(items)}


@router.get("/me")
def my_user_features(
    as_of: datetime | None = None,
    known_at: datetime | None = None,
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    """Read the latest user rollup or a bitemporal completed-session snapshot.

    User-level PIT is intentionally conservative: as_of must not cut through an
    observed session. known_at refers to when the Feature Store published/invalidated
    a materialization, not the raw event's received_at timestamp.
    """
    if (as_of is None) != (known_at is None):
        raise HTTPException(status_code=422, detail="as_of_and_known_at_must_be_supplied_together")
    for value in (as_of, known_at):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise HTTPException(status_code=422, detail="timezone_aware_timestamps_required")
    if as_of is not None and known_at < as_of:
        raise HTTPException(status_code=422, detail="known_at_must_not_precede_as_of")

    user_id = user["id"]
    consent = conn.execute(
        "SELECT product_analytics FROM analytics_consents WHERE user_id=%s", (user_id,)
    ).fetchone()
    if not consent or not consent["product_analytics"]:
        raise HTTPException(status_code=404, detail="user_feature_materialization_unavailable")

    historical = as_of is not None
    if historical:
        materialization = conn.execute(
            """SELECT id,computation_version,materialization_version,observation_window_start,
                      observation_window_end,knowledge_cutoff,source_generations,source_schema_versions,
                      data_quality,freshness_status,computed_at,published_at,valid_from,valid_to,
                      publication_status
               FROM analytics_feature_materializations
               WHERE owner_user_id=%s AND entity_scope='user' AND entity_id=%s
                 AND publication_status IN ('published','superseded')
                 AND observation_window_end IS NOT NULL
                 AND observation_window_end<=%s
                 AND knowledge_cutoff<=%s AND published_at<=%s AND valid_from<=%s
                 AND (valid_to IS NULL OR valid_to>%s)
               ORDER BY valid_from DESC,materialization_version DESC LIMIT 1""",
            (user_id, str(user_id), as_of, known_at, known_at, known_at, known_at),
        ).fetchone()
        if not materialization:
            raise HTTPException(
                status_code=404, detail="point_in_time_user_materialization_unavailable"
            )
        # Historical validity is determined by the bitemporal interval above. A
        # materialization becoming stale today does not invalidate its past value.
        stale = False
    else:
        materialization = conn.execute(
            """SELECT id,computation_version,materialization_version,observation_window_start,
                      observation_window_end,knowledge_cutoff,source_generations,source_schema_versions,
                      data_quality,freshness_status,computed_at,published_at,valid_from,valid_to,
                      publication_status
               FROM analytics_feature_materializations
               WHERE owner_user_id=%s AND entity_scope='user' AND entity_id=%s
                 AND publication_status='published'
               ORDER BY materialization_version DESC LIMIT 1""",
            (user_id, str(user_id)),
        ).fetchone()
        if not materialization:
            raise HTTPException(status_code=404, detail="user_feature_materialization_unavailable")
        job = conn.execute(
            "SELECT requested_generation,completed_generation FROM analytics_user_feature_jobs WHERE user_id=%s",
            (user_id,),
        ).fetchone()
        stale = materialization["freshness_status"] != "fresh" or (
            job is not None and int(job["requested_generation"]) > int(job["completed_generation"])
        )

    rows = conn.execute(
        """SELECT v.feature_key,v.definition_version,v.value,v.value_type,v.availability_status,
                  v.reason_code,v.quality,v.source_generation_refs,d.algorithm_version,d.definition
           FROM analytics_feature_values v JOIN analytics_feature_definitions d
             ON d.feature_key=v.feature_key AND d.definition_version=v.definition_version
           WHERE v.materialization_id=%s ORDER BY v.feature_key""",
        (materialization["id"],),
    ).fetchall()
    return {
        "entity_scope": "user",
        "entity_id": str(user_id),
        "observation_window": {
            "start": materialization["observation_window_start"].isoformat()
                    if materialization["observation_window_start"] else None,
            "end": materialization["observation_window_end"].isoformat()
                  if materialization["observation_window_end"] else None,
        },
        "point_in_time": {
            "as_of": as_of.isoformat() if as_of else None,
            "known_at": known_at.isoformat() if known_at else None,
            "knowledge_cutoff": materialization["knowledge_cutoff"].isoformat(),
            "semantics": "completed_session_rollup" if historical else "latest_published",
        },
        "materialization": {
            "computation_version": materialization["computation_version"],
            "materialization_version": materialization["materialization_version"],
            "source_generations": materialization["source_generations"],
            "source_schema_versions": materialization["source_schema_versions"],
            "data_quality": materialization["data_quality"],
            "computed_at": materialization["computed_at"].isoformat(),
            "published_at": materialization["published_at"].isoformat(),
            "valid_from": materialization["valid_from"].isoformat()
                         if materialization["valid_from"] else None,
            "valid_to": materialization["valid_to"].isoformat()
                       if materialization["valid_to"] else None,
            "publication_status": materialization["publication_status"],
            "freshness_status": (
                "historical_snapshot" if historical
                else ("stale" if stale else materialization["freshness_status"])
            ),
        },
        "features": [{
            "feature_key": row["feature_key"],
            "definition_version": row["definition_version"],
            "algorithm_version": row["algorithm_version"],
            "value": None if stale else row["value"],
            "value_type": "null" if stale else row["value_type"],
            "availability_status": "stale" if stale else row["availability_status"],
            "reason_code": "source_generation_changed" if stale else row["reason_code"],
            "quality": row["quality"],
            "source_generations": row["source_generation_refs"],
            "definition": row["definition"],
        } for row in rows],
    }


@router.get("/me/sessions/{session_id}")
def my_session_features(
    session_id: UUID,
    as_of: datetime | None = None,
    known_at: datetime | None = None,
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    if (as_of is None) != (known_at is None):
        raise HTTPException(status_code=422, detail="as_of_and_known_at_must_be_supplied_together")
    for value in (as_of, known_at):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise HTTPException(status_code=422, detail="timezone_aware_timestamps_required")
    session = conn.execute(
        """SELECT s.id,s.started_at,s.last_activity_at,s.session_status,s.reconstruction_status,
                  c.processed_generation
           FROM analytics_sessions s
           JOIN analytics_reconstruction_checkpoints c
             ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
           JOIN analytics_consents co ON co.user_id=s.user_id AND co.product_analytics=TRUE
           WHERE s.id=%s AND s.user_id=%s""",
        (session_id,user["id"]),
    ).fetchone()
    if not session:
        raise HTTPException(status_code=404, detail="session_not_found")

    # A caller-supplied (as_of, known_at) pair requests an arbitrary point-in-time
    # view, not the nearest completed-session snapshot. Recompute from the bounded
    # Phase 3 projection so delayed events are included only after received_at <= known_at.
    reconstruction_pending=conn.execute(
        """SELECT EXISTS(
             SELECT 1 FROM analytics_reconstruction_jobs
             WHERE user_id=%s AND identity_session_id=(
               SELECT identity_session_id FROM analytics_sessions WHERE id=%s)
               AND status IN ('pending','running','failed')
           ) AS pending""",(user["id"],session_id),
    ).fetchone()["pending"]
    if as_of is not None:
        rows=conn.execute(
            """SELECT id,event_order,client_instance_id,client_sequence,event_name,page_key,
                      tab_key,panel_key,target_id,effective_event_time,received_at,
                      chronology_status,entry_status
               FROM analytics_timeline_entries
               WHERE analytics_session_id=%s
               ORDER BY effective_event_time,received_at,event_order,id
               LIMIT %s""",
            (session_id,MAX_POINT_IN_TIME_ROWS+1),
        ).fetchall()
        if len(rows)>MAX_POINT_IN_TIME_ROWS:
            raise HTTPException(status_code=413,detail="point_in_time_timeline_limit_exceeded")
        generations={"phase3_timeline":int(session["processed_generation"])}
        values=calculate_session_features(
            rows,session_id=str(session_id),as_of=as_of,known_at=known_at,
            source_generations=generations,session_status=session["session_status"],
            reconstruction_status=session["reconstruction_status"],
        )
        for key,definition in FEATURE_DEFINITIONS.items():
            if definition.entity_scope=="session" and key not in values:
                reason=("point_in_time_phase5_snapshot_unavailable"
                        if definition.feature_group=="friction"
                        else "point_in_time_source_unavailable")
                values[key]={
                    "value":None,"value_type":"null","availability_status":"unavailable",
                    "reason_code":reason,
                    "quality":{"status":"unknown","eligible_observation_count":None,
                               "excluded_observation_count":None,"missing_source_count":1,
                               "coverage_ratio":None,"coverage_denominator":None,"notes":[]},
                    "source_generations":generations,
                    "definition_version":definition.definition_version,
                    "algorithm_version":definition.algorithm_version,
                }
        definitions_by_key={item["feature_key"]:item for item in list_definitions()}
        computed_at=datetime.now(timezone.utc)
        return {
            "entity_scope":"session","entity_id":str(session_id),
            "observation_window":{"start":session["started_at"].isoformat(),"end":as_of.isoformat()},
            "point_in_time":{
                "as_of":as_of.isoformat(),"known_at":known_at.isoformat(),
                "knowledge_cutoff":known_at.isoformat(),
            },
            "materialization":{
                "computation_version":"point-in-time-on-demand-v1",
                "materialization_version":None,"source_generations":generations,
                "source_schema_versions":{"phase3_timeline":"journey-v1"},
                "data_quality":{"status":"partial" if session["reconstruction_status"]!="trusted"
                                or session["session_status"]!="ended_observed" else "valid",
                                "reconstruction_status":session["reconstruction_status"]},
                "computed_at":computed_at.isoformat(),"published_at":None,
                "publication_status":"ephemeral",
                "freshness_status":"stale" if reconstruction_pending else "fresh",
            },
            "features":[{
                "feature_key":key,"definition_version":item["definition_version"],
                "algorithm_version":item["algorithm_version"],
                "value":None if reconstruction_pending else item["value"],
                "value_type":"null" if reconstruction_pending else item["value_type"],
                "availability_status":"stale" if reconstruction_pending else item["availability_status"],
                "reason_code":"timeline_reconstruction_pending" if reconstruction_pending else item["reason_code"],
                "quality":item["quality"],"source_generations":item["source_generations"],
                "definition":definitions_by_key[key],
            } for key,item in sorted(values.items())],
        }

    clauses = ["m.analytics_session_id=%s","m.owner_user_id=%s",
               "m.entity_scope='session'","m.publication_status IN ('published','superseded')"]
    params = [session_id,user["id"]]
    if as_of is not None:
        clauses.extend(["m.observation_window_end<=%s","m.valid_from<=%s"])
        params.extend([as_of,as_of])
    if known_at is not None:
        clauses.append("m.published_at<=%s")
        params.append(known_at)
    materialization = conn.execute(
        """SELECT m.id,m.computation_version,m.materialization_version,
                  m.observation_window_start,m.observation_window_end,m.knowledge_cutoff,
                  m.source_generations,m.source_schema_versions,m.data_quality,m.freshness_status,
                  m.computed_at,m.published_at,m.valid_from,m.valid_to,m.publication_status
           FROM analytics_feature_materializations m
           WHERE """ + " AND ".join(clauses) +
        " ORDER BY m.published_at DESC,m.materialization_version DESC LIMIT 1",
        tuple(params),
    ).fetchone()
    if not materialization:
        raise HTTPException(
            status_code=404,
            detail="point_in_time_materialization_unavailable" if as_of is not None
                   else "feature_materialization_not_ready",
        )
    current_friction = conn.execute(
        """SELECT source_timeline_generation,status FROM analytics_friction_jobs
           WHERE analytics_session_id=%s""", (session_id,),
    ).fetchone()
    source_generations = materialization["source_generations"]
    stale = reconstruction_pending or int(source_generations.get("phase3_timeline",0)) != int(session["processed_generation"])
    stored_friction_generation = source_generations.get("phase5_friction")
    if stored_friction_generation is None:
        stale = stale or bool(
            current_friction and current_friction["status"] == "completed"
            and int(current_friction["source_timeline_generation"]) == int(session["processed_generation"])
        )
    else:
        stale = stale or not (
            current_friction and current_friction["status"] == "completed"
            and int(current_friction["source_timeline_generation"]) == int(stored_friction_generation)
            and int(stored_friction_generation) == int(session["processed_generation"])
        )
    rows = conn.execute(
        """SELECT v.feature_key,v.definition_version,v.value,v.value_type,
                  v.availability_status,v.reason_code,v.quality,v.source_generation_refs,
                  d.algorithm_version,d.definition
           FROM analytics_feature_values v
           JOIN analytics_feature_definitions d
             ON d.feature_key=v.feature_key AND d.definition_version=v.definition_version
           WHERE v.materialization_id=%s
           ORDER BY v.feature_key,v.definition_version""",
        (materialization["id"],),
    ).fetchall()
    return {
        "entity_scope": "session",
        "entity_id": str(session_id),
        "observation_window": {
            "start": materialization["observation_window_start"].isoformat()
                    if materialization["observation_window_start"] else None,
            "end": materialization["observation_window_end"].isoformat()
                  if materialization["observation_window_end"] else None,
        },
        "point_in_time": {
            "as_of": as_of.isoformat() if as_of else None,
            "known_at": known_at.isoformat() if known_at else None,
            "knowledge_cutoff": materialization["knowledge_cutoff"].isoformat(),
        },
        "materialization": {
            "computation_version": materialization["computation_version"],
            "materialization_version": materialization["materialization_version"],
            "source_generations": materialization["source_generations"],
            "source_schema_versions": materialization["source_schema_versions"],
            "data_quality": materialization["data_quality"],
            "computed_at": materialization["computed_at"].isoformat(),
            "published_at": materialization["published_at"].isoformat(),
            "publication_status": materialization["publication_status"],
            "freshness_status": "stale" if stale else materialization["freshness_status"],
        },
        "features": [{
            "feature_key": row["feature_key"],
            "definition_version": row["definition_version"],
            "algorithm_version": row["algorithm_version"],
            "value": None if stale else row["value"],
            "value_type": "null" if stale else row["value_type"],
            "availability_status": "stale" if stale else row["availability_status"],
            "reason_code": "source_generation_changed" if stale else row["reason_code"],
            "quality": row["quality"],
            "source_generations": row["source_generation_refs"],
            "definition": row["definition"],
        } for row in rows],
    }
