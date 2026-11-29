from __future__ import annotations

import os

import redis
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared_security.rate_limit import (
    DistributedRateLimitMiddleware,
    DistributedRateLimiter,
    RateLimitConfigurationError,
    Rule,
)


def _redis_client():
    url = os.getenv("RATE_LIMIT_TEST_REDIS_URL", "").strip()
    if not url:
        pytest.skip("real Redis coverage runs in the dedicated Redis integration workflow")
    client = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=2)
    client.ping()
    client.flushdb()
    return client


def _app(limiter):
    app = FastAPI()
    app.add_middleware(DistributedRateLimitMiddleware, limiter=limiter)

    @app.get("/resource")
    def resource():
        return {"ok": True}

    @app.post("/auth/phone/request")
    def request_phone_code():
        return {"queued": True}

    @app.get("/ready")
    def ready():
        return {"status": "ready"}

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/internal/private")
    def private():
        return {"status": "private"}

    return app


def _limiter(client, service="identity", rules=None):
    value = DistributedRateLimiter(
        client=client,
        service=service,
        secret="test-only-hmac-secret-with-more-than-32-characters",
    )
    if rules is not None:
        value.rules = tuple(rules)
    return value


def test_atomic_rate_counter_is_shared_across_independent_workers():
    redis_client = _redis_client()
    rules = (Rule("default", "/", 2, 60),)
    worker_one = _limiter(redis_client, "identity", rules)
    worker_two = _limiter(redis.Redis.from_url(
        os.environ["RATE_LIMIT_TEST_REDIS_URL"], decode_responses=True
    ), "identity", rules)

    with TestClient(_app(worker_one)) as first, TestClient(_app(worker_two)) as second:
        assert first.get("/resource").status_code == 200
        allowed = second.get("/resource")
        assert allowed.status_code == 200
        assert allowed.headers["ratelimit-limit"] == "2"
        assert allowed.headers["ratelimit-remaining"] == "0"

        blocked = first.get("/resource")
        assert blocked.status_code == 429
        assert blocked.json()["detail"] == "rate limit exceeded"
        assert blocked.headers["ratelimit-remaining"] == "0"
        assert int(blocked.headers["retry-after"]) >= 1


def test_service_namespaces_do_not_share_client_budgets():
    redis_client = _redis_client()
    restrictive = (Rule("default", "/", 1, 60),)
    identity = _limiter(redis_client, "identity", restrictive)
    commerce = _limiter(
        redis.Redis.from_url(os.environ["RATE_LIMIT_TEST_REDIS_URL"], decode_responses=True),
        "commerce",
        restrictive,
    )

    with TestClient(_app(identity)) as identity_client, TestClient(_app(commerce)) as commerce_client:
        assert identity_client.get("/resource").status_code == 200
        assert commerce_client.get("/resource").status_code == 200
        assert identity_client.get("/resource").status_code == 429


def test_identity_otp_route_uses_a_tighter_policy_than_general_traffic():
    client = _redis_client()
    limiter = _limiter(client, "identity")
    with TestClient(_app(limiter)) as api:
        results = [api.post("/auth/phone/request").status_code for _ in range(6)]
    assert results == [200, 200, 200, 200, 200, 429]


def test_client_cannot_rotate_rate_limit_identity_with_spoofed_forwarded_headers():
    client = _redis_client()
    limiter = _limiter(client, "identity", (Rule("default", "/", 1, 60),))
    with TestClient(_app(limiter)) as api:
        first = api.get("/resource", headers={"X-Forwarded-For": "198.51.100.10"})
        second = api.get("/resource", headers={"X-Forwarded-For": "203.0.113.20"})
    assert first.status_code == 200
    assert second.status_code == 429


def test_readiness_pings_redis_but_liveness_and_internal_routes_are_not_rate_limited():
    client = _redis_client()
    limiter = _limiter(client, "identity", (Rule("default", "/", 1, 60),))
    with TestClient(_app(limiter)) as api:
        assert api.get("/health").status_code == 200
        assert api.get("/internal/private").status_code == 200
        assert api.get("/ready").status_code == 200
        assert api.get("/resource").status_code == 200
        assert api.get("/resource").status_code == 429


