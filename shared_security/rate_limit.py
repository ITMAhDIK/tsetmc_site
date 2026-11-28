"""Atomic Redis-backed request limiting, isolated by service-specific ACL namespace."""
from __future__ import annotations

import hashlib
import hmac
import math
import os
from dataclasses import dataclass
from urllib.parse import urlsplit

import anyio
import redis
from redis.exceptions import RedisError
from starlette.responses import JSONResponse

_INCREMENT = """
local value = redis.call('INCR', KEYS[1])
if value == 1 then redis.call('PEXPIRE', KEYS[1], ARGV[1]) end
return {value, redis.call('PTTL', KEYS[1])}
"""


class RateLimitConfigurationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Rule:
    name: str
    prefix: str
    limit: int
    window: int
    methods: tuple[str, ...] | None = None

    def matches(self, path: str, method: str) -> bool:
        prefix = self.prefix.rstrip("/") or "/"
        return (
            (prefix == "/" or path == prefix or path.startswith(prefix + "/"))
            and (self.methods is None or method in self.methods)
        )


@dataclass(frozen=True)
class Decision:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


_POLICIES = {
    "identity": (
        Rule("phone_request", "/auth/phone/request", 5, 600, ("POST",)),
        Rule("phone_verify", "/auth/phone/verify", 10, 600, ("POST",)),
        Rule("password_login", "/auth/login", 10, 60, ("POST",)),
        Rule("registration", "/auth/register", 5, 3600, ("POST",)),
        Rule("mfa", "/auth/mfa", 10, 300, ("POST",)),
        Rule("default", "/", 180, 60),
    ),
    "commerce": (
        Rule("payment_write", "/payments", 30, 60, ("POST", "PATCH")),
        Rule("wallet_write", "/wallet", 30, 60, ("POST", "PATCH")),
        Rule("financial_admin", "/admin", 90, 60, ("POST", "PATCH", "PUT", "DELETE")),
        Rule("default", "/", 240, 60),
    ),
    "crm": (
        Rule("support", "/support", 90, 60),
        Rule("crm", "/crm", 120, 60),
        Rule("default", "/", 240, 60),
    ),
    "analytics": (
        Rule("event_ingest", "/analytics/events", 120, 60, ("POST",)),
        Rule("consent", "/analytics/consent", 30, 60, ("PUT",)),
        Rule("default", "/", 300, 60),
    ),
    "notification": (
        Rule("notification_api", "/notifications", 120, 60),
        Rule("default", "/", 240, 60),
    ),
    "saas": (
        Rule("admin_api", "/admin", 90, 60, ("POST", "PATCH", "PUT", "DELETE")),
        Rule("default", "/", 240, 60),
    ),
}


def _validate_url(value: str, production: bool) -> None:
    try:
        parsed = urlsplit(value)
        hostname = parsed.hostname
        _ = parsed.port
    except ValueError as exc:
        raise RateLimitConfigurationError("rate-limit Redis URL is malformed") from exc
    schemes = {"rediss"} if production else {"redis", "rediss"}
    if (
        parsed.scheme not in schemes or not parsed.netloc or not hostname
        or parsed.query or parsed.fragment
        or (production and (not parsed.username or not parsed.password))
    ):
        requirement = "rediss with a dedicated ACL username/password" if production else "redis or rediss"
        raise RateLimitConfigurationError(f"rate-limit Redis URL must use {requirement}")


