"""Independent, authenticated, read-only Sector Index HTTP API."""
from __future__ import annotations

import logging
import os
import re
import sqlite3
import time
from datetime import date, timedelta
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, Response

from analytics_service.identity import current_user
from .repositories.read_repository import SectorIndexReadRepository
from .services.query_service import VARIANTS, aggregate_history, compare_series, performance_summary
from .observability import HTTP_DURATION, HTTP_ERRORS, HTTP_INFLIGHT, HTTP_REQUESTS, RATE_LIMITED, consume_rate_limit, metrics_payload, rate_limit_key, redis_client

DB_PATH = os.getenv("SECTOR_INDEX_DB_PATH", "/var/lib/tloomberg/sector-index/sector_index.sqlite")
logger = logging.getLogger("tloomberg.sector_index.api")
app = FastAPI(
    title="Tloomberg Sector Index API", version="1.0.0",
    description="Read-only API for persisted sector price and total-return index series.",
)


def _repo():
    return SectorIndexReadRepository(DB_PATH)


def _metric_route_label(path: str) -> str:
    """Return bounded route templates; never expose symbol or sector identifiers as labels."""
    parts = path.strip("/").split("/")
    if path in {"/healthz", "/readyz", "/metrics"}:
        return path
    if parts[:3] == ["api", "v1", "sector-indices"]:
        if len(parts) == 3:
            return "/api/v1/sector-indices"
        if len(parts) == 4 and parts[3] in {"types", "compare", "rankings"}:
            return f"/api/v1/sector-indices/{parts[3]}"
        if len(parts) == 4:
            return "/api/v1/sector-indices/{sector_code}"
        if len(parts) == 5 and parts[4] in {"history", "constituents"}:
            return f"/api/v1/sector-indices/{{sector_code}}/{parts[4]}"
    return "unmatched"




def _require_analytics(principal: dict):
    permissions = principal.get("permissions")
    if not isinstance(permissions, list) or "analytics.read" not in permissions:
        raise HTTPException(403, "analytics.read permission required")
    return principal


@app.middleware("http")
async def request_context(request: Request, call_next):
    supplied = request.headers.get("X-Request-ID", "")
    request_id = supplied if re.fullmatch(r"[A-Za-z0-9._:-]{1,100}", supplied) else str(uuid4())
    request.state.request_id = request_id
    started = time.perf_counter()
    route = request.url.path
    HTTP_INFLIGHT.inc()
    try:
        response = await call_next(request)
    except sqlite3.Error:
        logger.exception("sector_index_storage_failed request_id=%s", request_id)
        response = JSONResponse(status_code=503, content={"error": {
            "code": "dependency_unavailable", "message": "Sector Index storage is unavailable",
            "request_id": request_id, "details": {},
        }})
    except Exception:
        logger.exception("sector_index_request_failed request_id=%s", request_id)
        response = JSONResponse(status_code=500, content={"error": {
            "code": "internal_error", "message": "The request could not be completed",
            "request_id": request_id, "details": {},
        }})
    finally:
        HTTP_INFLIGHT.dec()
    route_obj = request.scope.get("route")
    route_label = getattr(route_obj, "path", None) or _metric_route_label(request.url.path)
    elapsed = time.perf_counter() - started
    HTTP_REQUESTS.labels(request.method, route_label, str(response.status_code)).inc()
    if response.status_code >= 400:
        HTTP_ERRORS.labels(route_label, str(response.status_code)).inc()
    HTTP_DURATION.labels(request.method, route_label).observe(elapsed)
    response.headers["X-Request-ID"] = request_id
    logger.info("sector_index_request method=%s path=%s status=%s duration_ms=%.2f request_id=%s",
                request.method, request.url.path, response.status_code, elapsed * 1000, request_id)
    return response


@app.exception_handler(RequestValidationError)
async def request_validation_error(request: Request, _exc: RequestValidationError):
    request_id = getattr(request.state, "request_id", str(uuid4()))
    return JSONResponse(status_code=422, content={"error": {
        "code": "invalid_request", "message": "Request parameters are invalid",
        "request_id": request_id, "details": {},
    }})

@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    codes = {400: "invalid_request", 401: "unauthenticated", 403: "forbidden",
             404: "not_found", 422: "invalid_semantics", 429: "rate_limited",
             503: "dependency_unavailable"}
    request_id = getattr(request.state, "request_id", str(uuid4()))
    return JSONResponse(status_code=exc.status_code, headers=exc.headers, content={"error": {
        "code": codes.get(exc.status_code, "request_error"), "message": str(exc.detail),
        "request_id": request_id, "details": {},
    }})


