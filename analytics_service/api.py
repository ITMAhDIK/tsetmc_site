"""Public and administrator API for the independent Product Analytics service."""
from __future__ import annotations
import os
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from analytics_service.db import get_conn, lifespan_pool
from analytics_service.identity import current_user
from analytics_service.friction.api import router as friction_router
from analytics_service.feature_store.api import router as feature_router
from analytics_service.admin_dashboard_api import router as admin_dashboard_router
from analytics_service.service import (
    DEFAULT_RETENTION_DAYS, get_consent, heatmap, normalize_page_path,
    funnel, overview, purge_expired_events, retention,
    top_pages, update_consent, user_event_history, repeated_paths,
)

class _RequestBodyTooLarge(Exception):
    pass

class RequestBodyLimitMiddleware:
    """Reject oversized request bodies before FastAPI buffers/parses JSON."""
    def __init__(self, app, max_body_bytes: int = 64 * 1024):
        self.app, self.max_body_bytes = app, max_body_bytes
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") in {"GET", "HEAD", "OPTIONS"}:
            await self.app(scope, receive, send)
            return
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        raw_length = headers.get(b"content-length")
        if raw_length is not None:
            try:
                declared = int(raw_length)
            except (TypeError, ValueError):
                response = JSONResponse({"detail": "invalid content length"}, status_code=400)
                await response(scope, receive, send)
                return
            if declared < 0 or declared > self.max_body_bytes:
                response = JSONResponse({"detail": "request body too large"}, status_code=413)
                await response(scope, receive, send)
                return
        received = 0
        async def guarded_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body_bytes:
                    raise _RequestBodyTooLarge
            return message
        try:
            await self.app(scope, guarded_receive, send)
        except _RequestBodyTooLarge:
            response = JSONResponse({"detail": "request body too large"}, status_code=413)
            await response(scope, receive, send)

router = APIRouter(prefix="/analytics", tags=["analytics"])
CONSENT_VERSION = os.getenv("SAAS_ANALYTICS_CONSENT_VERSION", "v1")[:24]

def _require(principal: dict, permission: str) -> None:
    permissions = principal.get("permissions")
    if not isinstance(permissions, list) or permission not in permissions:
        raise HTTPException(status_code=403, detail="permission denied")
    if permission in {"analytics.users.read", "analytics.retention.manage"}:
        roles = principal.get("roles")
        if not isinstance(roles, list) or "superadmin" not in roles:
            raise HTTPException(status_code=403, detail="superadmin role required")
        verified = principal.get("mfa_verified_at")
        if not principal.get("mfa_enabled") or not verified:
            raise HTTPException(status_code=403, detail="recent privileged MFA verification is required")
        try:
            if isinstance(verified, datetime):
                verified_at = verified
            elif isinstance(verified, str):
                verified_at = datetime.fromisoformat(verified.replace("Z", "+00:00"))
            else:
                raise ValueError("invalid MFA timestamp")
            if verified_at.tzinfo is None:
                raise ValueError("MFA timestamp must be timezone-aware")
            age = datetime.now(timezone.utc) - verified_at.astimezone(timezone.utc)
            if age < timedelta(seconds=-120) or age > timedelta(minutes=15):
                raise ValueError("MFA verification is not recent")
        except (TypeError, ValueError, OverflowError):
            raise HTTPException(status_code=403, detail="recent privileged MFA verification is required") from None

class ConsentBody(BaseModel):
    product_analytics: bool

class EventInput(BaseModel):
    client_event_id: UUID
    event_name: Literal["page_view", "click", "navigation", "scroll", "active_time", "feature_view"]
    page_path: str = Field(min_length=1, max_length=300)
    component_id: str | None = Field(default=None, max_length=80)
    element_role: str | None = Field(default=None, max_length=80)
    viewport_width: int | None = Field(default=None, ge=1, le=10_000)
    viewport_height: int | None = Field(default=None, ge=1, le=10_000)
    scroll_depth_pct: float | None = Field(default=None, ge=0, le=100)
    active_duration_ms: int | None = Field(default=None, ge=0, le=180_000)
    x_pct: float | None = Field(default=None, ge=0, le=100)
    y_pct: float | None = Field(default=None, ge=0, le=100)
    @field_validator("viewport_width", "viewport_height", "active_duration_ms", mode="before")
    @classmethod
    def reject_boolean_integers(cls, value):
        if isinstance(value, bool):
            raise ValueError("boolean values are not valid numeric measurements")
        return value
    @field_validator("scroll_depth_pct", "x_pct", "y_pct", mode="before")
    @classmethod
    def reject_boolean_percentages(cls, value):
        if isinstance(value, bool):
            raise ValueError("boolean values are not valid percentages")
        return value
    @model_validator(mode="after")
    def coordinate_pair(self):
        if (self.x_pct is None) != (self.y_pct is None):
            raise ValueError("x_pct and y_pct must be supplied together")
        return self

