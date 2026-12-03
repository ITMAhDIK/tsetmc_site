"""Prometheus instrumentation and shared Redis primitives for Sector Index."""
from __future__ import annotations

import hashlib
import os
import time

from prometheus_client import Counter, Gauge, Histogram, generate_latest

HTTP_REQUESTS = Counter("sector_index_http_requests_total", "HTTP requests", ("method", "route", "status"))
HTTP_ERRORS = Counter("sector_index_http_errors_total", "HTTP errors", ("route", "status"))
HTTP_DURATION = Histogram("sector_index_http_request_duration_seconds", "HTTP request duration", ("method", "route"))
HTTP_INFLIGHT = Gauge("sector_index_http_inflight", "Requests currently being served")
DB_QUERIES = Counter("sector_index_sql_queries_total", "SQLite statements executed")
DB_ERRORS = Counter("sector_index_db_errors_total", "Database repository errors", ("operation",))
DB_DURATION = Histogram("sector_index_db_operation_duration_seconds", "Database repository operation duration", ("operation",))
CACHE = Counter("sector_index_cache_total", "Redis cache operations", ("result",))
RATE_LIMITED = Counter("sector_index_rate_limited_total", "Requests rejected by shared rate limiter")


def metrics_payload():
    return generate_latest()


def redis_client():
    url = os.getenv("SECTOR_INDEX_REDIS_URL")
    if not url:
        return None
    import redis
    return redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=1, socket_timeout=1)


def rate_limit_key(request):
    forwarded = request.headers.get("x-forwarded-for", "").split(",", 1)[0].strip()
    peer = forwarded or (request.client.host if request.client else "unknown")
    credential = request.headers.get("authorization", "") + "|" + request.headers.get("cookie", "")
    digest = hashlib.sha256(credential.encode()).hexdigest()[:20]
    return f"sector-index:rate:{peer}:{digest}"


def consume_rate_limit(key: str, limit: int, window_seconds: int) -> bool:
    if limit < 1 or window_seconds < 1:
        raise ValueError("rate limit and window must be positive")
    client = redis_client()
    if client is None:
        raise RuntimeError("SECTOR_INDEX_REDIS_URL is required for shared rate limiting")
    bucket = int(time.time() // window_seconds)
    script = """
    local count = redis.call('INCR', KEYS[1])
    if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
    return count
    """
    return int(client.eval(script, 1, f"{key}:{bucket}", window_seconds + 1)) <= limit