class DistributedRateLimiter:
    """One service namespace/ACL; all workers and replicas share atomic counters."""

    def __init__(self, *, client, service: str, secret: str):
        if service not in _POLICIES:
            raise RateLimitConfigurationError("unknown rate-limit service namespace")
        if len(secret.encode("utf-8")) < 32:
            raise RateLimitConfigurationError("rate-limit HMAC secret must contain at least 32 characters")
        self.client = client
        self.service = service
        self.secret = secret.encode("utf-8")
        self.rules = _POLICIES[service]

    @classmethod
    def from_environment(cls, *, service: str, url_env: str, secret_env: str):
        production = os.getenv("APP_ENV", "development").strip().lower() in {"prod", "production"}
        url = os.getenv(url_env, "").strip()
        secret = os.getenv(secret_env, "").strip()
        if not url and not secret:
            if production:
                raise RateLimitConfigurationError(f"{url_env} and {secret_env} are mandatory in production")
            return None
        if not url or not secret:
            raise RateLimitConfigurationError(f"{url_env} and {secret_env} must be configured together")
        if len(secret.encode("utf-8")) < 32:
            raise RateLimitConfigurationError(f"{secret_env} must contain at least 32 characters")
        _validate_url(url, production)
        connection_options = {
            "decode_responses": True,
            "socket_connect_timeout": 1.5,
            "socket_timeout": 1.5,
            "health_check_interval": 30,
        }
        if url.startswith("rediss://"):
            connection_options.update(
                ssl_cert_reqs="required",
                ssl_check_hostname=True,
            )
        client = redis.Redis.from_url(url, **connection_options)
        return cls(client=client, service=service, secret=secret)

    def ping(self) -> bool:
        return bool(self.client.ping())

    def consume(self, client_ip: str, path: str, method: str) -> Decision:
        matches = [r for r in self.rules if r.name != "default" and r.matches(path, method)]
        rule = max(matches, key=lambda r: len(r.prefix)) if matches else next(
            r for r in self.rules if r.name == "default"
        )
        digest = hmac.new(self.secret, client_ip.encode("utf-8", "replace"), hashlib.sha256).hexdigest()
        key = f"tloomberg:rate:v1:{self.service}:{rule.name}:{digest}"
        count, ttl = self.client.eval(_INCREMENT, 1, key, rule.window * 1000)
        count, ttl = int(count), max(0, int(ttl))
        retry = max(1, math.ceil(ttl / 1000))
        return Decision(count <= rule.limit, rule.limit, max(0, rule.limit - count), retry)


class DistributedRateLimitMiddleware:
    """Redis outage means 503 in production; there is no in-memory fallback."""

    def __init__(self, app, *, limiter: DistributedRateLimiter | None):
        self.app = app
        self.limiter = limiter
        self.production = os.getenv("APP_ENV", "development").strip().lower() in {"prod", "production"}

    async def _error(self, scope, receive, send, status_code: int, detail: str, headers=None):
        response = JSONResponse(
            {"detail": detail}, status_code=status_code,
            headers={"Cache-Control": "no-store", **(headers or {})},
        )
        await response(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "/")
        method = scope.get("method", "GET").upper()
        if method == "OPTIONS":
            await self.app(scope, receive, send)
            return
        if path == "/health" or path.startswith("/internal/"):
            await self.app(scope, receive, send)
            return
        if self.limiter is None:
            if self.production:
                await self._error(scope, receive, send, 503, "distributed rate limiting is not configured",
                                  {"Retry-After": "5"})
                return
            await self.app(scope, receive, send)
            return
        if path == "/ready":
            try:
                healthy = await anyio.to_thread.run_sync(self.limiter.ping)
            except (RedisError, OSError, TimeoutError):
                healthy = False
            if not healthy:
                await self._error(scope, receive, send, 503, "distributed rate-limit backend is unavailable",
                                  {"Retry-After": "5"})
                return
            await self.app(scope, receive, send)
            return

        client = scope.get("client")
        ip = str(client[0]) if client and client[0] else "unknown"
        try:
            result = await anyio.to_thread.run_sync(
                self.limiter.consume, ip, path, method
            )
        except (RedisError, OSError, TimeoutError):
            await self._error(scope, receive, send, 503, "request protection is temporarily unavailable",
                              {"Retry-After": "5"})
            return
        if not result.allowed:
            await self._error(
                scope, receive, send, 429, "rate limit exceeded",
                {"Retry-After": str(result.retry_after), "RateLimit-Limit": str(result.limit),
                 "RateLimit-Remaining": "0", "RateLimit-Reset": str(result.retry_after)},
            )
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend([
                    (b"ratelimit-limit", str(result.limit).encode()),
                    (b"ratelimit-remaining", str(result.remaining).encode()),
                    (b"ratelimit-reset", str(result.retry_after).encode()),
                ])
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


def install_distributed_rate_limit(app, *, service: str, url_env: str, secret_env: str) -> None:
    limiter = DistributedRateLimiter.from_environment(
        service=service, url_env=url_env, secret_env=secret_env
    )
    app.add_middleware(DistributedRateLimitMiddleware, limiter=limiter)
