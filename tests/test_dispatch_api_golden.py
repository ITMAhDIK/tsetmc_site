"""Step 7 golden tests for ``site_api.dispatch.dispatch_api`` (and its public read-only gate).

Written BEFORE refactoring the function. They pin its observable behaviour with a recording API object
and recording proxy stubs, so any restructuring must reproduce: the routing table, argument passing (and
which routes pass NO ``params``), proxy consultation order and short-circuiting, path parsing quirks,
method handling, the public read-only gate, the 501 routes and the exact error texts.

Where behaviour looks odd it is pinned as-is and the test says so (for example: the first two path
segments are ignored whatever they are, and ``stock_prices`` receives no params). Nothing here endorses
that behaviour or changes it.
"""
from __future__ import annotations

import pytest

import site_api.dispatch as dispatch
from site_api.dispatch import _allow_public_read, dispatch_api
from site_api.errors import ApiError

P = {"q": ["params-sentinel"]}      # distinct objects: arguments must be passed by identity, not copied
B = {"body": "body-sentinel"}
PREFIX = "/api/v1"

API_METHODS = {
    "market_overview", "market_watch", "stocks_search", "stock_detail", "stock_shareholders",
    "stock_ownership_series", "stock_corporate_actions", "stock_data_quality", "stock_prices",
    "shareholders_search", "shareholder_observation_history", "portfolio_investors", "portfolio_history",
    "portfolio_detail", "screener_query", "screener_export", "saved_filters_list", "saved_filters_create",
    "watchlist_get", "watchlist_add", "watchlist_remove", "admin_overview", "admin_manifests",
    "admin_errors", "admin_identity_queue"}

FORBIDDEN_403 = "درگاه عمومی فقط دسترسی خواندنی به داده‌های بازار دارد."
TRIGGER_501 = ("اجرای ایمپورت از پنل مدیریت وصل نشده است. "
               "پایپلاین جمع‌آوری فقط با دستور مستقیم و با تأیید جداگانه اجرا می‌شود.")
RESOLVE_501 = ("تأیید هویت از پنل مدیریت وصل نشده است؛ "
               "در حال حاضر هیچ لینک هویتی در انتظار تأیید نیست.")


def not_found(method, path):
    return "مسیر API یافت نشد: %s %s" % (method, path)