trusted_hosts = [x.strip() for x in os.getenv("SECTOR_INDEX_TRUSTED_HOSTS", "").split(",") if x.strip()]
if trusted_hosts:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=trusted_hosts)


def _repo_or_503():
    try:
        return _repo()
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(503, "Sector Index storage is unavailable") from None


def _validate_date(value, field):
    if value is None:
        return None
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{field} must use Gregorian YYYY-MM-DD") from None
    if parsed.isoformat() != value:
        raise HTTPException(400, f"{field} must use Gregorian YYYY-MM-DD")
    return parsed


def _definitions_for(repo, sector_code, index_type=None):
    rows = repo.definitions(group_code=sector_code, variant=index_type, limit=20)
    if not rows:
        raise HTTPException(404, "sector index series not found")
    return rows


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics():
    return Response(content=metrics_payload(), media_type="text/plain; version=0.0.4; charset=utf-8")


@app.get("/internal/rate-limit/check", include_in_schema=False)
def gateway_rate_limit_check(request: Request):
    """Caddy forward_auth hook; the Gateway owns the allow/deny decision."""
    if os.getenv("APP_ENV") != "production":
        return Response(status_code=204)
    try:
        allowed = consume_rate_limit(
            rate_limit_key(request),
            int(os.getenv("SECTOR_INDEX_RATE_LIMIT", "120")),
            int(os.getenv("SECTOR_INDEX_RATE_WINDOW", "60")),
        )
    except Exception:
        logger.exception("sector_index_gateway_rate_limiter_unavailable")
        return JSONResponse(status_code=503, content={"error": "rate_limiter_unavailable"})
    if not allowed:
        RATE_LIMITED.inc()
        response = JSONResponse(status_code=429, content={"error": "rate_limited"})
        response.headers["Retry-After"] = os.getenv("SECTOR_INDEX_RATE_WINDOW", "60")
        return response
    return Response(status_code=204)


@app.get("/healthz")
def healthz():
    return {"status": "ok", "service": "sector-index"}


@app.get("/readyz")
def readyz():
    try:
        dependencies = _repo().readiness()
        if os.getenv("APP_ENV") == "production":
            client = redis_client()
            if client is None:
                raise RuntimeError("shared rate limiter is not configured")
            client.ping()
            dependencies["rate_limiter"] = "ready"
        return {"status": "ready", "service": "sector-index", "dependencies": dependencies}
    except Exception:
        raise HTTPException(503, "Sector Index required dependencies are not ready") from None


@app.get("/api/v1/sector-indices/types")
def index_types(_principal=Depends(current_user)):
    _require_analytics(_principal)
    definitions = _repo_or_503().definitions(limit=500)
    available = {row["variant"] for row in definitions}
    return {"data": [{
        "identifier": key, "display_name": value["display_name"],
        "weighting_methodology": value["weighting"], "return_methodology": value["return_method"],
        "rebalancing_frequency": sorted({r["rebalance_frequency"] for r in definitions if r["variant"] == key}),
        "base_values": sorted({r["base_value"] for r in definitions if r["variant"] == key}),
        "supported": key in available,
        "availability": "available" if key in available else "not_calculated",
    } for key, value in VARIANTS.items()]}


