"""Step 8.3 characterization: saved-filters and watchlists (legacy-only routes).

IMPORTANT - what these tests prove and do NOT prove about "user ownership":
Today both features are GLOBAL site state held in the sidecar SQLite: no handler receives a user,
neither table has a ``user_id``, and the Market API has no authentication at all (see
docs/architecture/DATA_OWNERSHIP.md and ADR-0003). There is therefore no per-user ownership or user
isolation to test. These tests pin the real behaviour - one shared namespace for everyone - so the future
migration to a user-scoped watchlist-service has to change them deliberately. The only access control
that exists in this layer is the public read-only gate of the dispatcher, which is tested here.

Fixture limitation: the source database DDL is external to this repository (see legacy_support.py).
"""
from __future__ import annotations

import inspect
import re

import pytest

from legacy_support import KAYAN_ARABIC, KAYAN_PERSIAN, LegacyDb
from server import ApiError, SiteApi

ISO_SECONDS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")
PUBLIC_READ_ONLY_DETAIL = "درگاه عمومی فقط دسترسی خواندنی به داده‌های بازار دارد."
NOT_READY_DETAIL = "داده‌ها هنوز آماده نیستند؛ ساخت کامل Sidecar لازم است."


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    for name in ("MARKET_PUBLIC_READ_ONLY", "MARKET_DATA_SERVICE_URL", "OWNERSHIP_SERVICE_URL",
                 "PORTFOLIO_SERVICE_URL", "SCREENER_SERVICE_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def db(tmp_path):
    """Sidecar NOT ready (no refresh metadata), like a freshly created sidecar."""
    return LegacyDb(tmp_path)


@pytest.fixture
def wl(tmp_path):
    """Ready sidecar with three known symbols and two companies the daily snapshots do not know."""
    db = LegacyDb(tmp_path, ready=True)
    db.add_watch("1001", "فولاد", company_name="فولاد مبارکه", disclosed_shareholder_count=5,
                 resolved_shareholder_count=4, disclosed_ownership_percent_sum=70.5,
                 resolved_ownership_percent_sum=65.0, market_value=1.5e9, latest_price=2600.0)
    db.add_watch("1002", "شبندر", company_name="پتروشیمی شازند")  # no statistics at all
    db.add_watch("1003", KAYAN_ARABIC, "IFB", company_name="کیان")
    db.insert_live("companies", [
        ("2001", "ثبات", "شرکت ثبات", "IR2001", 100),
        ("2002", "\u0643\u0627\u0631\u0627", "شرکت کارا", "IR2002", 200),  # Arabic kaf stored
    ])
    return db


# ============================================================================================
# saved-filters
# ============================================================================================
def test_saved_filter_handlers_take_no_user_argument():
    assert list(inspect.signature(SiteApi.saved_filters_list).parameters) == ["self"]
    assert list(inspect.signature(SiteApi.saved_filters_create).parameters) == ["self", "body"]


def test_saved_filters_list_is_empty_on_a_new_sidecar(db):
    assert db.get("/screener/saved-filters") == ({"filters": []}, 200, "json")


def test_saved_filter_create_and_list_exact_payloads(db):
    ast = {"op": "and", "conditions": [{"field": "market", "value": "TSE"}, {"label": "فولاد"}]}

    created = db.call("POST", "/screener/saved-filters", body={"name": "  بانک‌ها  ", "filter_ast": ast})

    assert created == ({"id": 1, "name": "بانک‌ها"}, 200, "json")  # name is stripped
    listed = db.get("/screener/saved-filters")
    assert listed == ({"filters": [{
        "id": 1, "name": "بانک‌ها",
        # a JSON *string*, not a parsed object; Persian is stored unescaped (ensure_ascii=False)
        "filter_ast_json": '{"op": "and", "conditions": [{"field": "market", "value": "TSE"}, '
                           '{"label": "فولاد"}]}',
    }]}, 200, "json")


@pytest.mark.parametrize("body", [
    {"name": "f"}, {"name": "f", "filter_ast": None}, {"name": "f", "filter_ast": {}},
    {"name": "f", "filter_ast": []}, {"name": "f", "filter_ast": 0}, {"name": "f", "filter_ast": ""},
    {"name": "f", "filter_ast": False},
])
def test_falsy_filter_ast_is_stored_as_an_empty_object(db, body):
    db.call("POST", "/screener/saved-filters", body=body)
    assert db.sidecar_rows("saved_filters")[0]["filter_ast_json"] == "{}"


@pytest.mark.parametrize("ast,stored", [([1, 2], "[1, 2]"), ("abc", '"abc"'), (5, "5")])
def test_truthy_non_object_filter_ast_is_stored_verbatim_without_validation(db, ast, stored):
    db.call("POST", "/screener/saved-filters", body={"name": "f", "filter_ast": ast})
    assert db.sidecar_rows("saved_filters")[0]["filter_ast_json"] == stored


@pytest.mark.parametrize("body", [{}, {"name": ""}, {"name": "   "}, {"name": "\t\n"}])
def test_blank_or_missing_name_is_400_and_nothing_is_stored(db, body):
    with pytest.raises(ApiError) as caught:
        db.call("POST", "/screener/saved-filters", body=body)
    assert (caught.value.status, caught.value.detail) == (400, "نام فیلتر لازم است.")
    assert db.sidecar_rows("saved_filters") == []


def test_non_string_names_are_coerced_with_str_including_none(db):
    # Pinned as-is: str(None) == "None", so a JSON null name is accepted as the text "None".
    assert db.call("POST", "/screener/saved-filters", body={"name": None})[0] == {"id": 1, "name": "None"}
    assert db.call("POST", "/screener/saved-filters", body={"name": 123})[0] == {"id": 2, "name": "123"}


def test_duplicate_names_are_allowed_and_ids_are_never_reused(db):
    first = db.call("POST", "/screener/saved-filters", body={"name": "same"})[0]
    second = db.call("POST", "/screener/saved-filters", body={"name": "same"})[0]
    assert (first["id"], second["id"]) == (1, 2)
    db._side("DELETE FROM saved_filters")  # AUTOINCREMENT keeps counting after deletes
    assert db.call("POST", "/screener/saved-filters", body={"name": "same"})[0]["id"] == 3


def test_list_is_ordered_by_id_not_by_insertion_order(db):
    db.insert_sidecar("saved_filters", [(5, "b", "{}", "2026-01-02T00:00:00"),
                                        (2, "a", "{}", "2026-01-03T00:00:00")])
    assert [f["id"] for f in db.get("/screener/saved-filters")[0]["filters"]] == [2, 5]


def test_created_at_is_local_iso_seconds(db):
    db.call("POST", "/screener/saved-filters", body={"name": "f"})
    assert ISO_SECONDS.match(db.sidecar_rows("saved_filters")[0]["created_at"])


def test_saved_filters_are_global_and_shared_between_api_instances(db):
    db.call("POST", "/screener/saved-filters", body={"name": "shared"})
    other = SiteApi(str(db.source), str(db.sidecar), "", "")  # no user/session concept exists
    assert [f["name"] for f in other.saved_filters_list()["filters"]] == ["shared"]


def test_saved_filters_do_not_require_sidecar_readiness(db):
    with pytest.raises(ApiError):
        db.api.require_ready(db.api.sidecar())  # the sidecar is genuinely not ready
    assert db.call("POST", "/screener/saved-filters", body={"name": "f"})[1] == 200
    assert db.get("/screener/saved-filters")[1] == 200


def test_public_read_only_gate_blocks_saved_filters_with_403_and_no_write(db, monkeypatch):
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "true")
    before = db.fingerprint()
    for method, body in (("GET", None), ("POST", {"name": "blocked"})):
        with pytest.raises(ApiError) as caught:
            db.call(method, "/screener/saved-filters", body=body)
        assert (caught.value.status, caught.value.detail) == (403, PUBLIC_READ_ONLY_DETAIL)
    assert db.fingerprint() == before