class RecordingApi:
    """Only the 25 real API methods exist; each records its call and returns a marker."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        if name not in API_METHODS:
            raise AttributeError(name)

        def call(*args):
            self.calls.append((name, args))
            return ("api-result", name)
        return call


class Proxies:
    def __init__(self):
        self.calls = []
        self.results = {}


@pytest.fixture
def api():
    return RecordingApi()


@pytest.fixture(autouse=True)
def proxies(monkeypatch):
    """Stub the four gateway clients by module attribute, exactly like the existing architecture tests."""
    monkeypatch.delenv("MARKET_PUBLIC_READ_ONLY", raising=False)
    recorder = Proxies()
    for key in ("market_data", "ownership", "portfolio", "screener"):
        def make(name):
            def proxy(*args):
                recorder.calls.append((name, args))
                result = recorder.results.get(name)
                if isinstance(result, BaseException):
                    raise result
                return result
            return proxy
        monkeypatch.setattr(dispatch, "proxy_%s_request" % key, make(key))
    return recorder


# --------------------------------------------------------------------------------------------
# The complete route table.  (method, path suffix, api method, argument spec, kind, proxy, public)
#   argument spec: "P" = the params object, "B" = the body object, anything else = a literal string
#   proxy: None or (client name, "P"|"B")  -> which gateway client is consulted and with what
#   public: reachable when MARKET_PUBLIC_READ_ONLY is on
# --------------------------------------------------------------------------------------------
ROUTES = [
    ("GET", "/market/overview", "market_overview", (), "json", None, True),
    ("GET", "/market/watch", "market_watch", ("P",), "json", None, True),
    ("GET", "/stocks/search", "stocks_search", ("P",), "json", ("market_data", "P"), True),
    ("GET", "/stocks/ABC", "stock_detail", ("ABC",), "json", None, True),
    ("GET", "/stocks/ABC/shareholders", "stock_shareholders", ("ABC", "P"), "json", ("ownership", "P"), True),
    ("GET", "/stocks/ABC/ownership-series", "stock_ownership_series", ("ABC", "P"), "json",
     ("ownership", "P"), True),
    ("GET", "/stocks/ABC/corporate-actions", "stock_corporate_actions", ("ABC",), "json", None, True),
    ("GET", "/stocks/ABC/data-quality", "stock_data_quality", ("ABC",), "json", None, True),
    ("GET", "/stocks/ABC/prices", "stock_prices", ("ABC",), "json", ("market_data", "P"), True),  # no params
    ("GET", "/shareholders/search", "shareholders_search", ("P",), "json", ("ownership", "P"), True),
    ("GET", "/shareholders/observation-history", "shareholder_observation_history", ("P",), "json",
     ("ownership", "P"), True),
    ("GET", "/portfolios/investors", "portfolio_investors", ("P",), "json", ("portfolio", "P"), True),
    ("GET", "/portfolios/XYZ/history", "portfolio_history", ("XYZ", "P"), "json", ("portfolio", "P"), True),
    ("GET", "/portfolios/XYZ", "portfolio_detail", ("XYZ", "P"), "json", ("portfolio", "P"), True),
    ("POST", "/screener/query", "screener_query", ("B",), "json", ("screener", "B"), True),
    ("POST", "/screener/export", "screener_export", ("B",), "xlsx", ("screener", "B"), True),
    ("GET", "/screener/saved-filters", "saved_filters_list", (), "json", None, False),
    ("POST", "/screener/saved-filters", "saved_filters_create", ("B",), "json", None, False),
    ("GET", "/watchlists/default", "watchlist_get", (), "json", None, False),
    ("POST", "/watchlists/default/symbols", "watchlist_add", ("B",), "json", None, False),
    ("DELETE", "/watchlists/default/symbols/ABC", "watchlist_remove", ("ABC",), "json", None, False),
    ("GET", "/admin/overview", "admin_overview", (), "json", None, False),
    ("GET", "/admin/manifests", "admin_manifests", ("P",), "json", None, False),
    ("GET", "/admin/errors", "admin_errors", ("P",), "json", None, False),
    ("GET", "/admin/identity/queue", "admin_identity_queue", ("P",), "json", None, False),
]
# Gateway-only routes: the proxy is consulted and, when it declines (None), no API method exists -> 404.
PROXY_ONLY = [("GET", "/market/instruments", ("market_data", "P")),
              ("GET", "/market/instruments/ABC", ("market_data", "P"))]
NOT_WIRED = [("POST", "/admin/ingestion/trigger", TRIGGER_501), ("POST", "/admin/identity/resolve", RESOLVE_501)]

ROUTE_IDS = ["%s %s" % (r[0], r[1]) for r in ROUTES]
PROXIED = [r for r in ROUTES if r[5] is not None]


def resolve(spec):
    return tuple(P if a == "P" else B if a == "B" else a for a in spec)


def proxy_arg(token):
    return P if token == "P" else B


def run(api, method, suffix, params=P, body=B):
    return dispatch_api(api, method, PREFIX + suffix, params, body)


# ============================================================================================
# 1. routing table
# ============================================================================================
@pytest.mark.parametrize("method,suffix,name,spec,kind,proxy,public", ROUTES, ids=ROUTE_IDS)
def test_route_calls_exactly_one_api_method_with_exact_arguments(api, proxies, method, suffix, name, spec,
                                                                 kind, proxy, public):
    result = run(api, method, suffix)

    assert result == (("api-result", name), 200, kind)
    assert [c[0] for c in api.calls] == [name]
    passed = api.calls[0][1]
    wanted = resolve(spec)
    assert len(passed) == len(wanted)
    for got, want in zip(passed, wanted):
        assert got is want if want in (P, B) else got == want   # params/body by identity, symbols by value
    expected_proxy = [] if proxy is None else [(proxy[0], (PREFIX + suffix, proxy_arg(proxy[1])))]
    assert proxies.calls == expected_proxy                       # only the matching gateway, never others


@pytest.mark.parametrize("method,suffix,name,spec,kind,proxy,public", PROXIED, ids=[
    "%s %s" % (r[0], r[1]) for r in PROXIED])
def test_a_proxy_answer_short_circuits_the_api_call_and_is_returned_untouched(api, proxies, method, suffix,
                                                                              name, spec, kind, proxy, public):
    answer = ("from-gateway", 200, "json")
    proxies.results[proxy[0]] = answer

    result = run(api, method, suffix)

    assert result is answer
    assert api.calls == []
    assert proxies.calls == [(proxy[0], (PREFIX + suffix, proxy_arg(proxy[1])))]


@pytest.mark.parametrize("falsy", [0, "", [], {}, False])
@pytest.mark.parametrize("method,suffix,name,spec,kind,proxy,public", PROXIED, ids=[
    "%s %s" % (r[0], r[1]) for r in PROXIED])
def test_only_none_means_the_proxy_declined(api, proxies, method, suffix, name, spec, kind, proxy, public, falsy):
    proxies.results[proxy[0]] = falsy      # any non-None value (even falsy) is returned as the answer
    assert run(api, method, suffix) is falsy
    assert api.calls == []


@pytest.mark.parametrize("method,suffix,name,spec,kind,proxy,public", PROXIED, ids=[
    "%s %s" % (r[0], r[1]) for r in PROXIED])
def test_proxy_errors_propagate_and_the_api_is_never_consulted(api, proxies, method, suffix, name, spec, kind,
                                                               proxy, public):
    failure = ApiError(503, "gateway down")
    proxies.results[proxy[0]] = failure

    with pytest.raises(ApiError) as caught:
        run(api, method, suffix)

    assert caught.value is failure
    assert api.calls == []


@pytest.mark.parametrize("method,suffix,proxy", PROXY_ONLY)
def test_gateway_only_routes_answer_from_the_proxy_or_fall_through_to_404(api, proxies, method, suffix, proxy):
    path = PREFIX + suffix
    with pytest.raises(ApiError) as caught:
        run(api, method, suffix)
    assert (caught.value.status, caught.value.detail) == (404, not_found(method, path))
    assert api.calls == [] and proxies.calls == [(proxy[0], (path, P))]

    proxies.calls.clear()
    proxies.results["market_data"] = ("gateway", 200, "json")
    assert run(api, method, suffix) == ("gateway", 200, "json")


def test_the_proxy_receives_the_full_original_path_including_prefix_and_trailing_slash(api, proxies):
    dispatch_api(api, "GET", "/api/v1/stocks/search/", P, B)
    dispatch_api(api, "GET", "/anything/else/stocks/search", P, B)
    assert proxies.calls == [("market_data", ("/api/v1/stocks/search/", P)),
                             ("market_data", ("/anything/else/stocks/search", P))]


# ============================================================================================
# 2. routing precedence and shape rules
# ============================================================================================
@pytest.mark.parametrize("suffix,expected", [
    ("/stocks/search", ("stocks_search", (P,))),                       # fixed route beats /stocks/{symbol}
    ("/portfolios/investors", ("portfolio_investors", (P,))),         # fixed route beats /portfolios/{id}
    ("/stocks/search/prices", ("stock_prices", ("search",))),         # ...but "search" is a symbol at 3 segments
    ("/portfolios/investors/history", ("portfolio_history", ("investors", P))),
    ("/stocks/market", ("stock_detail", ("market",))),
    ("/stocks/ABC/prices", ("stock_prices", ("ABC",))),
    ("/shareholders/search", ("shareholders_search", (P,))),
])
def test_precedence_between_fixed_and_parameterised_routes(api, suffix, expected):
    run(api, "GET", suffix)
    assert api.calls == [(expected[0], expected[1])]


@pytest.mark.parametrize("method,suffix", [
    ("GET", "/stocks/ABC/unknown"), ("GET", "/stocks/ABC/shareholders/extra"), ("GET", "/stocks"),
    ("GET", "/portfolios/XYZ/unknown"), ("GET", "/portfolios/XYZ/history/extra"), ("GET", "/portfolios"),
    ("GET", "/market"), ("GET", "/market/other"), ("GET", "/market/overview/extra"),
    ("GET", "/shareholders"), ("GET", "/shareholders/ABC"), ("GET", "/screener/query"),
    ("GET", "/watchlists/default/symbols"), ("GET", "/watchlists"), ("GET", "/watchlists/other"),
    ("DELETE", "/watchlists/default/symbols"), ("DELETE", "/watchlists/default/symbols/A/B"),
    ("DELETE", "/watchlists/default"), ("DELETE", "/stocks/ABC"),
    ("POST", "/screener"), ("POST", "/screener/query/extra"), ("POST", "/admin/overview"),
    ("GET", "/admin"), ("GET", "/admin/identity"), ("GET", "/admin/identity/resolve"),
    ("GET", "/nothing"),
])
def test_unmatched_shapes_are_404_without_touching_the_api(api, method, suffix):
    with pytest.raises(ApiError) as caught:
        run(api, method, suffix)
    assert (caught.value.status, caught.value.detail) == (404, not_found(method, PREFIX + suffix))
    assert api.calls == []


def test_every_route_rejects_every_other_method_with_404_and_no_proxy_call(api, proxies):
    defined = {(r[0], r[1]) for r in ROUTES} | {(m, s) for m, s, _ in NOT_WIRED} | {(m, s) for m, s, _ in PROXY_ONLY}
    paths = sorted({s for _, s in defined})
    for suffix in paths:
        for method in ("GET", "POST", "DELETE", "PUT", "PATCH", "HEAD", "OPTIONS", "get", "post"):
            if (method, suffix) in defined:
                continue
            proxies.calls.clear()
            with pytest.raises(ApiError) as caught:
                run(api, method, suffix)
            assert (caught.value.status, caught.value.detail) == (404, not_found(method, PREFIX + suffix))
            assert api.calls == [] and proxies.calls == [], (method, suffix)


# ============================================================================================
# 3. path parsing quirks
# ============================================================================================
@pytest.mark.parametrize("path", [
    "/api/v1/market/overview",
    "api/v1/market/overview",                    # no leading slash
    "//api//v1//market//overview//",             # empty segments are dropped
    "/api/v1/market/overview/",                  # trailing slash
    "/anything/else/market/overview",            # the first two segments are ignored, whatever they are
    "/x/y/market/overview",
])
def test_prefix_segments_are_skipped_not_validated(api, path):
    assert dispatch_api(api, "GET", path, P, B) == (("api-result", "market_overview"), 200, "json")


@pytest.mark.parametrize("path", [
    "", "/", "/api", "/api/v1", "/market/overview",       # too short: rest is empty or shifted
    "/api/v1/market/overview?x=1",                        # the query string is NOT stripped here
    "/api/v1/Market/Overview", "/api/v1/MARKET/overview",  # case-sensitive
    "/api/v1/market/ overview",
])
def test_paths_that_do_not_resolve_are_404_with_the_raw_path_in_the_message(api, path):
    with pytest.raises(ApiError) as caught:
        dispatch_api(api, "GET", path, P, B)
    assert (caught.value.status, caught.value.detail) == (404, not_found("GET", path))
    assert api.calls == []


def test_the_symbol_segment_is_passed_raw_without_decoding_or_trimming(api):
    dispatch_api(api, "GET", "/api/v1/stocks/%D9%81%D9%88%D9%84%D8%A7%D8%AF", P, B)
    dispatch_api(api, "GET", "/api/v1/stocks/ A B /prices", P, B)
    dispatch_api(api, "GET", "/api/v1/stocks/فولاد/corporate-actions", P, B)
    assert [c[1] for c in api.calls] == [("%D9%81%D9%88%D9%84%D8%A7%D8%AF",), (" A B ",), ("فولاد",)]


# ============================================================================================
# 4. results, errors and arguments
# ============================================================================================
def test_the_api_return_value_is_wrapped_unchanged_in_a_three_tuple(api):
    marker = object()
    api.market_overview = lambda: marker
    result = run(api, "GET", "/market/overview")
    assert result[0] is marker and result[1:] == (200, "json")


@pytest.mark.parametrize("failure", [ApiError(418, "teapot"), RuntimeError("boom"), KeyError("k")])
def test_exceptions_from_the_api_propagate_unchanged(api, failure):
    def explode(*_args):
        raise failure
    api.stock_detail = explode
    with pytest.raises(type(failure)) as caught:
        run(api, "GET", "/stocks/ABC")
    assert caught.value is failure


def test_params_and_body_are_not_copied_or_inspected(api):
    params, body = {"a": ["1"]}, {"b": 1}
    dispatch_api(api, "GET", "/api/v1/market/watch", params, body)
    dispatch_api(api, "POST", "/api/v1/screener/query", params, body)
    assert api.calls[0][1][0] is params and api.calls[1][1][0] is body
    assert params == {"a": ["1"]} and body == {"b": 1}


def test_params_and_body_may_be_none_and_are_forwarded_as_is(api):
    dispatch_api(api, "GET", "/api/v1/market/watch", None, None)
    dispatch_api(api, "POST", "/api/v1/screener/query", None, None)
    assert api.calls == [("market_watch", (None,)), ("screener_query", (None,))]


# ============================================================================================
# 5. the two 501 routes
# ============================================================================================
@pytest.mark.parametrize("method,suffix,detail", NOT_WIRED)
@pytest.mark.parametrize("body", [{}, {"symbol": "ABC"}, None, "text"])
def test_not_wired_routes_always_answer_501_and_touch_nothing(api, proxies, method, suffix, detail, body):
    with pytest.raises(ApiError) as caught:
        dispatch_api(api, method, PREFIX + suffix, P, body)
    assert (caught.value.status, caught.value.detail) == (501, detail)
    assert api.calls == [] and proxies.calls == []


# ============================================================================================
# 6. the public read-only gate
# ============================================================================================
@pytest.fixture
def public(monkeypatch):
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "true")


@pytest.mark.parametrize("value,is_public", [
    ("1", True), ("true", True), ("TRUE", True), ("True", True), (" yes ", True), ("on", True), ("ON", True),
    ("", False), ("0", False), ("false", False), ("off", False), ("no", False), ("2", False),
    ("enabled", False), ("tru", False), ("y", False),
])
def test_environment_flag_parsing(api, monkeypatch, value, is_public):
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", value)    # probe with a route that is never public
    if is_public:
        with pytest.raises(ApiError) as caught:
            run(api, "POST", "/screener/saved-filters")
        assert caught.value.status == 403
    else:
        assert run(api, "POST", "/screener/saved-filters")[1] == 200


def test_the_flag_is_read_on_every_call_and_unset_means_open(api, monkeypatch):
    assert run(api, "POST", "/screener/saved-filters")[1] == 200
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "yes")
    with pytest.raises(ApiError):
        run(api, "POST", "/screener/saved-filters")
    monkeypatch.delenv("MARKET_PUBLIC_READ_ONLY")
    assert run(api, "POST", "/screener/saved-filters")[1] == 200


@pytest.mark.parametrize("method,suffix,name,spec,kind,proxy,is_public", ROUTES, ids=ROUTE_IDS)
def test_public_mode_allows_only_market_reads_and_screener_posts(api, proxies, public, method, suffix, name,
                                                                 spec, kind, proxy, is_public):
    if is_public:
        assert run(api, method, suffix) == (("api-result", name), 200, kind)
        assert [c[0] for c in api.calls] == [name]
        return
    with pytest.raises(ApiError) as caught:
        run(api, method, suffix)
    if suffix.startswith("/admin"):
        assert (caught.value.status, caught.value.detail) == (404, not_found(method, PREFIX + suffix))
    else:
        assert (caught.value.status, caught.value.detail) == (403, FORBIDDEN_403)
    assert api.calls == [] and proxies.calls == []          # the gate runs before proxies and the API


@pytest.mark.parametrize("method,suffix,detail", NOT_WIRED)
def test_public_mode_hides_the_501_routes_behind_404(api, public, method, suffix, detail):
    with pytest.raises(ApiError) as caught:
        run(api, method, suffix)
    assert (caught.value.status, caught.value.detail) == (404, not_found(method, PREFIX + suffix))


@pytest.mark.parametrize("method,suffix,proxy", PROXY_ONLY)
def test_public_mode_still_reaches_the_gateway_for_instrument_routes(api, proxies, public, method, suffix, proxy):
    with pytest.raises(ApiError) as caught:
        run(api, method, suffix)
    assert caught.value.status == 404 and proxies.calls == [(proxy[0], (PREFIX + suffix, P))]


@pytest.mark.parametrize("path,status", [
    ("/api/v1/nothing", 403),                  # unknown paths are 403, not 404, in public mode
    ("/api/v1", 403), ("", 403), ("/", 403),
    ("/api/v1/stocks/ABC/unknown", 403), ("/api/v1/market/overview/extra", 403),
    ("/api/v1/admin", 404), ("/api/v1/admin/whatever", 404),
    ("/x/y/admin/overview", 404),              # the prefix is ignored here as well
    ("/api/v1/Admin/overview", 403),           # case-sensitive: not recognised as admin
])
def test_public_mode_answers_unknown_paths_with_403_except_admin_which_is_404(api, public, path, status):
    with pytest.raises(ApiError) as caught:
        dispatch_api(api, "GET", path, P, B)
    assert caught.value.status == status
    assert caught.value.detail == (not_found("GET", path) if status == 404 else FORBIDDEN_403)


@pytest.mark.parametrize("method", ["get", "HEAD", "PUT", "PATCH", "OPTIONS", "DELETE"])
def test_public_mode_blocks_every_method_except_get_and_screener_post(api, public, method):
    with pytest.raises(ApiError) as caught:
        run(api, method, "/market/overview")
    assert (caught.value.status, caught.value.detail) == (403, FORBIDDEN_403)


@pytest.mark.parametrize("method,rest,allowed", [
    # allowed
    ("POST", ["screener", "query"], True), ("POST", ["screener", "export"], True),
    ("GET", ["market", "overview"], True), ("GET", ["market", "watch"], True),
    ("GET", ["market", "instruments"], True), ("GET", ["market", "instruments", "X"], True),
    ("GET", ["stocks", "search"], True), ("GET", ["stocks", "X"], True),
    ("GET", ["stocks", "X", "shareholders"], True), ("GET", ["stocks", "X", "ownership-series"], True),
    ("GET", ["stocks", "X", "corporate-actions"], True), ("GET", ["stocks", "X", "data-quality"], True),
    ("GET", ["stocks", "X", "prices"], True), ("GET", ["shareholders", "search"], True),
    ("GET", ["shareholders", "observation-history"], True), ("GET", ["portfolios", "investors"], True),
    ("GET", ["portfolios", "X"], True), ("GET", ["portfolios", "X", "history"], True),
    # denied
    ("GET", [], False), ("GET", ["market"], False), ("GET", ["market", "other"], False),
    ("GET", ["market", "instruments", "X", "Y"], False), ("GET", ["stocks"], False),
    ("GET", ["stocks", "X", "unknown"], False), ("GET", ["stocks", "X", "Y", "Z"], False),
    ("GET", ["portfolios", "X", "unknown"], False), ("GET", ["shareholders"], False),
    ("GET", ["shareholders", "X"], False), ("GET", ["screener", "query"], False),
    ("GET", ["screener", "saved-filters"], False), ("GET", ["watchlists", "default"], False),
    ("GET", ["admin", "overview"], False), ("POST", ["screener", "saved-filters"], False),
    ("POST", ["screener", "query", "x"], False), ("POST", ["market", "overview"], False),
    ("DELETE", ["watchlists", "default", "symbols", "X"], False), ("get", ["market", "overview"], False),
    ("HEAD", ["market", "overview"], False), ("PUT", ["screener", "query"], False),
])
def test_allow_public_read_truth_table(method, rest, allowed):
    assert _allow_public_read(method, rest) is allowed


def test_public_mode_reachable_routes_match_the_route_table_exactly():
    reachable = {(r[0], r[1]) for r in ROUTES if r[6]}
    for method, suffix, *_ in ROUTES:
        rest = [s for s in (PREFIX + suffix).split("/") if s][2:]
        assert _allow_public_read(method, rest) is ((method, suffix) in reachable)