class EventBatch(BaseModel):
    events: list[EventInput] = Field(min_length=1, max_length=50)


@router.get("/internal/metrics", include_in_schema=False)
def feature_store_metrics(authorization: str | None = Header(default=None), conn=Depends(get_conn)):
    expected=os.getenv("ANALYTICS_METRICS_TOKEN","").strip()
    supplied=authorization.removeprefix("Bearer ").strip() if isinstance(authorization,str) else ""
    if not expected or not secrets.compare_digest(supplied,expected):
        raise HTTPException(status_code=404,detail="not_found")
    feature=conn.execute(
        """SELECT count(*) FILTER (WHERE status='pending')::bigint AS pending,
                  count(*) FILTER (WHERE status='running')::bigint AS running,
                  count(*) FILTER (WHERE status='failed')::bigint AS failed,
                  count(*) FILTER (WHERE status='running' AND lease_expires_at<now())::bigint AS expired
           FROM analytics_feature_jobs"""
    ).fetchone()
    feature_age=conn.execute(
        """SELECT COALESCE(EXTRACT(EPOCH FROM (now()-min(available_at))),0)::double precision AS seconds
           FROM analytics_feature_jobs WHERE status='pending'"""
    ).fetchone()["seconds"]
    user=conn.execute(
        """SELECT count(*) FILTER (WHERE status='pending')::bigint AS pending,
                  count(*) FILTER (WHERE status='running')::bigint AS running,
                  count(*) FILTER (WHERE status='failed')::bigint AS failed,
                  count(*) FILTER (WHERE status='running' AND lease_expires_at<now())::bigint AS expired
           FROM analytics_user_feature_jobs"""
    ).fetchone()
    user_age=conn.execute(
        """SELECT COALESCE(EXTRACT(EPOCH FROM (now()-min(available_at))),0)::double precision AS seconds
           FROM analytics_user_feature_jobs WHERE status='pending'"""
    ).fetchone()["seconds"]
    stale=conn.execute(
        """SELECT count(*)::bigint AS n FROM analytics_feature_materializations
           WHERE publication_status='published' AND freshness_status='stale'"""
    ).fetchone()["n"]
    metrics={
        "analytics_feature_worker_pending_jobs":feature["pending"],
        "analytics_feature_worker_running_jobs":feature["running"],
        "analytics_feature_worker_failed_jobs":feature["failed"],
        "analytics_feature_worker_expired_leases":feature["expired"],
        "analytics_feature_worker_oldest_pending_seconds":feature_age,
        "analytics_user_feature_worker_pending_jobs":user["pending"],
        "analytics_user_feature_worker_running_jobs":user["running"],
        "analytics_user_feature_worker_failed_jobs":user["failed"],
        "analytics_user_feature_worker_expired_leases":user["expired"],
        "analytics_user_feature_worker_oldest_pending_seconds":user_age,
        "analytics_feature_materializations_stale":stale,
    }
    lines=[f"# TYPE {name} gauge" for name in metrics]
    lines.extend(f"{name} {float(value):.6f}" for name,value in metrics.items())
    return Response("\n".join(lines)+"\n",media_type="text/plain; version=0.0.4; charset=utf-8")


@router.get("/consent")
def consent_status(user=Depends(current_user), conn=Depends(get_conn)):
    return {"consent": get_consent(conn, user_id=user["id"], expected_version=CONSENT_VERSION)}

@router.put("/consent")
def consent_update(body: ConsentBody, user=Depends(current_user), conn=Depends(get_conn)):
    row = update_consent(conn, user_id=user["id"], product_analytics=body.product_analytics,
                         consent_version=CONSENT_VERSION)
    return {"consent": row}

