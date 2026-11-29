"""Step 8.3 characterization tests for four legacy-only Market API routes.

Routes pinned (no microservice owns them yet; see docs/architecture/MARKET_API_ROUTE_INVENTORY.md):
  GET /api/v1/stocks/{symbol}/corporate-actions
  GET /api/v1/stocks/{symbol}/data-quality
  GET /api/v1/admin/errors
  GET /api/v1/admin/identity/queue

These tests record CURRENT behaviour so later moves of this logic (steps 8.4-8.8) can be proven
output-identical. They intentionally do not change or endorse the behaviour: where it looks odd
(e.g. NULL dates become ""), the test says so and pins it anyway.

Fixture caveat: the source ("live") pipeline database is owned by an external pipeline and its DDL is
not in this repository. The fixture creates only the columns these queries read. Behaviour against the
real database's column types / extra columns is therefore NOT proven here.

Expected Jalali dates were verified independently of the implementation:
2024-01-10 = 1402-10-20, 2024-01-15 = 1402-10-25, 2026-03-21 = 1405-01-01 (Nowruz),
2026-11-18 = 1405-08-27, 2025-03-21 = 1404-01-01.
"""
from __future__ import annotations

import sqlite3

import pytest

import server
from server import ApiError, SiteApi
from site_api.dispatch import dispatch_api

# Persian letters with Arabic look-alikes: the DB may store either form (see _resolve_symbol_row).
KAYAN_ARABIC = "\u0643\u064a\u0627\u0646"   # Arabic kaf + Arabic yeh
KAYAN_PERSIAN = "\u06a9\u06cc\u0627\u0646"  # Persian keheh + Farsi yeh

LIVE_DDL = """
CREATE TABLE corporate_actions (
    ins_code TEXT, date TEXT, jalali_date TEXT, effective_date TEXT, action_type TEXT,
    old_total_shares INTEGER, new_total_shares INTEGER, ratio REAL, verification_status TEXT);
CREATE TABLE data_gaps (ins_code TEXT, endpoint TEXT, date_from TEXT, date_to TEXT, reason TEXT);
CREATE TABLE reconciliation_items (ins_code TEXT, category TEXT, description TEXT, date TEXT);
CREATE TABLE validation_issues (
    id INTEGER PRIMARY KEY, ins_code TEXT, symbol TEXT, code TEXT, message TEXT);
CREATE TABLE identity_link_candidates (
    ins_code TEXT, scheme_a TEXT, id_a TEXT, scheme_b TEXT, id_b TEXT, evidence TEXT, status TEXT);
"""


