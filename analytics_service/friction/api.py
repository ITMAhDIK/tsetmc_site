"""Self-scoped, bounded APIs for consented Phase 5 UX friction findings."""
from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from analytics_service.db import get_conn
from analytics_service.identity import current_user
from analytics_service.friction.taxonomy import IMPLEMENTED_SIGNAL_CODES

router = APIRouter(prefix="/friction", tags=["analytics-friction"])
CLASSIFICATIONS = frozenset({
    "candidate","probable","confirmed_technical_failure","ambiguous",
    "incomplete","insufficient_evidence","suppressed",
})


def _summary(conn, user_id):
    grouped = conn.execute(
        """SELECT f.signal_code,f.classification,f.severity,
                  COUNT(*)::bigint AS finding_count,
                  SUM(f.occurrence_count)::bigint AS observed_clicks
           FROM analytics_friction_findings f
           JOIN analytics_sessions s ON s.id=f.analytics_session_id
           WHERE s.user_id=%s
           GROUP BY f.signal_code,f.classification,f.severity
           ORDER BY f.signal_code,f.classification""",
        (user_id,),
    ).fetchall()
    jobs = conn.execute(
        """SELECT j.status,COUNT(*)::bigint AS job_count
           FROM analytics_friction_jobs j
           JOIN analytics_sessions s ON s.id=j.analytics_session_id
           WHERE s.user_id=%s GROUP BY j.status ORDER BY j.status""",
        (user_id,),
    ).fetchall()
    return {
        "implemented_signal_codes": sorted(IMPLEMENTED_SIGNAL_CODES),
        "findings": [dict(row) for row in grouped],
        "processing": [dict(row) for row in jobs],
        "interpretation": "A repeated click burst is a low-severity candidate pattern, not proof of frustration or technical failure.",
    }


def _finding_rows(conn, user_id, *, session_id=None, signal_code=None,
                  classification=None, limit=50, after_created_at=None, after_friction_id=None):
    if (after_created_at is None) != (after_friction_id is None):
        raise HTTPException(status_code=422, detail="both pagination cursor fields are required")
    where = ["s.user_id=%s"]
    params = [user_id]
    if session_id is not None:
        where.append("f.analytics_session_id=%s")
        params.append(session_id)
    if signal_code is not None:
        if signal_code not in IMPLEMENTED_SIGNAL_CODES:
            raise HTTPException(status_code=422, detail="unsupported or not-yet-implemented signal code")
        where.append("f.signal_code=%s")
        params.append(signal_code)
    if classification is not None:
        if classification not in CLASSIFICATIONS:
            raise HTTPException(status_code=422, detail="invalid friction classification")
        where.append("f.classification=%s")
        params.append(classification)
    if after_created_at is not None:
        where.append("(f.created_at,f.friction_id)<(%s,%s)")
        params.extend([after_created_at,after_friction_id])
    params.append(limit + 1)
    rows = conn.execute(
        """SELECT f.friction_id,f.analytics_session_id,f.signal_code,f.target_id,
                  f.classification,f.severity,f.first_observed_at,f.last_observed_at,
                  f.occurrence_count,f.evidence_count,f.evidence_completeness,
                  f.detection_algorithm_version,f.policy_version,
                  f.source_timeline_generation,f.source_loop_generation,f.created_at,
                  (SELECT COUNT(*)::integer FROM analytics_friction_evidence ev
                   WHERE ev.friction_id=f.friction_id AND ev.evidence_type='loop') AS associated_loop_count
           FROM analytics_friction_findings f
           JOIN analytics_sessions s ON s.id=f.analytics_session_id
           WHERE """ + " AND ".join(where) +
        " ORDER BY f.created_at DESC,f.friction_id DESC LIMIT %s",
        tuple(params),
    ).fetchall()
    more = len(rows) > limit
    rows = rows[:limit]
    items = [{
        "friction_id": str(row["friction_id"]),
        "analytics_session_id": str(row["analytics_session_id"]),
        "signal_code": row["signal_code"],
        "target_id": row["target_id"],
        "classification": row["classification"],
        "severity": row["severity"],
        "first_observed_at": row["first_observed_at"].isoformat(),
        "last_observed_at": row["last_observed_at"].isoformat(),
        "occurrence_count": row["occurrence_count"],
        "evidence_count": row["evidence_count"],
        "evidence_completeness": row["evidence_completeness"],
        "associated_loop_count": row["associated_loop_count"],
        "detection_algorithm_version": row["detection_algorithm_version"],
        "policy_version": row["policy_version"],
        "source_timeline_generation": row["source_timeline_generation"],
        "source_loop_generation": row["source_loop_generation"],
        "created_at": row["created_at"].isoformat(),
    } for row in rows]
    next_cursor = None
    if more and rows:
        next_cursor = {
            "after_created_at": rows[-1]["created_at"].isoformat(),
            "after_friction_id": str(rows[-1]["friction_id"]),
        }
    return {"items": items, "has_more": more, "next_cursor": next_cursor}