# ============================================================================================
# watchlists
# ============================================================================================
def test_watchlist_handlers_take_no_user_argument():
    assert list(inspect.signature(SiteApi.watchlist_get).parameters) == ["self"]
    assert list(inspect.signature(SiteApi.watchlist_add).parameters) == ["self", "body"]
    assert list(inspect.signature(SiteApi.watchlist_remove).parameters) == ["self", "symbol"]


def test_watchlist_is_empty_on_a_new_sidecar(wl):
    assert wl.get("/watchlists/default") == ({"items": []}, 200, "json")


def test_watchlist_exact_output_ordered_by_added_at_with_left_join(wl):
    wl.insert_sidecar("watchlist", [("شبندر", "2026-01-02T00:00:00"),
                                    ("فولاد", "2026-01-01T00:00:00"),
                                    ("ghost", "2026-01-03T00:00:00")])  # not in site_watch

    payload, status, kind = wl.get("/watchlists/default")

    assert (status, kind) == (200, "json")
    empty = dict.fromkeys(["company_name", "market", "disclosed_shareholder_count",
                           "resolved_shareholder_count", "disclosed_ownership_percent_sum",
                           "resolved_ownership_percent_sum", "market_value", "latest_price"])
    assert payload == {"items": [
        # added first, although "شبندر" sorts before "فولاد" alphabetically: only added_at orders
        {"symbol": "فولاد", "company_name": "فولاد مبارکه", "market": "TSE",
         "disclosed_shareholder_count": 5, "resolved_shareholder_count": 4,
         "disclosed_ownership_percent_sum": 70.5, "resolved_ownership_percent_sum": 65.0,
         "market_value": 1.5e9, "latest_price": 2600.0},
        {"symbol": "شبندر", **empty, "company_name": "پتروشیمی شازند", "market": "TSE"},
        {"symbol": "ghost", **empty},  # LEFT JOIN: the symbol stays listed, statistics are null
    ]}