class Db:
    """Disposable source + sidecar SQLite files wired into a real SiteApi."""

    def __init__(self, tmp_path):
        self.source = tmp_path / "source.sqlite"
        self.sidecar = tmp_path / "sidecar.sqlite"
        side = sqlite3.connect(self.sidecar)
        side.executescript(server.SIDECAR_SCHEMA)
        side.executemany(
            "INSERT INTO site_watch (ins_code, symbol, company_name, market) VALUES (?,?,?,?)",
            [("1001", "فولاد", "فولاد مبارکه", "TSE"),
             ("1002", "شبندر", "پتروشیمی شازند", "TSE"),
             ("1003", KAYAN_ARABIC, "کیان", "IFB")])
        side.commit()
        side.close()
        live = sqlite3.connect(self.source)
        live.executescript(LIVE_DDL)
        live.commit()
        live.close()
        self.api = SiteApi(str(self.source), str(self.sidecar), "", "")

    def insert(self, table, rows):
        live = sqlite3.connect(self.source)
        marks = ",".join("?" * len(rows[0]))
        live.executemany("INSERT INTO %s VALUES (%s)" % (table, marks), rows)
        live.commit()
        live.close()

    def get(self, path, params=None):
        return dispatch_api(self.api, "GET", "/api/v1" + path, params or {}, {})


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    for name in ("MARKET_PUBLIC_READ_ONLY", "MARKET_DATA_SERVICE_URL", "OWNERSHIP_SERVICE_URL",
                 "PORTFOLIO_SERVICE_URL", "SCREENER_SERVICE_URL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def db(tmp_path):
    return Db(tmp_path)


# --------------------------------------------------------------------------------------------
# corporate-actions
# --------------------------------------------------------------------------------------------
def test_corporate_actions_exact_output_sorted_ascending_with_ratio_rules(db):
    db.insert("corporate_actions", [
        # inserted out of order on purpose: output must be ordered by date ASC
        ("1001", "20261118", "14050827", None, "bonus", 0, 500, None, "pending"),
        ("1001", "20240110", "1402/10/20", "20240115", "capital_increase", 1000, 1500, None, "verified"),
        ("1001", "20260321", None, None, "split", 100, 200, 2.0, "verified"),
        ("1002", "20240101", None, None, "capital_increase", 10, 20, None, "verified"),  # other symbol
    ])

    payload, status, kind = db.get("/stocks/فولاد/corporate-actions")

    assert (status, kind) == (200, "json")
    assert payload == {"corporate_actions": [
        {   # ratio is derived (new/old) when the stored ratio is NULL
            "event_date_gregorian": "2024-01-10", "event_date_jalali": "1402-10-20",
            "effective_date_jalali": "1402-10-25", "action_type": "capital_increase",
            "old_total_shares": 1000, "new_total_shares": 1500,
            "capital_increase_ratio": 1.5, "share_ratio_new_over_old": 1.5,
            "verification_status": "verified"},
        {   # NULL jalali_date falls back to converting the Gregorian date; stored ratio wins
            "event_date_gregorian": "2026-03-21", "event_date_jalali": "1405-01-01",
            "effective_date_jalali": None, "action_type": "split",
            "old_total_shares": 100, "new_total_shares": 200,
            "capital_increase_ratio": 2.0, "share_ratio_new_over_old": 2.0,
            "verification_status": "verified"},
        {   # old_total_shares == 0 must not divide: ratio stays NULL
            "event_date_gregorian": "2026-11-18", "event_date_jalali": "1405-08-27",
            "effective_date_jalali": None, "action_type": "bonus",
            "old_total_shares": 0, "new_total_shares": 500,
            "capital_increase_ratio": None, "share_ratio_new_over_old": None,
            "verification_status": "pending"},
    ]}


def test_corporate_actions_empty_for_symbol_without_events(db):
    db.insert("corporate_actions", [("1002", "20240101", None, None, "split", 1, 2, None, "verified")])
    assert db.get("/stocks/فولاد/corporate-actions") == ({"corporate_actions": []}, 200, "json")


def test_corporate_actions_unknown_symbol_is_404_with_symbol_in_detail(db):
    with pytest.raises(ApiError) as caught:
        db.get("/stocks/ناموجود/corporate-actions")
    assert caught.value.status == 404
    assert caught.value.detail == "نماد یافت نشد: ناموجود"


def test_corporate_actions_symbol_lookup_normalises_arabic_and_persian_letters(db):
    db.insert("corporate_actions", [("1003", "20240110", None, None, "split", 1, 2, None, "verified")])
    for spelling in (KAYAN_ARABIC, KAYAN_PERSIAN):  # DB stores the Arabic form
        payload, status, _ = db.get("/stocks/%s/corporate-actions" % spelling)
        assert status == 200
        assert [a["action_type"] for a in payload["corporate_actions"]] == ["split"]


# --------------------------------------------------------------------------------------------
# data-quality
# --------------------------------------------------------------------------------------------
def test_data_quality_exact_output_gaps_ascending_and_field_fallback(db):
    db.insert("data_gaps", [
        ("1001", "prices", "20261110", "20261112", "no response"),
        ("1001", None, "20240101", "20240103", "provider outage"),   # NULL endpoint -> "holdings"
        ("1001", "", "20250101", "20250102", "empty endpoint"),      # '' is falsy -> "holdings"
        ("1002", "prices", "20240101", "20240102", "other symbol"),
    ])
    db.insert("reconciliation_items", [
        ("1001", "mismatch", "older item", "20240105"),
        ("1001", "missing", "newer item", "20261118"),
        ("1002", "mismatch", "other symbol", "20260101"),
    ])

    payload, status, kind = db.get("/stocks/فولاد/data-quality")

    assert (status, kind) == (200, "json")
    assert payload == {
        "data_gaps": [
            {"field": "holdings", "date_from": "1402-10-11", "date_to": "1402-10-13",
             "reason": "provider outage"},
            {"field": "holdings", "date_from": "1403-10-12", "date_to": "1403-10-13",
             "reason": "empty endpoint"},
            {"field": "prices", "date_from": "1405-08-19", "date_to": "1405-08-21",
             "reason": "no response"},
        ],
        # reconciliation is newest first
        "reconciliation": [
            {"category": "missing", "description": "newer item", "date_jalali": "1405-08-27"},
            {"category": "mismatch", "description": "older item", "date_jalali": "1402-10-15"},
        ],
    }


def test_data_quality_reconciliation_is_capped_at_30_newest(db):
    # 35 distinct days in Jan-Feb 2025 (YYYYMMDD sorts chronologically as text)
    days = ["202501%02d" % d for d in range(1, 32)] + ["202502%02d" % d for d in range(1, 5)]
    db.insert("reconciliation_items", [("1001", "c", "item-" + d, d) for d in days])

    rows = db.get("/stocks/فولاد/data-quality")[0]["reconciliation"]

    assert len(rows) == 30
    assert rows[0]["description"] == "item-20250204"      # newest first
    assert rows[-1]["description"] == "item-20250106"     # 30th newest; 5 oldest dropped
    assert "item-20250101" not in {r["description"] for r in rows}


def test_data_quality_null_dates_become_empty_strings_not_null(db):
    # Pinned as-is: gregorian_yyyymmdd_to_jalali(None) returns "" rather than None.
    db.insert("data_gaps", [("1001", "prices", None, None, "undated")])
    db.insert("reconciliation_items", [("1001", "c", "undated", None)])

    payload = db.get("/stocks/فولاد/data-quality")[0]

    assert payload["data_gaps"] == [{"field": "prices", "date_from": "", "date_to": "", "reason": "undated"}]
    assert payload["reconciliation"] == [{"category": "c", "description": "undated", "date_jalali": ""}]


def test_data_quality_empty_and_unknown_symbol(db):
    assert db.get("/stocks/فولاد/data-quality") == ({"data_gaps": [], "reconciliation": []}, 200, "json")
    with pytest.raises(ApiError) as caught:
        db.get("/stocks/ناموجود/data-quality")
    assert (caught.value.status, caught.value.detail) == (404, "نماد یافت نشد: ناموجود")


# --------------------------------------------------------------------------------------------
# admin/errors
# --------------------------------------------------------------------------------------------
def test_admin_errors_exact_output_newest_first_and_file_name_rules(db):
    db.insert("validation_issues", [
        (1, "1001", "فولاد", "BAD_HEADER", "ستون ناقص"),
        (2, "1002", None, "EMPTY_SHEET", "برگه خالی"),      # NULL symbol -> file_name None
        (3, "1003", "", "DUP_ROW", "ردیف تکراری"),          # '' symbol -> file_name None
    ])

    payload, status, kind = db.get("/admin/errors")

    assert (status, kind) == (200, "json")
    assert payload == {"errors": [
        {"id": 3, "file_name": None, "sheet_name": "DUP_ROW", "row_number": None,
         "error_message": "ردیف تکراری"},
        {"id": 2, "file_name": None, "sheet_name": "EMPTY_SHEET", "row_number": None,
         "error_message": "برگه خالی"},
        {"id": 1, "file_name": "فولاد_1001.xlsx", "sheet_name": "BAD_HEADER", "row_number": None,
         "error_message": "ستون ناقص"},
    ]}


def test_admin_errors_empty_table(db):
    assert db.get("/admin/errors") == ({"errors": []}, 200, "json")


@pytest.mark.parametrize("raw_limit,expected_count", [
    (None, 30),        # default
    ("2", 2),
    ("0", 1),          # clamped up to 1
    ("-5", 1),
    ("999", 200),      # clamped down to 200
    ("abc", 30),       # unparsable -> default
    ("", 30),
])
def test_admin_errors_limit_is_coerced_and_clamped(db, raw_limit, expected_count):
    db.insert("validation_issues", [(i, "1001", "فولاد", "C", "m%d" % i) for i in range(1, 206)])
    params = {} if raw_limit is None else {"limit": [raw_limit]}

    errors = db.get("/admin/errors", params)[0]["errors"]

    assert len(errors) == expected_count
    assert [e["id"] for e in errors] == list(range(205, 205 - expected_count, -1))


# --------------------------------------------------------------------------------------------
# admin/identity/queue
# --------------------------------------------------------------------------------------------
def test_identity_queue_includes_only_unresolved_and_review_ordered_by_ins_code(db):
    db.insert("identity_link_candidates", [
        ("2003", "isin", "IR3", "cisin", "C3", "name match", "review"),
        ("2001", "isin", "IR1", "cisin", "C1", "same shares", "unresolved"),
        ("2002", "isin", "IR2", "cisin", "C2", "approved", "verified"),
        ("2004", "isin", "IR4", "cisin", "C4", "inferred link", "inferred"),
        ("2005", "isin", "IR5", "cisin", "C5", "rejected link", "rejected"),
    ])

    payload, status, kind = db.get("/admin/identity/queue")

    assert (status, kind) == (200, "json")
    assert payload == {"queue": [
        {"ins_code": "2001", "scheme_a": "isin", "id_a": "IR1", "scheme_b": "cisin", "id_b": "C1",
         "evidence": "same shares", "status": "unresolved"},
        {"ins_code": "2003", "scheme_a": "isin", "id_a": "IR3", "scheme_b": "cisin", "id_b": "C3",
         "evidence": "name match", "status": "review"},
    ]}


def test_identity_queue_empty_and_limit_clamping(db):
    assert db.get("/admin/identity/queue") == ({"queue": []}, 200, "json")
    db.insert("identity_link_candidates",
              [("%04d" % i, "a", "x", "b", "y", "e", "review") for i in range(1, 251)])
    assert len(db.get("/admin/identity/queue")[0]["queue"]) == 30
    assert len(db.get("/admin/identity/queue", {"limit": ["999"]})[0]["queue"]) == 200
    assert len(db.get("/admin/identity/queue", {"limit": ["0"]})[0]["queue"]) == 1
    assert [r["ins_code"] for r in db.get("/admin/identity/queue", {"limit": ["3"]})[0]["queue"]] \
        == ["0001", "0002", "0003"]


# --------------------------------------------------------------------------------------------
# dispatcher gating in public read-only mode (how production runs market-api)
# --------------------------------------------------------------------------------------------
def test_public_read_only_mode_keeps_stock_reads_but_hides_admin_routes(db, monkeypatch):
    db.insert("corporate_actions", [("1001", "20240110", None, None, "split", 1, 2, None, "verified")])
    db.insert("validation_issues", [(1, "1001", "فولاد", "C", "m")])
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "true")

    assert db.get("/stocks/فولاد/corporate-actions")[1] == 200
    assert db.get("/stocks/فولاد/data-quality")[1] == 200
    for admin_path in ("/admin/errors", "/admin/identity/queue"):
        with pytest.raises(ApiError) as caught:
            db.get(admin_path)
        assert caught.value.status == 404
        assert caught.value.detail == "مسیر API یافت نشد: GET /api/v1" + admin_path


def test_sidecar_not_ready_does_not_block_these_four_routes(db):
    # None of these four handlers calls require_ready(); pinned because a future owner might add it.
    # The sidecar fixture has no 'last_refresh' meta, so require_ready() would raise 503.
    with pytest.raises(ApiError) as caught:
        db.api.require_ready(db.api.sidecar())
    assert caught.value.status == 503
    assert db.get("/admin/errors")[1] == 200
    assert db.get("/admin/identity/queue")[1] == 200
    assert db.get("/stocks/فولاد/corporate-actions")[1] == 200
    assert db.get("/stocks/فولاد/data-quality")[1] == 200
