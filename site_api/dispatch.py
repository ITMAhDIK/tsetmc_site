"""Versioned HTTP API route dispatch for the legacy SiteApi adapter.

This module intentionally contains no HTTP server, database access, or business
logic. It maps the stable /api/v1 route contract to methods on the application
API object. Keep this function deterministic and side-effect free except for
the selected API method invocation.
"""

import os

from .errors import ApiError
from .market_data_client import proxy_market_data_request
from .ownership_client import proxy_ownership_request
from .portfolio_client import proxy_portfolio_request
from .screener_client import proxy_screener_request


def _public_read_only() -> bool:
    return os.getenv("MARKET_PUBLIC_READ_ONLY", "").strip().lower() in {"1", "true", "yes", "on"}


def _allow_public_read(method: str, rest: list[str]) -> bool:
    """Allow only public market reads and side-effect-free screener POST queries."""
    if method == "POST" and rest in (["screener", "query"], ["screener", "export"]):
        return True
    if method != "GET":
        return False
    if rest in (["market", "overview"], ["market", "watch"],
                ["market", "instruments"], ["stocks", "search"], ["shareholders", "search"],
                ["shareholders", "observation-history"], ["portfolios", "investors"]):
        return True
    if len(rest) == 3 and rest[:2] == ["market", "instruments"]:
        return True
    if len(rest) == 2 and rest[0] in {"stocks", "portfolios"}:
        return True
    if len(rest) == 3 and rest[0] == "stocks" and rest[2] in {
        "shareholders", "ownership-series", "corporate-actions", "data-quality", "prices"
    }:
        return True
    if len(rest) == 3 and rest[0] == "portfolios" and rest[2] == "history":
        return True
    return False


_NO_PARAMS, _PARAMS, _BODY = "none", "params", "body"
_NO_ROUTE = object()

_PUBLIC_READ_ONLY_DETAIL = "درگاه عمومی فقط دسترسی خواندنی به داده‌های بازار دارد."
_TRIGGER_NOT_WIRED_DETAIL = (
    "اجرای ایمپورت از پنل مدیریت وصل نشده است. "
    "پایپلاین جمع‌آوری فقط با دستور مستقیم و با تأیید جداگانه اجرا می‌شود.")
_RESOLVE_NOT_WIRED_DETAIL = (
    "تأیید هویت از پنل مدیریت وصل نشده است؛ "
    "در حال حاضر هیچ لینک هویتی در انتظار تأیید نیست.")

# Fixed routes: path tuple -> (API method name, which request object it receives, response kind).
_GET_ROUTES = {
    ("market", "overview"): ("market_overview", _NO_PARAMS, "json"),
    ("market", "watch"): ("market_watch", _PARAMS, "json"),
    ("stocks", "search"): ("stocks_search", _PARAMS, "json"),
    ("shareholders", "search"): ("shareholders_search", _PARAMS, "json"),
    ("shareholders", "observation-history"): ("shareholder_observation_history", _PARAMS, "json"),
    ("portfolios", "investors"): ("portfolio_investors", _PARAMS, "json"),
    ("screener", "saved-filters"): ("saved_filters_list", _NO_PARAMS, "json"),
    ("watchlists", "default"): ("watchlist_get", _NO_PARAMS, "json"),
    ("admin", "overview"): ("admin_overview", _NO_PARAMS, "json"),
    ("admin", "manifests"): ("admin_manifests", _PARAMS, "json"),
    ("admin", "errors"): ("admin_errors", _PARAMS, "json"),
    ("admin", "identity", "queue"): ("admin_identity_queue", _PARAMS, "json"),
}
_POST_ROUTES = {
    ("screener", "query"): ("screener_query", _BODY, "json"),
    ("screener", "export"): ("screener_export", _BODY, "xlsx"),
    ("screener", "saved-filters"): ("saved_filters_create", _BODY, "json"),
    ("watchlists", "default", "symbols"): ("watchlist_add", _BODY, "json"),
}
_POST_NOT_WIRED = {
    ("admin", "ingestion", "trigger"): _TRIGGER_NOT_WIRED_DETAIL,
    ("admin", "identity", "resolve"): _RESOLVE_NOT_WIRED_DETAIL,
}
# GET /stocks/{symbol}/{section}: section -> (API method name, whether it also receives params).
_STOCK_SECTIONS = {
    "shareholders": ("stock_shareholders", True),
    "ownership-series": ("stock_ownership_series", True),
    "corporate-actions": ("stock_corporate_actions", False),
    "data-quality": ("stock_data_quality", False),
    "prices": ("stock_prices", False),
}