@router.get("/me")
def my_friction(user=Depends(current_user), conn=Depends(get_conn)):
    return _summary(conn,user["id"])


@router.get("/me/summary")
def my_friction_summary(user=Depends(current_user), conn=Depends(get_conn)):
    return _summary(conn,user["id"])


@router.get("/me/signals")
def my_friction_signals(
    signal_code: str | None = None,
    classification: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    after_created_at: datetime | None = None,
    after_friction_id: UUID | None = None,
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    return _finding_rows(
        conn,user["id"],signal_code=signal_code,classification=classification,
        limit=limit,after_created_at=after_created_at,after_friction_id=after_friction_id,
    )


@router.get("/me/sessions/{session_id}")
def my_session_friction(
    session_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    session = conn.execute(
        """SELECT id,reconstruction_status,reconstruction_version,event_count
           FROM analytics_sessions WHERE id=%s AND user_id=%s""",
        (session_id,user["id"]),
    ).fetchone()
    if not session:
        raise HTTPException(status_code=404, detail="Analytics session not found")
    job = conn.execute(
        """SELECT source_timeline_generation,source_loop_generation,status,attempts,
                  last_error_code,updated_at
           FROM analytics_friction_jobs WHERE analytics_session_id=%s""",
        (session_id,),
    ).fetchone()
    findings = _finding_rows(conn,user["id"],session_id=session_id,limit=limit)
    return {
        "analytics_session_id": str(session_id),
        "reconstruction_status": session["reconstruction_status"],
        "reconstruction_version": session["reconstruction_version"],
        "event_count": session["event_count"],
        "processing": None if not job else {
            "source_timeline_generation": job["source_timeline_generation"],
            "source_loop_generation": job["source_loop_generation"],
            "status": job["status"],"attempts": job["attempts"],
            "last_error_code": job["last_error_code"],
            "updated_at": job["updated_at"].isoformat(),
        },
        **findings,
    }


@router.get("/me/targets")
def my_friction_targets(
    limit: int = Query(default=25, ge=1, le=100),
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    rows = conn.execute(
        """SELECT f.target_id,f.signal_code,COUNT(*)::bigint AS finding_count,
                  SUM(f.occurrence_count)::bigint AS observed_clicks,
                  MAX(f.last_observed_at) AS last_observed_at
           FROM analytics_friction_findings f
           JOIN analytics_sessions s ON s.id=f.analytics_session_id
           WHERE s.user_id=%s
           GROUP BY f.target_id,f.signal_code
           ORDER BY finding_count DESC,last_observed_at DESC,f.target_id
           LIMIT %s""",
        (user["id"],limit),
    ).fetchall()
    return {"targets":[{
        "target_id":row["target_id"],"signal_code":row["signal_code"],
        "finding_count":row["finding_count"],"observed_clicks":row["observed_clicks"],
        "last_observed_at":row["last_observed_at"].isoformat(),
    } for row in rows]}
