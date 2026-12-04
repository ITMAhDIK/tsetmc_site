"""Versioned Redis cache helpers; SQLite publication generation is authoritative."""
from __future__ import annotations

import hashlib
import json
import os
import time
from functools import wraps
from pathlib import Path

from .observability import CACHE, DB_DURATION, DB_ERRORS, redis_client


def cached_read(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        client = None
        key = None
        try:
            client = redis_client()
            if client is not None:
                with self.connect() as connection:
                    row = connection.execute(
                        "SELECT generation FROM index_publication_state WHERE singleton_id=1"
                    ).fetchone()
                    generation = int(row[0]) if row else 0
                database_path = getattr(self, "path", None)
                database_identity = (
                    str(Path(database_path).resolve()) if database_path else self.__class__.__qualname__
                )
                payload = json.dumps(
                    [database_identity, method.__name__, args, kwargs],
                    sort_keys=True, default=str, separators=(",", ":"),
                )
                key = "sector-index:read:v{}:{}".format(
                    generation, hashlib.sha256(payload.encode()).hexdigest()
                )
                cached = client.get(key)
                if cached is not None:
                    CACHE.labels("hit").inc()
                    return json.loads(cached)
                CACHE.labels("miss").inc()
        except Exception:
            CACHE.labels("bypass").inc()
            client = None
            key = None

        started = time.perf_counter()
        try:
            result = method(self, *args, **kwargs)
        except Exception:
            DB_ERRORS.labels(method.__name__).inc()
            raise
        finally:
            DB_DURATION.labels(method.__name__).observe(time.perf_counter() - started)
        if client is not None and key is not None:
            try:
                client.setex(
                    key, int(os.getenv("SECTOR_INDEX_CACHE_TTL", "300")),
                    json.dumps(result, separators=(",", ":"), default=str),
                )
            except Exception:
                CACHE.labels("write_error").inc()
        return result
    return wrapped


def invalidate_after_publication(redis_connection, generation: int) -> None:
    """Drop prior generation keys only after SQLite publication commits."""
    try:
        for key in redis_connection.scan_iter(match="sector-index:read:*", count=500):
            redis_connection.delete(key)
    except Exception:
        # Generation-based keys make stale entries unreachable even if cleanup fails.
        return
