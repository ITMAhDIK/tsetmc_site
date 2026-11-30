"""Step 6 characterization of the five Identity clients (safety net for any consolidation).

Clients pinned, each with its own error policy:
  analytics_service.identity   _request_identity / current_user
  commerce_service.identity    _request_identity / current_user (+ CSRF + user projection)
  crm_service.identity         _introspect / current_user
  notification_service.identity _call / current_user / verified_contact
  saas_core.auth.identity_client _request / introspect / user_action / identity_health

These tests record CURRENT behaviour. They do not claim it is correct or that the differences are
intentional: where two clients map the same upstream event differently, both mappings are pinned and the
divergence is called out in a comment. No retry exists in any client (one HTTP attempt, timeout 3 s).
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from starlette.requests import Request as StarletteRequest

import analytics_service.identity as analytics
import commerce_service.identity as commerce
import crm_service.identity as crm
import notification_service.identity as notification
import saas_core.auth.identity_client as saas

BASE_ENV = " http://identity.internal:8000/ "          # padded + trailing slash on purpose
BASE = "http://identity.internal:8000"
TOKEN = "s" * 32
CONTACT_TOKEN = "c" * 32
USER_ID = "11111111-1111-4111-8111-111111111111"
SESSION_ID = "22222222-2222-4222-8222-222222222222"
SESSION_TOKEN = "opaque-session-token"


def principal_body(**overrides):
    body = {"principal": {
        "user": {"id": USER_ID, "status": "active", "phone_e164": "+989120000000",
                 "phone_verified_at": "2026-01-01T00:00:00Z"},
        "session_id": SESSION_ID, "roles": ["user"], "permissions": ["market.read"],
        "mfa_enabled": True, "mfa_verified_at": "2026-01-01T00:00:00Z"}}
    for path, value in overrides.items():
        target = body["principal"]
        *parents, leaf = path.split(".")
        for part in parents:
            target = target[part]
        if value is _DELETE:
            target.pop(leaf, None)
        else:
            target[leaf] = value
    return body


_DELETE = object()


def encode(body, compact=True):
    return json.dumps(body, separators=(",", ":") if compact else None).encode("utf-8")


def padded(body, size):
    """Valid JSON of exactly ``size`` bytes (extra top-level key, ignored by every client)."""
    body = copy.deepcopy(body)
    body["pad"] = ""
    base = len(encode(body))
    body["pad"] = "x" * (size - base)
    raw = encode(body)
    assert len(raw) == size
    return raw


class Response:
    def __init__(self, raw):
        self.raw = raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, amount=-1):
        return self.raw if amount is None or amount < 0 else self.raw[:amount]


class Upstream:
    """Replaces ``urlopen`` in one client module and records every attempt."""

    def __init__(self):
        self.calls = []
        self.behaviour = encode(principal_body())

    def __call__(self, request, timeout=None):
        self.calls.append({
            "url": request.full_url, "method": request.get_method(),
            "headers": {k.lower(): v for k, v in request.header_items()},
            "body": request.data, "timeout": timeout})
        if isinstance(self.behaviour, BaseException):
            raise self.behaviour
        return Response(self.behaviour)


@pytest.fixture(autouse=True)
def configured_env(monkeypatch):
    monkeypatch.setenv("IDENTITY_SERVICE_URL", BASE_ENV)
    monkeypatch.setenv("IDENTITY_SERVICE_TOKEN", " %s " % TOKEN)
    monkeypatch.setenv("NOTIFICATION_IDENTITY_SERVICE_TOKEN", CONTACT_TOKEN)
    monkeypatch.delenv("COMMERCE_ALLOWED_ORIGINS", raising=False)


@pytest.fixture
def upstream(monkeypatch):
    fake = Upstream()
    for module in (analytics, commerce, crm, notification, saas):
        monkeypatch.setattr(module, "urlopen", fake)
    return fake


def outcome(fn, *args, **kwargs):
    try:
        return ("ok", fn(*args, **kwargs))
    except HTTPException as exc:
        return ("http", exc.status_code, exc.detail)
    except BaseException as exc:  # noqa: BLE001 - the exact exception type is what is being pinned
        return (type(exc).__name__, str(exc))


def http_error(code):
    return HTTPError(BASE + "/internal/introspect", code, "upstream", {}, None)


def make_request(method="GET", headers=None, cookies=None):
    raw = [(b"host", b"testserver")]
    for key, value in (headers or {}).items():
        raw.append((key.lower().encode(), value.encode()))
    if cookies:
        raw.append((b"cookie", "; ".join("%s=%s" % kv for kv in cookies.items()).encode()))
    return StarletteRequest({"type": "http", "method": method, "path": "/x", "query_string": b"",
                             "headers": raw, "scheme": "http", "server": ("testserver", 80)})


def bearer(token):
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


class FakeConn:
    """Stands in for the psycopg connection used by commerce.current_user."""

    def __init__(self):
        self.statements = []

    def transaction(self):
        return _Ctx(None)

    def cursor(self):
        return _Ctx(self)

    def execute(self, sql, params=()):
        self.statements.append((" ".join(sql.split()), params))


class _Ctx:
    def __init__(self, value):
        self.value = value

    def __enter__(self):
        return self.value

    def __exit__(self, *exc):
        return False


# ADAPTERS: one uniform way to run "introspect this session token" against each client.
def run_analytics(token=SESSION_TOKEN):
    return outcome(analytics._request_identity, token)


def run_commerce(token=SESSION_TOKEN):
    return outcome(commerce._request_identity, token)


def run_crm(token=SESSION_TOKEN):
    return outcome(crm._introspect, token)


def run_notification(token=SESSION_TOKEN):
    return outcome(notification._call, "/internal/introspect", {"token": token})


def run_saas(token=SESSION_TOKEN):
    return outcome(saas.introspect, token)


ALL_RUNNERS = {"analytics": run_analytics, "commerce": run_commerce, "crm": run_crm,
               "notification": run_notification, "saas": run_saas}


# ============================================================================================
# 1. request construction: URL, method, headers, body, timeout, no retry
# ============================================================================================
EXPECTED_REQUESTS = {
    # compact JSON + Accept header
    "analytics": ({"content-type": "application/json", "accept": "application/json",
                   "x-identity-service-token": TOKEN}, b'{"token":"%s"}' % SESSION_TOKEN.encode()),
    "commerce": ({"content-type": "application/json", "accept": "application/json",
                  "x-identity-service-token": TOKEN}, b'{"token":"%s"}' % SESSION_TOKEN.encode()),
    "saas": ({"content-type": "application/json", "accept": "application/json",
              "x-identity-service-token": TOKEN}, b'{"token":"%s"}' % SESSION_TOKEN.encode()),
    # default json.dumps separators, no Accept header
    "crm": ({"content-type": "application/json", "x-identity-service-token": TOKEN},
            b'{"token": "%s"}' % SESSION_TOKEN.encode()),
    "notification": ({"content-type": "application/json", "x-identity-service-token": TOKEN},
                     b'{"token": "%s"}' % SESSION_TOKEN.encode()),
}


@pytest.mark.parametrize("name", sorted(ALL_RUNNERS))
def test_introspection_request_is_a_single_post_with_the_documented_wire_format(upstream, name):
    ALL_RUNNERS[name]()

    assert len(upstream.calls) == 1
    call = upstream.calls[0]
    headers, body = EXPECTED_REQUESTS[name]
    assert call["url"] == BASE + "/internal/introspect"   # env value is stripped, trailing '/' removed
    assert call["method"] == "POST"
    assert call["headers"] == headers                     # service token env is stripped as well
    assert call["body"] == body                           # the SERVICE token is never in the body
    assert call["timeout"] == 3.0


def test_wire_format_differs_in_json_whitespace_and_accept_header_between_clients():
    # Pinned divergence: crm/notification send "{"token": "x"}" and omit Accept; the others do not.
    compact = {n for n, (_h, b) in EXPECTED_REQUESTS.items() if b" " not in b}
    with_accept = {n for n, (h, _b) in EXPECTED_REQUESTS.items() if "accept" in h}
    assert compact == with_accept == {"analytics", "commerce", "saas"}


@pytest.mark.parametrize("name", sorted(ALL_RUNNERS))
@pytest.mark.parametrize("failure", [URLError("down"), TimeoutError("slow"), http_error(503)])
def test_no_client_retries_a_failed_introspection(upstream, name, failure):
    upstream.behaviour = failure
    ALL_RUNNERS[name]()
    assert len(upstream.calls) == 1


def test_notification_contact_lookup_is_a_get_with_its_own_scoped_token_and_header(upstream):
    upstream.behaviour = encode({"contact": {"email": "a@example.com"}})

    assert notification.verified_contact(UUID(USER_ID)) == {"email": "a@example.com"}

    call = upstream.calls[0]
    assert (call["url"], call["method"], call["body"]) == (
        BASE + "/internal/notification-contact/" + USER_ID, "GET", None)
    assert call["headers"] == {"content-type": "application/json",
                               "x-notification-service-token": CONTACT_TOKEN}


def test_saas_user_action_and_health_requests(upstream):
    upstream.behaviour = encode({"ok": True})

    assert saas.user_action("/internal/sessions/revoke", user_token="user-tok", payload={"a": 1}) == {"ok": True}
    assert saas.identity_health() == {"ok": True}

    action, health = upstream.calls
    assert (action["method"], action["body"]) == ("POST", b'{"a":1}')
    assert action["headers"]["x-identity-user-token"] == "user-tok"
    assert action["headers"]["x-identity-service-token"] == TOKEN
    assert (health["url"], health["method"], health["body"]) == (BASE + "/health", "GET", None)
    assert "x-identity-user-token" not in health["headers"]


# ============================================================================================
# 2. configuration and token pre-checks (no HTTP attempt when they fail)
# ============================================================================================
CONFIG_ERRORS = {
    "analytics": ("IdentityUnavailable", "private Identity connection is not configured"),
    "commerce": ("IdentityUnavailable", "Identity service is not configured"),
    "crm": ("RuntimeError", "Identity unavailable"),
    "notification": ("RuntimeError", "Identity unavailable"),
    "saas": ("IdentityUnavailable", "Identity service is not configured"),
}


@pytest.mark.parametrize("name", sorted(ALL_RUNNERS))
@pytest.mark.parametrize("env,value", [
    ("IDENTITY_SERVICE_URL", ""), ("IDENTITY_SERVICE_URL", "   "),
    ("IDENTITY_SERVICE_TOKEN", ""), ("IDENTITY_SERVICE_TOKEN", "x" * 31),
])
def test_missing_or_short_configuration_fails_before_any_http_attempt(upstream, monkeypatch, name, env, value):
    monkeypatch.setenv(env, value)
    assert ALL_RUNNERS[name]() == CONFIG_ERRORS[name]
    assert upstream.calls == []


@pytest.mark.parametrize("name", sorted(ALL_RUNNERS))
def test_a_32_character_service_token_is_accepted(upstream, monkeypatch, name):
    monkeypatch.setenv("IDENTITY_SERVICE_TOKEN", "x" * 32)
    assert ALL_RUNNERS[name]()[0] == "ok"


def test_notification_contact_uses_only_its_own_token_variable(upstream, monkeypatch):
    monkeypatch.delenv("NOTIFICATION_IDENTITY_SERVICE_TOKEN")
    with pytest.raises(RuntimeError, match="Identity unavailable"):   # shared token alone is not enough
        notification.verified_contact(UUID(USER_ID))
    assert upstream.calls == []

    monkeypatch.delenv("IDENTITY_SERVICE_TOKEN")
    monkeypatch.setenv("NOTIFICATION_IDENTITY_SERVICE_TOKEN", CONTACT_TOKEN)
    upstream.behaviour = encode({"contact": {}})
    assert notification.verified_contact(UUID(USER_ID)) == {}         # and the contact token alone suffices


@pytest.mark.parametrize("token", ["", None, 5, "t" * 257])
def test_analytics_rejects_unusable_tokens_before_reading_configuration(upstream, monkeypatch, token):
    monkeypatch.delenv("IDENTITY_SERVICE_URL")   # would otherwise be a "not configured" error
    assert run_analytics(token) == ("IdentityUnavailable", "invalid session token")
    assert upstream.calls == []


@pytest.mark.parametrize("token", ["", "t" * 257])
def test_saas_introspect_rejects_unusable_tokens_before_any_call(upstream, token):
    assert run_saas(token) == ("IdentityUnauthorized", "Authentication required")
    assert upstream.calls == []


def test_only_some_clients_cap_the_token_length_other_clients_forward_it_upstream(upstream):
    long_token = "t" * 300
    assert run_crm(long_token)[0] == "ok" and run_notification(long_token)[0] == "ok"
    assert run_commerce(long_token)[0] == "ok"      # commerce caps it later, in current_user
    assert len(upstream.calls) == 3


@pytest.mark.parametrize("name", sorted(ALL_RUNNERS))
def test_a_base_url_that_is_not_http_is_treated_as_unavailable_by_the_real_urlopen(monkeypatch, name):
    # Uses the REAL urlopen (no network is touched): "host:8000/..." parses "host" as an unknown scheme
    # and urllib raises URLError, which every client translates like any other connection failure.
    monkeypatch.setenv("IDENTITY_SERVICE_URL", "identity.internal:8000")
    expected = {"analytics": ("IdentityUnavailable", "Identity service is unavailable"),
                "commerce": ("IdentityUnavailable", "Identity service is unavailable"),
                "crm": ("RuntimeError", "Identity unavailable"),
                "notification": ("RuntimeError", "Identity unavailable"),
                "saas": ("IdentityUnavailable", "Identity is temporarily unavailable")}
    assert ALL_RUNNERS[name]() == expected[name]


@pytest.mark.parametrize("name", sorted(ALL_RUNNERS))
def test_a_base_url_without_any_colon_raises_value_error_from_request_construction(upstream, monkeypatch, name):
    # Pinned as-is: Request() itself fails (outside every client's try block), so nothing translates it.
    monkeypatch.setenv("IDENTITY_SERVICE_URL", "identity")
    result = ALL_RUNNERS[name]()
    assert result[0] == "ValueError" and "unknown url type" in result[1]
    assert upstream.calls == []


# ============================================================================================
# 3. upstream HTTP status mapping (the divergence matrix)
# ============================================================================================
CODES = [400, 401, 403, 404, 408, 409, 418, 422, 429, 500, 502, 503]
UNAVAILABLE_SET = {403, 404, 408, 429, 500, 502, 503}


def analytics_expected(code):
    if code in (400, 401):
        return ("IdentityUnavailable", "session is invalid or expired")
    if code in UNAVAILABLE_SET:
        return ("IdentityUnavailable", "Identity service is unavailable")
    return ("IdentityUnavailable", "Identity service rejected the request")      # 409, 418, 422


def commerce_expected(code):
    return ("IdentityUnauthorized", "") if code == 401 else ("IdentityUnavailable", "Identity request failed")


def crm_expected(code):
    if code >= 500 or code in {403, 404, 408, 429}:
        return ("RuntimeError", "Identity unavailable")
    return ("PermissionError", "Invalid session")                                # 400, 401, 409, 418, 422


def notification_expected(code):
    return ("PermissionError", "") if code in {400, 401} else ("RuntimeError", "Identity unavailable")


def saas_expected(code):
    if code == 401:
        return ("IdentityUnauthorized", "Identity rejected the request")
    if code in {403, 404, 409, 422}:
        return ("IdentityRequestError", "Identity request was rejected")
    return ("IdentityUnavailable", "Identity returned an error")


MATRIX = {"analytics": (run_analytics, analytics_expected), "commerce": (run_commerce, commerce_expected),
          "crm": (run_crm, crm_expected), "notification": (run_notification, notification_expected),
          "saas": (run_saas, saas_expected)}


@pytest.mark.parametrize("name", sorted(MATRIX))
@pytest.mark.parametrize("code", CODES)
def test_upstream_status_code_mapping_per_client(upstream, name, code):
    runner, expected = MATRIX[name]
    upstream.behaviour = http_error(code)
    assert runner() == expected(code)
    assert len(upstream.calls) == 1


def test_saas_request_error_carries_the_upstream_status_code(upstream):
    for code in (403, 404, 409, 422):
        upstream.behaviour = http_error(code)
        with pytest.raises(saas.IdentityRequestError) as caught:
            saas.introspect(SESSION_TOKEN)
        assert caught.value.status_code == code


# ============================================================================================
# 4. network failures and response handling
# ============================================================================================
@pytest.mark.parametrize("failure", [URLError("down"), TimeoutError("slow"), ConnectionResetError("reset")])
def test_network_failures_are_translated_by_every_client(upstream, failure):
    upstream.behaviour = failure
    assert run_analytics() == ("IdentityUnavailable", "Identity service is unavailable")
    assert run_commerce() == ("IdentityUnavailable", "Identity service is unavailable")
    assert run_crm() == ("RuntimeError", "Identity unavailable")
    assert run_notification() == ("RuntimeError", "Identity unavailable")
    assert run_saas() == ("IdentityUnavailable", "Identity is temporarily unavailable")


def test_a_plain_value_error_from_urlopen_is_translated_only_by_analytics(upstream):
    upstream.behaviour = ValueError("boom")
    assert run_analytics() == ("IdentityUnavailable", "Identity service is unavailable")
    for runner in (run_commerce, run_crm, run_notification, run_saas):
        assert runner() == ("ValueError", "boom")       # propagates untranslated


def test_response_size_limits_differ_70kb_is_rejected_by_three_clients_and_accepted_by_two(upstream):
    upstream.behaviour = padded(principal_body(), 70 * 1024)
    assert run_analytics() == ("IdentityUnavailable", "Identity response exceeded its size limit")
    assert run_crm() == ("RuntimeError", "Identity response too large")
    assert run_notification() == ("RuntimeError", "Identity response too large")
    assert run_commerce()[0] == "ok"
    assert run_saas()[0] == "ok"


def test_the_64kb_boundary_is_inclusive_for_the_three_strict_clients(upstream):
    upstream.behaviour = padded(principal_body(), 65536)
    assert run_analytics()[0] == "ok" and run_crm()[0] == "ok" and run_notification()[0] == "ok"
    upstream.behaviour = padded(principal_body(), 65537)
    assert run_analytics()[1] == "Identity response exceeded its size limit"
    assert run_crm()[1] == "Identity response too large"
    assert run_notification()[1] == "Identity response too large"


def test_the_two_256kb_clients_truncate_silently_so_an_oversized_body_looks_like_invalid_json(upstream):
    upstream.behaviour = padded(principal_body(), 300 * 1024)
    assert run_commerce() == ("IdentityUnavailable", "Identity service is unavailable")
    assert run_saas() == ("IdentityUnavailable", "Identity is temporarily unavailable")


@pytest.mark.parametrize("raw", [b"", b"not json", b"\xff\xfe", b"[]", b"null", b"{}"])
def test_unusable_response_bodies(upstream, raw):
    upstream.behaviour = raw
    expected = {
        b"": {"analytics": ("IdentityUnavailable", "Identity returned an invalid principal"),
              "commerce": ("IdentityUnavailable", "Identity service is unavailable"),
              "crm": ("RuntimeError", "Invalid Identity response"),
              "notification": ("RuntimeError", "Invalid Identity response"),
              "saas": ("IdentityUnavailable", "Identity returned an invalid principal")},  # empty -> {}
        b"not json": {"analytics": ("IdentityUnavailable", "Identity returned an invalid principal"),
                      "commerce": ("IdentityUnavailable", "Identity service is unavailable"),
                      "crm": ("RuntimeError", "Invalid Identity response"),
                      "notification": ("RuntimeError", "Invalid Identity response"),
                      "saas": ("IdentityUnavailable", "Identity is temporarily unavailable")},
        b"\xff\xfe": {"analytics": ("IdentityUnavailable", "Identity returned an invalid principal"),
                      "commerce": ("IdentityUnavailable", "Identity service is unavailable"),
                      "crm": ("RuntimeError", "Invalid Identity response"),
                      "notification": ("RuntimeError", "Invalid Identity response"),
                      "saas": ("IdentityUnavailable", "Identity is temporarily unavailable")},
        b"[]": {"analytics": ("IdentityUnavailable", "Identity returned an invalid principal"),
                "commerce": ("IdentityUnavailable", "Identity returned an invalid principal"),
                "crm": ("RuntimeError", "Invalid Identity response"),
                "saas": ("IdentityUnavailable", "Identity returned an invalid response")},
        b"null": {"analytics": ("IdentityUnavailable", "Identity returned an invalid principal"),
                  "commerce": ("IdentityUnavailable", "Identity returned an invalid principal"),
                  "crm": ("RuntimeError", "Invalid Identity response"),
                  "saas": ("IdentityUnavailable", "Identity returned an invalid response")},
        b"{}": {"analytics": ("IdentityUnavailable", "Identity returned an invalid principal"),
                "commerce": ("IdentityUnavailable", "Identity returned an invalid principal"),
                "crm": ("RuntimeError", "Invalid Identity response"),
                "saas": ("IdentityUnavailable", "Identity returned an invalid principal")},
    }[raw]
    # notification._call only parses JSON; the "principal" access happens in its current_user (section 6),
    # so here it returns whatever JSON decoded to (or raises for undecodable bodies).
    actual = {name: runner() for name, runner in ALL_RUNNERS.items()}
    for name in ("analytics", "commerce", "crm", "saas"):
        assert actual[name] == expected[name], name
    if raw in (b"", b"not json", b"\xff\xfe"):
        assert actual["notification"] == expected["notification"]
    else:
        assert actual["notification"] == ("ok", json.loads(raw))


# ============================================================================================
# 5. principal validation and return shape (introspection differences)
# ============================================================================================
def test_analytics_returns_a_normalised_principal(upstream):
    assert run_analytics() == ("ok", {
        "id": UUID(USER_ID), "session_id": UUID(SESSION_ID),
        "user": principal_body()["principal"]["user"], "roles": ["user"],
        "permissions": ["market.read"], "mfa_enabled": True, "mfa_verified_at": "2026-01-01T00:00:00Z"})


@pytest.mark.parametrize("change", [
    {"user.status": "suspended"}, {"permissions": ["ok", 5]}, {"permissions": "market.read"},
    {"roles": [None]}, {"roles": "user"}, {"mfa_enabled": "yes"}, {"mfa_enabled": _DELETE},
    {"session_id": "not-a-uuid"}, {"session_id": _DELETE}, {"user.id": "nope"},
])
def test_analytics_validates_the_principal_strictly(upstream, change):
    upstream.behaviour = encode(principal_body(**change))
    assert run_analytics() == ("IdentityUnavailable", "Identity returned an invalid principal")


def test_crm_returns_a_five_key_principal_and_validates_only_shapes(upstream):
    assert run_crm() == ("ok", {"id": UUID(USER_ID), "roles": ["user"], "permissions": ["market.read"],
                                "mfa_enabled": True, "mfa_verified_at": "2026-01-01T00:00:00Z"})
    upstream.behaviour = encode(principal_body(roles=[1, None], permissions=[{"x": 1}],
                                               mfa_enabled="yes", session_id=_DELETE))
    kind, value = run_crm()
    assert kind == "ok" and value["roles"] == [1, None] and value["mfa_enabled"] == "yes"   # not type-checked


@pytest.mark.parametrize("change", [{"user.status": "suspended"}, {"roles": "user"}, {"permissions": "x"},
                                    {"mfa_enabled": _DELETE}, {"user.id": "nope"}])
def test_crm_rejects_bad_principals_as_invalid_identity_response(upstream, change):
    upstream.behaviour = encode(principal_body(**change))
    assert run_crm() == ("RuntimeError", "Invalid Identity response")


def test_commerce_returns_the_raw_principal_without_validating_roles_permissions_or_mfa(upstream):
    upstream.behaviour = encode(principal_body(roles="weird", permissions=5, mfa_enabled="yes"))
    kind, principal = run_commerce()
    assert kind == "ok"
    assert (principal["roles"], principal["permissions"], principal["mfa_enabled"]) == ("weird", 5, "yes")
    assert principal["user"]["id"] == USER_ID          # ids are converted later, in current_user


@pytest.mark.parametrize("payload", [{"principal": 5}, {"principal": {"user": []}}, {"principal": {}}])
def test_commerce_requires_a_principal_with_a_user_object(upstream, payload):
    upstream.behaviour = encode(payload)
    assert run_commerce() == ("IdentityUnavailable", "Identity returned an invalid principal")


def test_saas_introspect_adds_the_session_token_and_only_checks_shape(upstream):
    kind, principal = run_saas()
    assert kind == "ok" and principal["_identity_token"] == SESSION_TOKEN
    upstream.behaviour = encode(principal_body(**{"user.status": "suspended", "permissions": 5}))
    assert run_saas()[0] == "ok"                       # no status / permission validation here
    upstream.behaviour = encode({"principal": {"user": 5}})
    assert run_saas() == ("IdentityUnavailable", "Identity returned an invalid principal")


def test_saas_enabled_flag_reflects_only_the_url(monkeypatch):
    assert saas.identity_enabled() is True
    monkeypatch.setenv("IDENTITY_SERVICE_URL", "  ")
    assert saas.identity_enabled() is False


# ============================================================================================
# 6. current_user: token extraction and public HTTP mapping
# ============================================================================================
def call_current_user(name, *, bearer_token=None, cookie=None, method="GET", headers=None, conn=None):
    request = make_request(method, headers, {"tloomberg_session": cookie} if cookie else None)
    credentials = bearer(bearer_token) if bearer_token is not None else None
    module = {"analytics": analytics, "commerce": commerce, "crm": crm, "notification": notification}[name]
    if name == "commerce":
        return outcome(module.current_user, request, credentials, conn or FakeConn())
    return outcome(module.current_user, request, credentials)


FASTAPI_CLIENTS = ["analytics", "commerce", "crm", "notification"]


@pytest.mark.parametrize("name", FASTAPI_CLIENTS)
def test_current_user_without_any_token_is_401_authentication_required(upstream, name):
    assert call_current_user(name) == ("http", 401, "authentication required")
    assert upstream.calls == []


@pytest.mark.parametrize("name", FASTAPI_CLIENTS)
def test_bearer_wins_over_cookie_and_cookie_is_the_fallback(upstream, name):
    call_current_user(name, bearer_token="bearer-tok", cookie="cookie-tok")
    call_current_user(name, cookie="cookie-tok")
    with_both, cookie_only = upstream.calls
    assert b"bearer-tok" in with_both["body"] and b"cookie-tok" not in with_both["body"]
    assert b"cookie-tok" in cookie_only["body"]


def test_an_empty_bearer_token_blocks_the_cookie_fallback_except_in_commerce(upstream):
    for name in ("analytics", "crm", "notification"):
        assert call_current_user(name, bearer_token="", cookie="cookie-tok") == (
            "http", 401, "authentication required")
    assert upstream.calls == []
    assert call_current_user("commerce", bearer_token="", cookie="cookie-tok")[0] == "ok"   # falls back
    assert b"cookie-tok" in upstream.calls[0]["body"]


def test_current_user_success_shapes(upstream):
    kind, user = call_current_user("analytics", bearer_token="t")
    assert kind == "ok" and set(user) == {"id", "session_id", "user", "roles", "permissions",
                                          "mfa_enabled", "mfa_verified_at"}
    assert call_current_user("crm", bearer_token="t") == ("ok", {
        "id": UUID(USER_ID), "roles": ["user"], "permissions": ["market.read"],
        "mfa_enabled": True, "mfa_verified_at": "2026-01-01T00:00:00Z"})
    assert call_current_user("notification", bearer_token="t") == ("ok", {
        "id": UUID(USER_ID), "permissions": ["market.read"], "roles": ["user"]})
    kind, principal = call_current_user("commerce", bearer_token="t")
    assert kind == "ok" and principal["id"] == UUID(USER_ID) and principal["user"]["id"] == UUID(USER_ID)


def test_notification_defaults_roles_to_an_empty_list(upstream):
    upstream.behaviour = encode(principal_body(roles=_DELETE))
    assert call_current_user("notification", bearer_token="t") == ("ok", {
        "id": UUID(USER_ID), "permissions": ["market.read"], "roles": []})


def test_current_user_status_mapping_for_upstream_failures(upstream):
    """(upstream behaviour) -> public HTTP result, for each FastAPI client."""
    def run(behaviour):
        upstream.behaviour = behaviour
        return {n: call_current_user(n, bearer_token="t") for n in FASTAPI_CLIENTS}

    unavailable = run(http_error(503))
    assert unavailable == {
        "analytics": ("http", 503, "Identity service is unavailable"),
        "commerce": ("http", 503, "Identity service is temporarily unavailable"),
        "crm": ("http", 503, "Identity service unavailable"),
        "notification": ("http", 503, "Identity service unavailable")}

    rejected = run(http_error(401))
    assert rejected == {
        "analytics": ("http", 401, "session is invalid or expired"),
        "commerce": ("http", 401, "authentication required"),
        "crm": ("http", 401, "invalid session"),
        "notification": ("http", 401, "invalid session")}

    # Divergence worth knowing: an upstream 409/422 is a public 401 for analytics and crm,
    # but a public 503 for commerce and notification.
    conflict = run(http_error(409))
    assert conflict == {
        "analytics": ("http", 401, "Identity service rejected the request"),
        "commerce": ("http", 503, "Identity service is temporarily unavailable"),
        "crm": ("http", 401, "invalid session"),
        "notification": ("http", 503, "Identity service unavailable")}

    # Divergence: a malformed (but reachable) Identity response is a public 401 for analytics only.
    upstream.behaviour = b"not json"
    assert call_current_user("analytics", bearer_token="t") == (
        "http", 401, "Identity returned an invalid principal")
    for name in ("commerce", "crm", "notification"):
        assert call_current_user(name, bearer_token="t")[1] == 503


def test_inactive_user_is_a_different_public_error_in_each_client(upstream):
    upstream.behaviour = encode(principal_body(**{"user.status": "suspended"}))
    assert call_current_user("analytics", bearer_token="t") == ("http", 401, "Identity returned an invalid principal")
    assert call_current_user("commerce", bearer_token="t") == ("http", 403, "active account required")
    assert call_current_user("crm", bearer_token="t") == ("http", 503, "Identity service unavailable")
    assert call_current_user("notification", bearer_token="t") == ("http", 503, "Identity service unavailable")


def test_oversized_upstream_response_is_a_public_401_for_analytics_and_503_for_crm_notification(upstream):
    upstream.behaviour = padded(principal_body(), 70 * 1024)
    assert call_current_user("analytics", bearer_token="t") == (
        "http", 401, "Identity response exceeded its size limit")
    assert call_current_user("crm", bearer_token="t")[1] == 503
    assert call_current_user("notification", bearer_token="t")[1] == 503
    assert call_current_user("commerce", bearer_token="t")[0] == "ok"


def test_token_longer_than_256_is_handled_per_client(upstream):
    long_token = "t" * 257
    assert call_current_user("analytics", bearer_token=long_token) == ("http", 401, "invalid session token")
    assert call_current_user("commerce", bearer_token=long_token) == ("http", 401, "authentication required")
    assert upstream.calls == []                      # both refuse locally
    assert call_current_user("crm", bearer_token=long_token)[0] == "ok"
    assert call_current_user("notification", bearer_token=long_token)[0] == "ok"
    assert len(upstream.calls) == 2                  # these two forward it to Identity


def test_missing_mfa_flag_breaks_crm_but_not_notification(upstream):
    upstream.behaviour = encode(principal_body(mfa_enabled=_DELETE))
    assert call_current_user("crm", bearer_token="t") == ("http", 503, "Identity service unavailable")
    assert call_current_user("notification", bearer_token="t")[0] == "ok"
    assert call_current_user("commerce", bearer_token="t")[0] == "ok"


def test_notification_current_user_requires_a_permissions_list_and_translates_decode_errors(upstream):
    upstream.behaviour = encode(principal_body(permissions="x"))
    assert call_current_user("notification", bearer_token="t") == ("http", 503, "Identity service unavailable")
    for raw in (b"[]", b"null", b"{}"):
        upstream.behaviour = raw
        assert call_current_user("notification", bearer_token="t") == (
            "http", 503, "Identity service unavailable")


# ============================================================================================
# 7. notification.verified_contact failure semantics
# ============================================================================================
def test_verified_contact_swallows_only_auth_rejections(upstream):
    for code in (400, 401):
        upstream.behaviour = http_error(code)
        assert notification.verified_contact(UUID(USER_ID)) == {}
    for code in (403, 404, 500):
        upstream.behaviour = http_error(code)
        with pytest.raises(RuntimeError, match="Identity unavailable"):
            notification.verified_contact(UUID(USER_ID))
    upstream.behaviour = encode({"nothing": 1})
    assert notification.verified_contact(UUID(USER_ID)) == {}       # missing "contact" -> {}


# ============================================================================================
# 8. commerce: CSRF rules, projection and ordering
# ============================================================================================
@pytest.mark.parametrize("headers,allowed,ok", [
    ({}, "", False),                                                       # no Origin / Referer
    ({"origin": "http://testserver"}, "", True),                           # same origin
    ({"origin": "HTTP://TESTSERVER"}, "", True),                           # case-insensitive
    ({"origin": "http://evil.example"}, "", False),
    ({"origin": "http://evil.example"}, "http://evil.example", True),      # COMMERCE_ALLOWED_ORIGINS
    ({"origin": "http://evil.example"}, " http://evil.example/ , http://x ", True),
    ({"referer": "http://testserver/some/page?q=1"}, "", True),            # Referer fallback
    ({"referer": "not a url"}, "", False),
    ({"origin": "http://testserver/path"}, "", False),                     # origin with a path
    ({"origin": "http://testserver?x=1"}, "", False),
    ({"origin": "http://user:pw@testserver"}, "", False),
    ({"origin": "ftp://testserver"}, "", False),
    ({"origin": "null"}, "", False),
])
def test_commerce_csrf_origin_rules(upstream, monkeypatch, headers, allowed, ok):
    if allowed:
        monkeypatch.setenv("COMMERCE_ALLOWED_ORIGINS", allowed)
    result = call_current_user("commerce", method="POST", cookie="cookie-tok", headers=headers)
    assert (result[0] == "ok") is ok
    if not ok:
        assert result == ("http", 403, "request origin is not allowed")
        assert upstream.calls == []                  # rejected before Identity is contacted


@pytest.mark.parametrize("method,cookie,bearer_token,csrf_checked", [
    ("POST", "c", None, True), ("PUT", "c", None, True), ("DELETE", "c", None, True),
    ("GET", "c", None, False), ("HEAD", "c", None, False), ("OPTIONS", "c", None, False),
    ("POST", "c", "b", False),            # an explicit bearer token is not cookie-borne, so no CSRF check
    ("POST", None, "b", False),
])
def test_commerce_csrf_is_only_enforced_for_cookie_authenticated_unsafe_methods(
        upstream, method, cookie, bearer_token, csrf_checked):
    result = call_current_user("commerce", method=method, cookie=cookie, bearer_token=bearer_token)
    assert (result == ("http", 403, "request origin is not allowed")) is csrf_checked


def test_commerce_projects_a_minimal_user_and_wallet_row(upstream):
    conn = FakeConn()
    call_current_user("commerce", bearer_token="t", conn=conn)

    (user_sql, user_params), (wallet_sql, wallet_params) = conn.statements
    assert user_sql.startswith("INSERT INTO users(id,status,phone_e164,phone_verified_at)")
    assert "ON CONFLICT(id) DO UPDATE SET" in user_sql
    assert user_params == (UUID(USER_ID), "active", "+989120000000",
                           datetime(2026, 1, 1, tzinfo=timezone.utc))   # 'Z' suffix parsed as UTC
    assert wallet_sql == "INSERT INTO wallet_accounts(user_id) VALUES (%s) ON CONFLICT DO NOTHING"
    assert wallet_params == (UUID(USER_ID),)


@pytest.mark.parametrize("change,expected", [
    ({"user.id": "nope"}, (503, "Identity returned an invalid user identity")),
    ({"user.id": 5}, (503, "Identity returned an invalid user identity")),
    ({"user.phone_verified_at": "yesterday"}, (503, "Identity returned invalid verification metadata")),
    ({"user.status": "suspended"}, (403, "active account required")),
])
def test_commerce_rejections_happen_before_any_database_write(upstream, change, expected):
    conn = FakeConn()
    upstream.behaviour = encode(principal_body(**change))
    assert call_current_user("commerce", bearer_token="t", conn=conn) == ("http", *expected)
    assert conn.statements == []


def test_commerce_accepts_a_missing_or_null_phone_verification_time(upstream):
    for change in ({"user.phone_verified_at": None}, {"user.phone_verified_at": _DELETE}):
        conn = FakeConn()
        upstream.behaviour = encode(principal_body(**change))
        assert call_current_user("commerce", bearer_token="t", conn=conn)[0] == "ok"
        assert conn.statements[0][1][3] is None