@app.get("/api/v1/sector-indices/compare")
def compare_indices(
    sector_codes: list[str] = Query(..., min_length=2, max_length=20),
    index_type: str = "sector_cap_price", start_date: str = Query(...), end_date: str = Query(...),
    normalization: str = "base_100", interval: str = "daily",
    _principal=Depends(current_user),
):
    _require_analytics(_principal)
    start, end = _validate_date(start_date, "start_date"), _validate_date(end_date, "end_date")
    if start > end:
        raise HTTPException(400, "start_date must be on or before end_date")
    if (end - start).days > 365 * 5:
        raise HTTPException(422, "comparison range cannot exceed five years")
    if len(set(sector_codes)) != len(sector_codes) or any(not x or len(x) > 32 for x in sector_codes):
        raise HTTPException(400, "sector_codes must be unique non-empty codes")
    if index_type not in VARIANTS:
        raise HTTPException(422, "unsupported index_type")
    if normalization not in {"base_100", "percentage_return", "raw_index_value"}:
        raise HTTPException(422, "unsupported normalization")
    if interval not in {"daily", "weekly", "monthly"}:
        raise HTTPException(422, "unsupported interval")
    repo = _repo_or_503()
    definitions = repo.definitions_for_groups(sector_codes, variant=index_type)
    by_group = {row["group_code"]: row for row in definitions}
    missing_groups = [code for code in sector_codes if code not in by_group]
    if missing_groups:
        raise HTTPException(404, "index series is unavailable for one or more requested sectors")
    definitions = [by_group[code] for code in sector_codes]
    sector_names = {
        code: item.get("sector_name")
        for code, item in repo.sector_metadata(sector_codes).items()
    }
    if normalization == "raw_index_value" and len({
        (row["base_date"], row["base_value"]) for row in definitions
    }) != 1:
        raise HTTPException(422, "raw values require identical base dates and base values")
    ids = [row["index_id"] for row in definitions]
    rows = repo.values_between(ids, start_date=start.isoformat(), end_date=end.isoformat())
    if len(rows) > 100000:
        raise HTTPException(422, "comparison result exceeds the bounded row limit")
    result = compare_series(rows, ids, normalization)
    if interval != "daily":
        for series in result["series"].values():
            buckets = {}
            for point in series["observations"]:
                day = date.fromisoformat(point["date"])
                key = day.strftime("%G-W%V") if interval == "weekly" else day.strftime("%Y-%m")
                buckets[key] = point
            series["observations"] = [buckets[key] for key in sorted(buckets)]
    return {"data": {
        "sector_codes": sector_codes, "sector_names": sector_names,
        "index_type": index_type, "normalization": normalization,
        "interval": interval, "start_date": start.isoformat(), "end_date": end.isoformat(), **result,
    }}


@app.get("/api/v1/sector-indices/rankings")
def rankings(
    index_type: str = "sector_cap_price", period: str = "monthly", sort_order: str = "desc",
    market: str | None = None, minimum_completeness: float | None = Query(default=None, ge=0, le=100),
    limit: int = Query(default=100, ge=1, le=500), _principal=Depends(current_user),
):
    _require_analytics(_principal)
    if market not in (None, "ALL"):
        raise HTTPException(422, "market filtering is unavailable in the Sector Index-owned data")
    if index_type not in VARIANTS:
        raise HTTPException(422, "unsupported index_type")
    if period not in {"daily", "weekly", "monthly", "quarterly", "six_month", "yearly", "ytd"}:
        raise HTTPException(422, "unsupported period")
    if sort_order not in {"asc", "desc"}:
        raise HTTPException(422, "sort_order must be asc or desc")
    repo = _repo_or_503()
    definitions = repo.definitions(variant=index_type, limit=500)
    latest_map = repo.latest_rows([x["index_id"] for x in definitions])
    performance_map = repo.performance_rows([x["index_id"] for x in definitions])
    quality_map = repo.latest_quality_rows([x["index_id"] for x in definitions])
    sector_names = repo.sector_metadata([x["group_code"] for x in definitions])
    candidates = []
    for definition in definitions:
        latest = latest_map.get(definition["index_id"])
        if not latest or latest["quality_status"] != "valid":
            continue
        quality = quality_map.get(definition["index_id"], {})
        completeness = quality.get("coverage_ratio")
        validation_status = quality.get("quality_status") or "coverage_unknown"
        if minimum_completeness is not None:
            if completeness is None or float(completeness) * 100 < minimum_completeness:
                continue
        perf = performance_summary(performance_map.get(definition["index_id"], []), latest)
        value = perf[period]
        if value is None:
            continue
        candidates.append({
            "sector_code": definition["group_code"],
            "sector_name": sector_names.get(definition["group_code"], {}).get("sector_name"),
            "index_id": definition["index_id"],
            "index_type": index_type, "period": period, "period_return": value,
            "relative_strength": None, "volatility": None,
            "constituent_count": latest["constituent_count"], "data_completeness": completeness,
            "calculation_status": latest["quality_status"],
            "validation_status": validation_status, "trading_date": latest["date"],
        })
    candidates.sort(key=lambda x: (x["period_return"] if sort_order == "asc" else -x["period_return"],
                                   x["sector_code"]))
    result = candidates[:limit]
    for rank, row in enumerate(result, 1):
        row["rank"] = rank
    return {"data": result, "meta": {"excluded_invalid_or_unavailable": True,
                                     "completeness_filter_applied": minimum_completeness is not None}}


