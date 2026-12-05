"""Self-scoped, bounded Phase 6 Feature Store read APIs."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from analytics_service.db import get_conn
from analytics_service.identity import current_user
from analytics_service.feature_store.registry import list_definitions

router = APIRouter(prefix="/features", tags=["analytics-features"])


@router.get("/definitions")
def definitions():
    items = list_definitions()
    return {"items": items, "count": len(items)}


@router.get("/me")
def my_user_features(user=Depends(current_user), conn=Depends(get_conn)):
    user_id=user["id"]
    consent=conn.execute(
        "SELECT product_analytics FROM analytics_consents WHERE user_id=%s",(user_id,)
    ).fetchone()
    if not consent or not consent["product_analytics"]:
        raise HTTPException(status_code=404,detail="user_feature_materialization_unavailable")
    materialization=conn.execute(
        """SELECT id,computation_version,materialization_version,observation_window_start,
                  observation_window_end,knowledge_cutoff,source_generations,source_schema_versions,
                  data_quality,freshness_status,computed_at,published_at
           FROM analytics_feature_materializations
           WHERE owner_user_id=%s AND entity_scope='user' AND entity_id=%s
             AND publication_status='published'
           ORDER BY materialization_version DESC LIMIT 1""",(user_id,str(user_id)),
    ).fetchone()
    if not materialization:
        raise HTTPException(status_code=404,detail="user_feature_materialization_unavailable")
    job=conn.execute(
        "SELECT requested_generation,completed_generation FROM analytics_user_feature_jobs WHERE user_id=%s",
        (user_id,),
    ).fetchone()
    stale=materialization["freshness_status"]!="fresh" or (
        job is not None and int(job["requested_generation"])>int(job["completed_generation"])
    )
    rows=conn.execute(
        """SELECT v.feature_key,v.definition_version,v.value,v.value_type,v.availability_status,
                  v.reason_code,v.quality,v.source_generation_refs,d.algorithm_version,d.definition
           FROM analytics_feature_values v JOIN analytics_feature_definitions d
             ON d.feature_key=v.feature_key AND d.definition_version=v.definition_version
           WHERE v.materialization_id=%s ORDER BY v.feature_key""",(materialization["id"],),
    ).fetchall()
    return {
        "entity_scope":"user","entity_id":str(user_id),
        "observation_window":{
            "start":materialization["observation_window_start"].isoformat() if materialization["observation_window_start"] else None,
            "end":materialization["observation_window_end"].isoformat() if materialization["observation_window_end"] else None,
        },
        "point_in_time":{"knowledge_cutoff":materialization["knowledge_cutoff"].isoformat()},
        "materialization":{
            "computation_version":materialization["computation_version"],
            "materialization_version":materialization["materialization_version"],
            "source_generations":materialization["source_generations"],
            "source_schema_versions":materialization["source_schema_versions"],
            "data_quality":materialization["data_quality"],
            "computed_at":materialization["computed_at"].isoformat(),
            "published_at":materialization["published_at"].isoformat(),
            "freshness_status":"stale" if stale else materialization["freshness_status"],
        },
        "features":[{
            "feature_key":row["feature_key"],"definition_version":row["definition_version"],
            "algorithm_version":row["algorithm_version"],
            "value":None if stale else row["value"],"value_type":"null" if stale else row["value_type"],
            "availability_status":"stale" if stale else row["availability_status"],
            "reason_code":"source_generation_changed" if stale else row["reason_code"],
            "quality":row["quality"],"source_generations":row["source_generation_refs"],
            "definition":row["definition"],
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
        if value is not None and value.tzinfo is None:
            raise HTTPException(status_code=422, detail="timezone_aware_timestamps_required")
    session = conn.execute(
        """SELECT s.id,s.started_at,s.last_activity_at,s.session_status,c.processed_generation
           FROM analytics_sessions s JOIN analytics_reconstruction_checkpoints c
             ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
           WHERE s.id=%s AND s.user_id=%s""",
        (session_id,user["id"]),
    ).fetchone()
    if not session:
        raise HTTPException(status_code=404, detail="session_not_found")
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
    stale = int(source_generations.get("phase3_timeline",0)) != int(session["processed_generation"])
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
