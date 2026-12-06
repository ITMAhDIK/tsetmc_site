"""Admin-only, aggregate-only Phase 7 dashboard API."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request

from analytics_service.db import get_conn
from analytics_service.identity import current_user
from analytics_service.admin_dashboard import (
    DashboardAuthorizationError, period_bounds, register_dashboard_query,
    record_dashboard_denial,
    require_dashboard_admin, build_overview, build_engagement, build_features,
    build_navigation, build_friction, build_data_quality, build_metadata,
)

router = APIRouter(prefix="/admin/dashboard", tags=["analytics-admin-dashboard"])
Period = Literal["7d", "30d", "90d"]


def _run_section(conn, builder, *, start, end, period):
    # Bound memory per dashboard request and avoid multiplying parallel worker
    # memory across the seven independently requested dashboard sections.
    with conn.transaction():
        conn.execute("SET LOCAL work_mem = '24MB'")
        conn.execute("SET LOCAL max_parallel_workers_per_gather = 0")
        return builder(conn, start=start, end=end, period=period)


def _context(section: str, period: Period, request: Request, user: dict, conn):
    try:
        require_dashboard_admin(user)
        start, end = period_bounds(period)
    except DashboardAuthorizationError as exc:
        try:
            record_dashboard_denial(
                conn, actor_id=user.get("id"), reason=str(exc),
                request_id=request.headers.get("x-request-id"),
            )
        except Exception:
            # Authorization remains deny-by-default even if audit persistence is unavailable.
            pass
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    request_id = request.headers.get("x-request-id")
    if not register_dashboard_query(
        conn, actor_id=user["id"], start=start, end=end, section=section,
        request_id=request_id,
    ):
        raise HTTPException(
            status_code=409,
            detail="overlapping_reporting_window_temporarily_suppressed",
        )
    return start, end


@router.get("/overview")
def overview(
    request: Request,
    period: Period = "30d",
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    start, end = _context("overview", period, request, user, conn)
    return _run_section(conn, build_overview, start=start, end=end, period=period)


@router.get("/engagement")
def engagement(
    request: Request,
    period: Period = "30d",
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    start, end = _context("engagement", period, request, user, conn)
    return _run_section(conn, build_engagement, start=start, end=end, period=period)


@router.get("/features")
def features(
    request: Request,
    period: Period = "30d",
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    start, end = _context("features", period, request, user, conn)
    return _run_section(conn, build_features, start=start, end=end, period=period)


@router.get("/navigation")
def navigation(
    request: Request,
    period: Period = "30d",
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    start, end = _context("navigation", period, request, user, conn)
    return _run_section(conn, build_navigation, start=start, end=end, period=period)


@router.get("/friction")
def friction(
    request: Request,
    period: Period = "30d",
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    start, end = _context("friction", period, request, user, conn)
    return _run_section(conn, build_friction, start=start, end=end, period=period)


@router.get("/data-quality")
def data_quality(
    request: Request,
    period: Period = "30d",
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    start, end = _context("data_quality", period, request, user, conn)
    return _run_section(conn, build_data_quality, start=start, end=end, period=period)


@router.get("/metadata")
def metadata(
    request: Request,
    period: Period = "30d",
    user=Depends(current_user),
    conn=Depends(get_conn),
):
    start, end = _context("metadata", period, request, user, conn)
    return _run_section(conn, build_metadata, start=start, end=end, period=period)