def test_redis_failure_fails_closed_in_production():
    class BrokenRedis:
        def ping(self):
            raise redis.ConnectionError("test outage")

        def eval(self, *_args):
            raise redis.ConnectionError("test outage")

    limiter = _limiter(BrokenRedis(), "identity")
    app = _app(limiter)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("APP_ENV", "production")
        with TestClient(app) as api:
            response = api.get("/resource")
            ready = api.get("/ready")
    assert response.status_code == 503
    assert response.headers["retry-after"] == "5"
    assert ready.status_code == 503


def test_rediss_client_requires_certificate_and_hostname_validation(monkeypatch):
    captured = {}
    class FakeRedis:
        @staticmethod
        def from_url(url, **kwargs):
            captured["url"] = url
            captured["kwargs"] = kwargs
            return object()

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LIMITER_REDIS_URL", "rediss://service_acl:strong-password@redis.internal:6380/0")
    monkeypatch.setenv("LIMITER_HMAC_SECRET", "service-hmac-secret-with-more-than-32-characters")
    monkeypatch.setattr("shared_security.rate_limit.redis.Redis", FakeRedis)

    limiter = DistributedRateLimiter.from_environment(
        service="identity", url_env="LIMITER_REDIS_URL", secret_env="LIMITER_HMAC_SECRET",
    )
    assert limiter is not None
    assert captured["kwargs"]["ssl_cert_reqs"] == "required"
    assert captured["kwargs"]["ssl_check_hostname"] is True


def test_production_requires_tls_redis_and_service_acl_credentials(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("RATE_LIMIT_REDIS_URL", raising=False)
    monkeypatch.delenv("RATE_LIMIT_HMAC_SECRET", raising=False)
    with pytest.raises(RateLimitConfigurationError, match="mandatory in production"):
        DistributedRateLimiter.from_environment(
            service="identity", url_env="RATE_LIMIT_REDIS_URL",
            secret_env="RATE_LIMIT_HMAC_SECRET",
        )

    monkeypatch.setenv("RATE_LIMIT_REDIS_URL", "redis://identity:password@redis.internal:6379/0")
    monkeypatch.setenv("RATE_LIMIT_HMAC_SECRET", "x" * 40)
    with pytest.raises(RateLimitConfigurationError, match="rediss"):
        DistributedRateLimiter.from_environment(
            service="identity", url_env="RATE_LIMIT_REDIS_URL",
            secret_env="RATE_LIMIT_HMAC_SECRET",
        )

    monkeypatch.setenv("RATE_LIMIT_REDIS_URL", "rediss://identity:password@redis.internal:6380/0")
    limiter = DistributedRateLimiter.from_environment(
        service="identity", url_env="RATE_LIMIT_REDIS_URL",
        secret_env="RATE_LIMIT_HMAC_SECRET",
    )
    assert limiter is not None


def test_redis_acl_user_is_confined_to_its_own_service_key_prefix():
    admin = _redis_client()
    username = "identity_rate_limit_test"
    password = "test-acl-password-with-sufficient-length"
    prefix = "tloomberg:rate:v1:identity:*"
    admin.execute_command(
        "ACL", "SETUSER", username, "on", f">{password}", f"~{prefix}",
        "+ping", "+eval", "+incr", "+pexpire", "+pttl",
    )
    restricted = redis.Redis(
        host=admin.connection_pool.connection_kwargs.get("host", "127.0.0.1"),
        port=admin.connection_pool.connection_kwargs.get("port", 6379),
        # The restricted ACL deliberately has no SELECT permission; connect
        # to Redis' default DB 0 so redis-py does not issue SELECT at startup.
        db=0,
        username=username,
        password=password,
        decode_responses=True,
    )
    try:
        identity = _limiter(restricted, "identity")
        allowed = identity.consume("198.51.100.8", "/auth/phone/request", "POST")
        assert allowed.allowed is True

        commerce = _limiter(restricted, "commerce")
        with pytest.raises(redis.exceptions.ResponseError):
            commerce.consume("198.51.100.8", "/payments/create", "POST")

        with pytest.raises(redis.exceptions.NoPermissionError):
            restricted.set("outside:namespace", "forbidden")
    finally:
        admin.execute_command("ACL", "DELUSER", username)