@app.get("/api/v1/sector-indices")
def list_indices(
    market: str | None = None, index_type: str | None = None, return_type: str | None = None,
    status: str | None = None, sort_by: str = "sector_code", sort_order: str = "asc",
    limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0, le=100000),
    _principal=Depends(current_user),
):
    _require_analytics(_principal)
    if market not in (None, "ALL"):
        raise HTTPException(422, "market filtering is unavailable in the Sector Index-owned data")
    if index_type is not None and index_type not in VARIANTS:
        raise HTTPException(422, "unsupported index_type")
    if return_type not in (None, "price", "total_return"):
        raise HTTPException(422, "return_type must be price or total_return")
    if sort_by not in {"sector_code", "latest_value", "daily_return"}:
        raise HTTPException(422, "unsupported sort_by")
    if sort_order not in {"asc", "desc"}:
        raise HTTPException(422, "sort_order must be asc or desc")
    repo = _repo_or_503()
    definitions, total_count = repo.filtered_definitions(
        variant=index_type, return_type=return_type, quality_status=status,
        sort_by=sort_by, sort_order=sort_order, limit=limit, offset=offset,
    )
    latest_map = repo.latest_rows([d["index_id"] for d in definitions])
    performance_map = repo.performance_rows([d["index_id"] for d in definitions])
    quality_map = repo.latest_quality_rows([d["index_id"] for d in definitions])
    sector_names = repo.sector_metadata([d["group_code"] for d in definitions])
    rows = []
    for definition in definitions:
        latest = latest_map.get(definition["index_id"])
        quality = quality_map.get(definition["index_id"], {})
        validation_status = quality.get("quality_status") or (
            "coverage_unknown" if latest is not None else "not_calculated"
        )
        if status == "not_calculated":
            if latest is not None:
                continue
        elif status and validation_status != status:
            continue
        rows.append({
            "sector_code": definition["group_code"],
            "sector_name": sector_names.get(definition["group_code"], {}).get("sector_name"),
            "index_id": definition["index_id"], "index_type": definition["variant"],
            "latest_value": latest["value"] if latest else None,
            "daily_return": latest["daily_return"] if latest else None,
            "performance": performance_summary(performance_map.get(definition["index_id"], []), latest),
            "constituent_count": latest["constituent_count"] if latest else None,
            "calculation_status": latest["quality_status"] if latest else "not_calculated",
            "validation_status": validation_status,
            "trading_date": latest["date"] if latest else None,
            "data_completeness": quality.get("coverage_ratio"),
            "last_calculated_at": quality.get("calculated_at"),
            "base_date": definition["base_date"], "base_value": definition["base_value"],
            "methodology_version": definition["methodology_version"],
        })
    page_rows = rows
    return {"data": page_rows, "indices": page_rows,
            "meta": {"limit": limit, "offset": offset, "total": total_count}}


@app.get("/api/v1/sector-indices/{sector_code}/history")
def index_history(
    sector_code: str, index_type: str = "sector_cap_price", start_date: str | None = None,
    end_date: str | None = None, interval: str = "daily",
    limit: int = Query(default=5000, ge=1, le=5000), cursor: str | None = None,
    _principal=Depends(current_user),
):
    _require_analytics(_principal)
    if index_type not in VARIANTS:
        raise HTTPException(422, "unsupported index_type")
    start, end, cur = (_validate_date(start_date, "start_date"),
                       _validate_date(end_date, "end_date"), _validate_date(cursor, "cursor"))
    if start and end and start > end:
        raise HTTPException(400, "start_date must be on or before end_date")
    effective_start = start or (end - timedelta(days=3650) if end else date.today() - timedelta(days=3650))
    effective_end = end or date.today()
    if (effective_end - effective_start).days > 3650:
        raise HTTPException(422, "history range cannot exceed ten years")
    if interval not in {"daily", "weekly", "monthly"}:
        raise HTTPException(422, "unsupported interval")
    repo = _repo_or_503()
    # Preserve the Phase 1-3 index_id history URL while exposing the sector_code contract.
    if ":" in sector_code and index_type == "sector_cap_price":
        index_id = sector_code
        rows, has_more = repo.history(
            index_id, start_date=start.isoformat() if start else None,
            end_date=end.isoformat() if end else None, cursor=cur.isoformat() if cur else None,
            limit=limit,
        )
        if not rows:
            raise HTTPException(404, "index history not found")
        return {"index_id": index_id, "history": rows}
    definition = _definitions_for(repo, sector_code, index_type)[0]
    rows, has_more = repo.history(
        definition["index_id"], start_date=start.isoformat() if start else None,
        end_date=end.isoformat() if end else None, cursor=cur.isoformat() if cur else None,
        limit=limit,
    )
    if interval != "daily" and has_more:
        raise HTTPException(422, "use daily interval for cursor-paginated history")
    return {"data": aggregate_history(rows, interval), "meta": {
        "sector_code": sector_code, "index_type": index_type, "interval": interval,
        "limit": limit, "next_cursor": rows[-1]["date"] if has_more and rows else None,
        "has_more": has_more,
    }}