def test_add_returns_ok_stores_the_canonical_symbol_and_an_iso_timestamp(wl):
    assert wl.call("POST", "/watchlists/default/symbols", body={"symbol": "  فولاد "}) == (
        {"ok": True}, 200, "json")
    rows = wl.sidecar_rows("watchlist")
    assert [r["symbol"] for r in rows] == ["فولاد"]
    assert ISO_SECONDS.match(rows[0]["added_at"])


def test_add_is_idempotent_and_keeps_the_original_timestamp(wl):
    wl.insert_sidecar("watchlist", [("فولاد", "2026-01-01T00:00:00")])
    assert wl.call("POST", "/watchlists/default/symbols", body={"symbol": "فولاد"})[0] == {"ok": True}
    assert wl.sidecar_rows("watchlist") == [{"symbol": "فولاد", "added_at": "2026-01-01T00:00:00"}]


def test_add_stores_the_database_spelling_not_the_typed_spelling(wl):
    wl.call("POST", "/watchlists/default/symbols", body={"symbol": KAYAN_PERSIAN})
    assert [r["symbol"] for r in wl.sidecar_rows("watchlist")] == [KAYAN_ARABIC]


def test_add_falls_back_to_the_companies_table_exact_then_normalised(wl):
    wl.call("POST", "/watchlists/default/symbols", body={"symbol": "ثبات"})
    wl.call("POST", "/watchlists/default/symbols", body={"symbol": "\u06a9\u0627\u0631\u0627"})  # Persian kaf
    assert [r["symbol"] for r in wl.sidecar_rows("watchlist")] == ["ثبات", "\u0643\u0627\u0631\u0627"]
    items = wl.get("/watchlists/default")[0]["items"]
    assert [i["symbol"] for i in items] == ["ثبات", "\u0643\u0627\u0631\u0627"]
    assert all(i["company_name"] is None and i["market"] is None for i in items)  # no daily snapshot


def test_add_unknown_symbol_is_404_and_stores_nothing(wl):
    with pytest.raises(ApiError) as caught:
        wl.call("POST", "/watchlists/default/symbols", body={"symbol": "ناموجود"})
    assert (caught.value.status, caught.value.detail) == (404, "نماد یافت نشد: ناموجود")
    assert wl.sidecar_rows("watchlist") == []


@pytest.mark.parametrize("body", [{}, {"symbol": ""}, {"symbol": "   "}])
def test_add_blank_or_missing_symbol_is_400(wl, body):
    with pytest.raises(ApiError) as caught:
        wl.call("POST", "/watchlists/default/symbols", body=body)
    assert (caught.value.status, caught.value.detail) == (400, "نماد لازم است.")


def test_add_json_null_symbol_is_looked_up_as_the_text_none(wl):
    # Pinned as-is: str(None) == "None".
    with pytest.raises(ApiError) as caught:
        wl.call("POST", "/watchlists/default/symbols", body={"symbol": None})
    assert (caught.value.status, caught.value.detail) == (404, "نماد یافت نشد: None")