@router.get("/admin/overview")
def admin_overview(days: int = Query(default=30, ge=1, le=730), user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "analytics.read")
    return {"days": days, "overview": overview(conn, days=days)}

@router.get("/admin/pages")
def admin_pages(days: int = Query(default=30, ge=1, le=730), limit: int = Query(default=20, ge=1, le=100),
                user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "analytics.read")
    return {"days": days, "pages": top_pages(conn, days=days, limit=limit)}

@router.get("/admin/heatmap")
def admin_heatmap(page_path: str = Query(min_length=1, max_length=300), days: int = Query(default=30, ge=1, le=730),
                  user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "analytics.read")
    try:
        normalized_path = normalize_page_path(page_path)
        return {"page_path": normalized_path, "days": days, "cells": heatmap(conn, page_path=normalized_path, days=days)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

@router.get("/admin/funnel")
def admin_funnel(steps: list[str] = Query(min_length=2, max_length=5), days: int = Query(default=30, ge=1, le=730),
                 user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "analytics.read")
    try:
        return {"days": days, **funnel(conn, steps=steps, days=days)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

@router.get("/admin/retention")
def admin_retention(days: int = Query(default=180, ge=1, le=730), user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "analytics.read")
    return {"days": days, "cohorts": retention(conn, days=days)}

@router.get("/admin/users/{user_id}/events")
def admin_user_events(user_id: UUID, limit: int = Query(default=100, ge=1, le=200),
                      user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "analytics.users.read")
    try:
        events = user_event_history(conn, user_id=user_id, actor_user_id=user["id"], limit=limit)
        return {"user_id": str(user_id), "events": events}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

@router.get("/admin/paths")
def admin_repeated_paths(days: int = Query(default=30, ge=1, le=730), max_steps: int = Query(default=5, ge=2, le=5),
                         min_repetitions: int = Query(default=2, ge=2, le=10_000), limit: int = Query(default=50, ge=1, le=100),
                         user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "analytics.read")
    return {"days": days, "max_steps": max_steps, **repeated_paths(conn, days=days, max_steps=max_steps,
            min_repetitions=min_repetitions, limit=limit)}

@router.get("/admin/users/{user_id}/paths")
def admin_user_repeated_paths(user_id: UUID, days: int = Query(default=30, ge=1, le=730),
                              max_steps: int = Query(default=5, ge=2, le=5),
                              min_repetitions: int = Query(default=2, ge=2, le=10_000),
                              limit: int = Query(default=50, ge=1, le=100),
                              user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "analytics.users.read")
    try:
        return {"user_id": str(user_id), "days": days, "max_steps": max_steps,
                **repeated_paths(conn, days=days, max_steps=max_steps, min_repetitions=min_repetitions,
                                 limit=limit, user_id=user_id, actor_user_id=user["id"])}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

@router.delete("/admin/retention/expired")
def admin_purge_expired(user=Depends(current_user), conn=Depends(get_conn)):
    _require(user, "analytics.retention.manage")
    try:
        days = int(os.getenv("SAAS_ANALYTICS_RETENTION_DAYS", str(DEFAULT_RETENTION_DAYS)))
        deleted = purge_expired_events(conn, retention_days=days, actor_user_id=user["id"])
        return {"deleted_events": deleted, "retention_days": days}
    except ValueError:
        raise HTTPException(status_code=503, detail="Analytics retention configuration is invalid") from None


# Phase 3 reads only materialized projections; GET never starts reconstruction.
from uuid import UUID as _TimelineUUID
from analytics_service.timeline import RECONSTRUCTION_VERSION as _TIMELINE_VERSION

def _timeline_sessions(conn,user_id,limit):
    rows=conn.execute(
        """SELECT s.id,s.started_at,s.last_activity_at,s.ended_at,s.session_status,
                  s.reconstruction_status,s.reconstruction_version,s.event_count,
                  j.status AS job_status,j.last_error_code
           FROM analytics_sessions s
           LEFT JOIN analytics_reconstruction_jobs j
             ON j.user_id=s.user_id AND j.identity_session_id=s.identity_session_id
           WHERE s.user_id=%s ORDER BY s.started_at DESC,s.id DESC LIMIT %s""",
        (user_id,limit)).fetchall()
    return [{
        "analytics_session_id":str(r["id"]),"started_at":r["started_at"].isoformat(),
        "last_activity_at":r["last_activity_at"].isoformat(),
        "ended_at":r["ended_at"].isoformat() if r["ended_at"] else None,
        "session_status":r["session_status"],"reconstruction_status":r["reconstruction_status"],
        "reconstruction_version":r["reconstruction_version"],"event_count":r["event_count"],
        "reconstruction_job_status":r["job_status"],"reconstruction_error_code":r["last_error_code"],
    } for r in rows]

def _timeline_entry(row):
    return {
        "source_event_id":str(row["source_event_id"]),"event_name":row["event_name"],
        "description_code":row["description_code"],"page_key":row["page_key"],
        "tab_key":row["tab_key"],"panel_key":row["panel_key"],"target_id":row["target_id"],
        "scroll_container_id":row["scroll_container_id"],
        "occurred_at":row["effective_event_time"].isoformat(),
        "received_at":row["received_at"].isoformat(),"timeline_position":row["timeline_position"],
        "chronology_status":row["chronology_status"],"sequence_gap_before":row["sequence_gap_before"],
        "navigation_id":str(row["navigation_id"]) if row["navigation_id"] else None,
        "interaction_id":str(row["interaction_id"]) if row["interaction_id"] else None,
        "reconstruction_version":row["reconstruction_version"],"entry_status":row["entry_status"],
    }

@router.get("/timeline")
def own_timeline(limit:int=Query(default=50,ge=1,le=100),
                 user=Depends(current_user),conn=Depends(get_conn)):
    return {"sessions":_timeline_sessions(conn,user["id"],limit),
            "reconstruction_version":_TIMELINE_VERSION}

@router.get("/timeline/sessions/{analytics_session_id}")
def own_session_timeline(analytics_session_id:_TimelineUUID,
                         limit:int=Query(default=50,ge=1,le=100),
                         after_position:int=Query(default=0,ge=0),
                         user=Depends(current_user),conn=Depends(get_conn)):
    session=conn.execute(
        """SELECT id,started_at,last_activity_at,ended_at,session_status,reconstruction_status,
                  reconstruction_version,event_count
           FROM analytics_sessions WHERE id=%s AND user_id=%s""",
        (analytics_session_id,user["id"])).fetchone()
    if not session:
        raise HTTPException(status_code=404,detail="timeline session not found")
    rows=conn.execute(
        """SELECT source_event_id,event_name,description_code,page_key,tab_key,panel_key,target_id,
                  scroll_container_id,effective_event_time,received_at,timeline_position,
                  chronology_status,sequence_gap_before,navigation_id,interaction_id,
                  reconstruction_version,entry_status
           FROM analytics_timeline_entries
           WHERE analytics_session_id=%s AND user_id=%s AND timeline_position>%s
           ORDER BY timeline_position LIMIT %s""",
        (analytics_session_id,user["id"],after_position,limit+1)).fetchall()
    has_more=len(rows)>limit
    rows=rows[:limit]
    return {"session":{"analytics_session_id":str(session["id"]),
            "started_at":session["started_at"].isoformat(),
            "last_activity_at":session["last_activity_at"].isoformat(),
            "ended_at":session["ended_at"].isoformat() if session["ended_at"] else None,
            "session_status":session["session_status"],
            "reconstruction_status":session["reconstruction_status"],
            "reconstruction_version":session["reconstruction_version"],
            "event_count":session["event_count"]},
        "entries":[_timeline_entry(row) for row in rows],
        "next_after_position":rows[-1]["timeline_position"] if has_more and rows else None,
        "has_more":has_more}

@router.get("/admin/users/{user_id}/timeline")
def admin_user_timeline(user_id:_TimelineUUID,limit:int=Query(default=50,ge=1,le=100),
                        user=Depends(current_user),conn=Depends(get_conn)):
    _require(user,"analytics.users.read")
    sessions=_timeline_sessions(conn,user_id,limit)
    conn.execute(
        """INSERT INTO analytics_audit_logs(actor_user_id,action,target_type,target_id)
           VALUES (%s,'analytics.user_timeline.read','user',%s)""",(user["id"],str(user_id)))
    return {"user_id":str(user_id),"sessions":sessions,
            "reconstruction_version":_TIMELINE_VERSION}

# Phase 4: self-scoped, bounded loop projection inspection. No GET path
# triggers detection; the asynchronous worker owns all expensive computation.
@router.get("/loops")
def own_loops(
    limit: int = Query(default=50, ge=1, le=100),
    after_created_at: datetime | None = None,
    after_loop_id: UUID | None = None,
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    if (after_created_at is None) != (after_loop_id is None):
        raise HTTPException(status_code=422, detail="both loop pagination cursor fields are required")
    cursor_sql = ""
    params = [user["id"]]
    if after_created_at is not None:
        cursor_sql = " AND (l.created_at,l.loop_id)<(%s,%s)"
        params.extend([after_created_at, after_loop_id])
    params.append(limit + 1)
    rows = conn.execute(
        """SELECT l.loop_id,l.analytics_session_id,l.pattern_hash,l.canonical_pattern,
                  l.pattern_length,l.occurrence_count,l.first_observed_at,l.last_observed_at,
                  l.total_elapsed_seconds,l.average_cycle_duration_seconds,
                  l.minimum_cycle_duration_seconds,l.maximum_cycle_duration_seconds,
                  l.duration_unavailable_reason,l.chronology_status,l.classification,
                  l.detection_algorithm_version,l.normalization_version,l.policy_version,
                  l.source_timeline_version,l.created_at
           FROM analytics_loop_detections l
           JOIN analytics_sessions s ON s.id=l.analytics_session_id
           WHERE s.user_id=%s""" + cursor_sql +
        " ORDER BY l.created_at DESC,l.loop_id DESC LIMIT %s",
        tuple(params),
    ).fetchall()
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = [{
        "loop_id": str(row["loop_id"]),
        "analytics_session_id": str(row["analytics_session_id"]),
        "pattern_hash": row["pattern_hash"].strip(),
        "pattern": row["canonical_pattern"],
        "pattern_length": row["pattern_length"],
        "occurrence_count": row["occurrence_count"],
        "first_observed_at": row["first_observed_at"].isoformat() if row["first_observed_at"] else None,
        "last_observed_at": row["last_observed_at"].isoformat() if row["last_observed_at"] else None,
        "total_elapsed_seconds": row["total_elapsed_seconds"],
        "average_cycle_duration_seconds": row["average_cycle_duration_seconds"],
        "minimum_cycle_duration_seconds": row["minimum_cycle_duration_seconds"],
        "maximum_cycle_duration_seconds": row["maximum_cycle_duration_seconds"],
        "duration_unavailable_reason": row["duration_unavailable_reason"],
        "chronology_status": row["chronology_status"],
        "classification": row["classification"],
        "detection_algorithm_version": row["detection_algorithm_version"],
        "normalization_version": row["normalization_version"],
        "policy_version": row["policy_version"],
        "source_timeline_version": row["source_timeline_version"],
        "created_at": row["created_at"].isoformat(),
    } for row in rows]
    last = rows[-1] if rows else None
    return {
        "loops": items,
        "has_more": has_more,
        "next_cursor": ({
            "after_created_at": last["created_at"].isoformat(),
            "after_loop_id": str(last["loop_id"]),
        } if has_more and last else None),
    }


@router.get("/loops/sessions/{analytics_session_id}")
def own_session_loops(
    analytics_session_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    session = conn.execute(
        """SELECT id,reconstruction_status,reconstruction_version
           FROM analytics_sessions WHERE id=%s AND user_id=%s""",
        (analytics_session_id,user["id"]),
    ).fetchone()
    if not session:
        raise HTTPException(status_code=404, detail="Analytics session not found")
    job = conn.execute(
        "SELECT status,last_error_code,attempts FROM analytics_loop_detection_jobs WHERE analytics_session_id=%s",
        (analytics_session_id,),
    ).fetchone()
    rows = conn.execute(
        """SELECT loop_id,pattern_hash,canonical_pattern,pattern_length,occurrence_count,
                  first_observed_at,last_observed_at,total_elapsed_seconds,
                  average_cycle_duration_seconds,minimum_cycle_duration_seconds,
                  maximum_cycle_duration_seconds,duration_unavailable_reason,
                  chronology_status,classification,detection_algorithm_version,
                  normalization_version,policy_version,source_timeline_version,created_at
           FROM analytics_loop_detections
           WHERE analytics_session_id=%s
           ORDER BY created_at DESC,loop_id DESC LIMIT %s""",
        (analytics_session_id,limit),
    ).fetchall()
    return {
        "analytics_session_id": str(analytics_session_id),
        "reconstruction_status": session["reconstruction_status"],
        "source_timeline_version": session["reconstruction_version"],
        "processing": ({
            "status": job["status"], "last_error_code": job["last_error_code"],
            "attempts": job["attempts"],
        } if job else {"status": "not_scheduled", "last_error_code": None, "attempts": 0}),
        "loops": [{
            "loop_id": str(row["loop_id"]), "pattern_hash": row["pattern_hash"].strip(),
            "pattern": row["canonical_pattern"], "pattern_length": row["pattern_length"],
            "occurrence_count": row["occurrence_count"],
            "first_observed_at": row["first_observed_at"].isoformat() if row["first_observed_at"] else None,
            "last_observed_at": row["last_observed_at"].isoformat() if row["last_observed_at"] else None,
            "total_elapsed_seconds": row["total_elapsed_seconds"],
            "average_cycle_duration_seconds": row["average_cycle_duration_seconds"],
            "minimum_cycle_duration_seconds": row["minimum_cycle_duration_seconds"],
            "maximum_cycle_duration_seconds": row["maximum_cycle_duration_seconds"],
            "duration_unavailable_reason": row["duration_unavailable_reason"],
            "chronology_status": row["chronology_status"], "classification": row["classification"],
            "detection_algorithm_version": row["detection_algorithm_version"],
            "normalization_version": row["normalization_version"], "policy_version": row["policy_version"],
            "source_timeline_version": row["source_timeline_version"],
            "created_at": row["created_at"].isoformat(),
        } for row in rows],
    }


@router.get("/loops/{loop_id}")
def own_loop_detail(
    loop_id: UUID,
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    row = conn.execute(
        """SELECT l.*,s.user_id FROM analytics_loop_detections l
           JOIN analytics_sessions s ON s.id=l.analytics_session_id
           WHERE l.loop_id=%s AND s.user_id=%s""",
        (loop_id,user["id"]),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Loop not found")
    occurrences = conn.execute(
        """SELECT occurrence_index,started_at,ended_at
           FROM analytics_loop_occurrences WHERE loop_id=%s
           ORDER BY occurrence_index LIMIT 100""",
        (loop_id,),
    ).fetchall()
    return {
        "loop_id": str(row["loop_id"]),
        "analytics_session_id": str(row["analytics_session_id"]),
        "pattern_hash": row["pattern_hash"].strip(),
        "pattern": row["canonical_pattern"],
        "pattern_length": row["pattern_length"], "occurrence_count": row["occurrence_count"],
        "classification": row["classification"], "chronology_status": row["chronology_status"],
        "first_observed_at": row["first_observed_at"].isoformat() if row["first_observed_at"] else None,
        "last_observed_at": row["last_observed_at"].isoformat() if row["last_observed_at"] else None,
        "total_elapsed_seconds": row["total_elapsed_seconds"],
        "average_cycle_duration_seconds": row["average_cycle_duration_seconds"],
        "minimum_cycle_duration_seconds": row["minimum_cycle_duration_seconds"],
        "maximum_cycle_duration_seconds": row["maximum_cycle_duration_seconds"],
        "duration_unavailable_reason": row["duration_unavailable_reason"],
        "detection_algorithm_version": row["detection_algorithm_version"],
        "normalization_version": row["normalization_version"], "policy_version": row["policy_version"],
        "source_timeline_version": row["source_timeline_version"],
        "occurrences": [{
            "occurrence_index": item["occurrence_index"],
            "started_at": item["started_at"].isoformat() if item["started_at"] else None,
            "ended_at": item["ended_at"].isoformat() if item["ended_at"] else None,
        } for item in occurrences],
    }


@asynccontextmanager
async def app_lifespan(app: FastAPI):
    async with lifespan_pool(app):
        yield

APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
TRUSTED_HOSTS = [v.strip() for v in os.getenv("ANALYTICS_TRUSTED_HOSTS", "").split(",") if v.strip()]
ALLOWED_ORIGINS = [v.strip().rstrip("/") for v in os.getenv("ANALYTICS_ALLOWED_ORIGINS", "").split(",") if v.strip()]
app = FastAPI(title="Tloomberg Analytics Service", version="1.0.0", lifespan=app_lifespan)
app.add_middleware(RequestBodyLimitMiddleware, max_body_bytes=64 * 1024)
if TRUSTED_HOSTS:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=TRUSTED_HOSTS)
if ALLOWED_ORIGINS:
    app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
                       allow_headers=["Authorization", "Content-Type", "X-Request-ID"], max_age=600)

@app.get("/health")
def health():
    return {"status": "ok", "service": "analytics"}

@app.get("/ready")
def ready(conn=Depends(get_conn)):
    try:
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        expected = os.getenv("ANALYTICS_EXPECTED_DATABASE_NAME", "").strip()
        if expected and actual != expected:
            raise HTTPException(status_code=503, detail="unexpected Analytics database")
        required = ("analytics_consents", "analytics_consent_history", "analytics_events",
                    "analytics_ingestion_limits", "analytics_audit_logs", "analytics_schema_migrations",
                    "analytics_reconstruction_jobs", "analytics_sessions",
                    "analytics_timeline_entries", "analytics_reconstruction_checkpoints",
                    "analytics_loop_detection_jobs", "analytics_loop_detections",
                    "analytics_loop_occurrences", "analytics_loop_occurrence_entries",
                    "analytics_friction_jobs", "analytics_friction_findings", "analytics_friction_evidence",
                    "analytics_feature_definitions", "analytics_feature_jobs",
                    "analytics_feature_materializations", "analytics_feature_values",
                    "analytics_feature_backfills", "analytics_feature_backfill_checkpoints",
                    "analytics_user_feature_jobs", "analytics_user_feature_contributions",
                    "analytics_user_feature_rollup_state", "analytics_user_feature_dimension_members")
        row = conn.execute("SELECT " + ", ".join(
            f"to_regclass('public.{name}') IS NOT NULL AS {name}" for name in required)).fetchone()
        if not all(row.values()):
            raise HTTPException(status_code=503, detail="Analytics schema is not ready")
        phase1 = conn.execute(
            """SELECT 1 FROM analytics_schema_migrations
               WHERE version='002_event_time_ingestion'"""
        ).fetchone()
        if not phase1:
            raise HTTPException(status_code=503, detail="Analytics Phase 1 migration is not ready")
        phase2 = conn.execute(
            """SELECT 1 FROM analytics_schema_migrations
               WHERE version='003_semantic_ui_instrumentation'"""
        ).fetchone()
        if not phase2:
            raise HTTPException(status_code=503, detail="Analytics Phase 2 migration is not ready")
        phase3 = conn.execute(
            """SELECT 1 FROM analytics_schema_migrations
               WHERE version='004_journey_timeline_reconstruction'"""
        ).fetchone()
        if not phase3:
            raise HTTPException(status_code=503, detail="Analytics Phase 3 migration is not ready")
        phase4 = conn.execute(
            """SELECT 1 FROM analytics_schema_migrations
               WHERE version='005_behavioral_loop_detection'"""
        ).fetchone()
        if not phase4:
            raise HTTPException(status_code=503, detail="Analytics Phase 4 migration is not ready")
        phase5 = conn.execute(
            """SELECT 1 FROM analytics_schema_migrations
               WHERE version='006_ux_friction_detection'"""
        ).fetchone()
        if not phase5:
            raise HTTPException(status_code=503, detail="Analytics Phase 5 migration is not ready")
        for migration_version in (
            "007_behavioral_feature_store","008_user_feature_rollups",
            "009_user_feature_job_completion","010_feature_store_metrics_indexes","011_incremental_user_feature_rollups",
            "012_user_feature_rollup_trigger_safety","013_correct_user_rollup_generation_maxima","014_reconcile_user_rollup_generation_state",
        ):
            applied=conn.execute(
                "SELECT 1 FROM analytics_schema_migrations WHERE version=%s",(migration_version,)
            ).fetchone()
            if not applied:
                raise HTTPException(status_code=503,detail=f"Analytics migration {migration_version} is not ready")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=503, detail="Analytics database is unavailable") from None
    return {"status": "ready", "service": "analytics"}

# Register v1 before the legacy v0 route; existing clients remain supported.
from analytics_service.event_time_api import router as event_time_router
router.include_router(friction_router)
router.include_router(feature_router)
router.include_router(admin_dashboard_router)
app.include_router(event_time_router)
app.include_router(router)