@app.get("/api/v1/sector-indices/{sector_code}/constituents")
def sector_constituents(
    sector_code: str, date_as_of: str | None = Query(default=None, alias="date"),
    include_weights: bool = False, limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0, le=100000), include_unverified: bool = False,
    index_type: str = "sector_cap_price", _principal=Depends(current_user),
):
    _require_analytics(_principal)
    if index_type not in VARIANTS:
        raise HTTPException(422, "unsupported index_type")
    repo = _repo_or_503()
    definition = _definitions_for(repo, sector_code, index_type)[0]
    day = _validate_date(date_as_of, "date")
    if day is None:
        latest = repo.latest_rows([definition["index_id"]]).get(definition["index_id"])
        day = date.fromisoformat(latest["date"]) if latest else date.today()
    try:
        rows, has_more = repo.constituents(
            definition["index_id"], day.isoformat(), include_unverified=include_unverified,
            limit=limit, offset=offset,
        )
    except sqlite3.OperationalError:
        raise HTTPException(503, "Constituent history is unavailable") from None
    for row in rows:
        if not include_weights:
            row.pop("weight", None)
        row["weight_status"] = (
            "persisted_historical_weight" if row.get("weight") is not None
            else ("not_persisted_as_of_date" if include_weights else "not_requested")
        )
        row["market_cap"] = None
        row["price_date"] = None
        row["data_quality_status"] = row.get("index_quality_status") or row["membership_confidence"]
        row.pop("index_quality_status", None)
    return {"data": rows, "meta": {
        "sector_code": sector_code, "as_of": day.isoformat(), "limit": limit,
        "offset": offset, "has_more": has_more,
        "instrument_descriptive_fields": "persisted_instrument_metadata",
    }}


@app.get("/api/v1/sector-indices/{sector_code}")
def sector_detail(sector_code: str, _principal=Depends(current_user)):
    _require_analytics(_principal)
    repo = _repo_or_503()
    definitions = repo.definitions(group_code=sector_code, limit=20)
    if not definitions:
        raise HTTPException(404, "sector index not found")
    latest_map = repo.latest_rows([d["index_id"] for d in definitions])
    performance_map = repo.performance_rows([d["index_id"] for d in definitions])
    quality_map = repo.latest_quality_rows([d["index_id"] for d in definitions])
    sector_name = repo.sector_metadata([sector_code]).get(sector_code, {}).get("sector_name")
    indices = []
    for definition in definitions:
        latest = latest_map.get(definition["index_id"])
        indices.append({
            "index_id": definition["index_id"], "index_type": definition["variant"],
            "latest_value": latest["value"] if latest else None,
            "trading_date": latest["date"] if latest else None,
            "daily_return": latest["daily_return"] if latest else None,
            "performance": performance_summary(performance_map.get(definition["index_id"], []), latest),
            "constituent_count": latest["constituent_count"] if latest else None,
            "calculation_status": latest["quality_status"] if latest else "not_calculated",
            "validation_status": (
                quality_map.get(definition["index_id"], {}).get("quality_status")
                or ("coverage_unknown" if latest else "not_calculated")
            ),
            "methodology_version": definition["methodology_version"],
            "base_date": definition["base_date"], "base_value": definition["base_value"],
            "data_completeness": quality_map.get(definition["index_id"], {}).get("coverage_ratio"),
            "last_calculated_at": quality_map.get(definition["index_id"], {}).get("calculated_at"),
        })
    return {"data": {"sector_code": sector_code, "sector_name": sector_name, "indices": indices}}