def test_add_requires_a_ready_sidecar_and_appends_the_refresh_error(db):
    db.add_watch("1001", "فولاد")
    with pytest.raises(ApiError) as caught:
        db.call("POST", "/watchlists/default/symbols", body={"symbol": "فولاد"})
    assert (caught.value.status, caught.value.detail) == (503, NOT_READY_DETAIL)

    db.api._refresh_error = "refresh failed"
    with pytest.raises(ApiError) as caught:
        db.call("POST", "/watchlists/default/symbols", body={"symbol": "فولاد"})
    assert caught.value.detail == NOT_READY_DETAIL + " خطا: refresh failed"
    assert db.sidecar_rows("watchlist") == []


@pytest.mark.parametrize("breakage", [
    "DELETE FROM site_meta WHERE key='last_refresh'",
    "UPDATE site_meta SET value='resolved-v0' WHERE key='ownership_resolver_schema'",
    "UPDATE site_meta SET value='1' WHERE key='sidecar_version'",
    "DROP TABLE site_holder_history",
])
def test_each_readiness_condition_is_enforced_on_add(wl, breakage):
    wl._side(breakage)
    with pytest.raises(ApiError) as caught:
        wl.call("POST", "/watchlists/default/symbols", body={"symbol": "فولاد"})
    assert caught.value.status == 503


def test_remove_deletes_only_the_named_symbol(wl):
    wl.insert_sidecar("watchlist", [("فولاد", "2026-01-01T00:00:00"), ("شبندر", "2026-01-02T00:00:00")])
    assert wl.call("DELETE", "/watchlists/default/symbols/فولاد") == ({"ok": True}, 200, "json")
    assert [r["symbol"] for r in wl.sidecar_rows("watchlist")] == ["شبندر"]


def test_remove_of_an_absent_symbol_still_returns_ok(wl):
    assert wl.call("DELETE", "/watchlists/default/symbols/نداریم")[0] == {"ok": True}


def test_remove_matches_the_stored_spelling_exactly(wl):
    # Pinned as-is: unlike add, remove does no Persian/Arabic normalisation.
    wl.insert_sidecar("watchlist", [(KAYAN_ARABIC, "2026-01-01T00:00:00")])
    assert wl.call("DELETE", "/watchlists/default/symbols/" + KAYAN_PERSIAN)[0] == {"ok": True}
    assert [r["symbol"] for r in wl.sidecar_rows("watchlist")] == [KAYAN_ARABIC]


def test_get_and_remove_do_not_require_readiness(db):
    db.insert_sidecar("watchlist", [("x", "2026-01-01T00:00:00")])
    assert db.get("/watchlists/default")[0]["items"][0]["symbol"] == "x"
    assert db.call("DELETE", "/watchlists/default/symbols/x")[0] == {"ok": True}


def test_only_the_default_list_exists_and_there_is_no_reorder_route(wl):
    for method, path in (("GET", "/watchlists/mine"), ("PUT", "/watchlists/default/order"),
                         ("PUT", "/watchlists/default/symbols/فولاد")):
        with pytest.raises(ApiError) as caught:
            wl.call(method, path, body={})
        assert caught.value.status == 404
        assert caught.value.detail == "مسیر API یافت نشد: %s /api/v1%s" % (method, path)


def test_watchlist_is_global_and_shared_between_api_instances(wl):
    wl.call("POST", "/watchlists/default/symbols", body={"symbol": "فولاد"})
    other = SiteApi(str(wl.source), str(wl.sidecar), "", "")  # no user/session concept exists
    assert [i["symbol"] for i in other.watchlist_get()["items"]] == ["فولاد"]


def test_public_read_only_gate_blocks_every_watchlist_route_with_403_and_no_write(wl, monkeypatch):
    wl.insert_sidecar("watchlist", [("فولاد", "2026-01-01T00:00:00")])
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "true")
    before = wl.fingerprint()
    for method, path, body in (("GET", "/watchlists/default", None),
                               ("POST", "/watchlists/default/symbols", {"symbol": "شبندر"}),
                               ("DELETE", "/watchlists/default/symbols/فولاد", None)):
        with pytest.raises(ApiError) as caught:
            wl.call(method, path, body=body)
        assert (caught.value.status, caught.value.detail) == (403, PUBLIC_READ_ONLY_DETAIL)
    assert wl.fingerprint() == before