def _enforce_public_read_only(method, path, rest):
    # Production market deployments are public read-only APIs. Sidecar
    # write endpoints and operational admin routes must never be reachable
    # through the unauthenticated public server.
    if _public_read_only() and not _allow_public_read(method, rest):
        if rest and rest[0] == "admin":
            raise ApiError(404, "مسیر API یافت نشد: %s %s" % (method, path))
        raise ApiError(403, _PUBLIC_READ_ONLY_DETAIL)


def _is_market_data_route(method, rest):
    return (
        method == "GET"
        and (
            rest in (["stocks", "search"], ["market", "instruments"])
            or (len(rest) == 3 and rest[:2] == ["market", "instruments"])
            or (len(rest) == 3 and rest[0] == "stocks" and rest[2] == "prices")
        )
    )


def _is_ownership_route(method, rest):
    return (
        method == "GET"
        and (
            rest in (
                ["shareholders", "search"],
                ["shareholders", "observation-history"],
            )
            or (
                len(rest) == 3
                and rest[0] == "stocks"
                and rest[2] in {"shareholders", "ownership-series"}
            )
        )
    )


def _is_portfolio_route(method, rest):
    return (
        method == "GET"
        and (
            rest == ["portfolios", "investors"]
            or (len(rest) == 2 and rest[0] == "portfolios")
            or (len(rest) == 3 and rest[0] == "portfolios" and rest[2] == "history")
        )
    )


def _is_screener_route(method, rest):
    return method == "POST" and rest in (["screener", "query"], ["screener", "export"])


def _consult_gateways(method, rest, path, params, body):
    """Ask the compatibility gateway clients, in a fixed order, to answer first.

    Deployments may route these requests through Caddy directly, while local/API-gateway
    deployments can use these clients. A client answers by returning something other than
    None; the clients are looked up by module attribute on every call (tests patch them).
    """
    if _is_market_data_route(method, rest):
        proxied = proxy_market_data_request(path, params)
        if proxied is not None:
            return proxied
    if _is_ownership_route(method, rest):
        proxied = proxy_ownership_request(path, params)
        if proxied is not None:
            return proxied
    if _is_portfolio_route(method, rest):
        proxied = proxy_portfolio_request(path, params)
        if proxied is not None:
            return proxied
    if _is_screener_route(method, rest):
        proxied = proxy_screener_request(path, body)
        if proxied is not None:
            return proxied
    return None


def _invoke(api, route, params, body):
    name, argument, kind = route
    handler = getattr(api, name)
    if argument == _PARAMS:
        return handler(params), 200, kind
    if argument == _BODY:
        return handler(body), 200, kind
    return handler(), 200, kind


def _route_get(api, rest, params):
    route = _GET_ROUTES.get(tuple(rest))
    if route is not None:
        return _invoke(api, route, params, None)
    if rest and rest[0] == "stocks":
        if len(rest) == 2:
            return api.stock_detail(rest[1]), 200, "json"
        if len(rest) == 3 and rest[2] in _STOCK_SECTIONS:
            name, with_params = _STOCK_SECTIONS[rest[2]]
            handler = getattr(api, name)
            return (handler(rest[1], params) if with_params else handler(rest[1])), 200, "json"
    if rest and rest[0] == "portfolios":
        if len(rest) == 3 and rest[2] == "history":
            return api.portfolio_history(rest[1], params), 200, "json"
        if len(rest) == 2:
            return api.portfolio_detail(rest[1], params), 200, "json"
    return _NO_ROUTE


def _route_post(api, rest, body):
    route = _POST_ROUTES.get(tuple(rest))
    if route is not None:
        return _invoke(api, route, None, body)
    detail = _POST_NOT_WIRED.get(tuple(rest))
    if detail is not None:
        raise ApiError(501, detail)
    return _NO_ROUTE


def _route_delete(api, rest):
    if len(rest) == 4 and rest[:3] == ["watchlists", "default", "symbols"]:
        return api.watchlist_remove(rest[3]), 200, "json"
    return _NO_ROUTE


def dispatch_api(api, method, path, params, body):
    """Dispatch one already-parsed /api/v1 request to the matching API method.

    The caller is responsible for URL decoding, query parsing, body validation,
    HTTP response serialization, and converting ApiError into an HTTP response.
    """
    seg = [s for s in path.split("/") if s]
    # seg: ['api','v1', ...]
    rest = seg[2:]
    _enforce_public_read_only(method, path, rest)

    proxied = _consult_gateways(method, rest, path, params, body)
    if proxied is not None:
        return proxied

    if method == "GET":
        result = _route_get(api, rest, params)
    elif method == "POST":
        result = _route_post(api, rest, body)
    elif method == "DELETE":
        result = _route_delete(api, rest)
    else:
        result = _NO_ROUTE
    if result is _NO_ROUTE:
        raise ApiError(404, "مسیر API یافت نشد: %s %s" % (method, path))
    return result
