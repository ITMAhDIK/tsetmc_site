"""Step 8.3 characterization: admin overview, admin manifests and the two 501 admin endpoints.

Access model pinned here: the Market API performs NO authentication or authorisation. The only gates
are (a) the dispatcher's public read-only mode, which hides every ``/admin/*`` route behind a 404, and
(b) the sidecar readiness check (503) used by overview. In local mode these routes answer anyone who can
reach the port - that is current behaviour, not an endorsement (see ADR-0003, which moves market
administration behind identity + ``market.admin`` + MFA in a separate private service).

Fixture limitation: the source database DDL is external to this repository (see legacy_support.py).
"""
from __future__ import annotations

import sqlite3

import pytest

from legacy_support import LegacyDb
from server import ApiError, SiteApi

NOT_READY_DETAIL = "داده‌ها هنوز آماده نیستند؛ ساخت کامل Sidecar لازم است."
TEMP_FILE_ERROR = "فایل موقت ناتمام از یک خروجی نیمه‌کاره است."
TRIGGER_501 = ("اجرای ایمپورت از پنل مدیریت وصل نشده است. "
               "پایپلاین جمع‌آوری فقط با دستور مستقیم و با تأیید جداگانه اجرا می‌شود.")
RESOLVE_501 = ("تأیید هویت از پنل مدیریت وصل نشده است؛ "
               "در حال حاضر هیچ لینک هویتی در انتظار تأیید نیست.")

WORKBOOKS = [
    "فولاد_1001.xlsx",                 # completed, symbol + ins_code
    "شبندر_1002.xlsx",                 # completed
    ".فولاد_1001.xlsx",                # leading dot -> temp -> "failed" (symbol keeps the dot)
    ".شبندر_1002.tmp-123-abc.xlsx",    # orphaned atomic-export temp file -> failed
    "instrument_classification.xlsx",  # ignored by name
    "notes.txt",                       # ignored: not .xlsx
    "random.xlsx",                     # unparsable name: counted as completed, no symbol
    "زاگرس_1003.xlsx",                 # completed; its instrument has no holdings count
    ".hidden.xlsx",                    # unparsable name starting with '.': failed, no symbol
]


@pytest.fixture(autouse=True)
def _hermetic_env(monkeypatch):
    for name in ("MARKET_PUBLIC_READ_ONLY", "MARKET_DATA_SERVICE_URL", "OWNERSHIP_SERVICE_URL",
                 "PORTFOLIO_SERVICE_URL", "SCREENER_SERVICE_URL"):
        monkeypatch.delenv(name, raising=False)


def make_db(tmp_path, names=(), *, ready=True):
    out = tmp_path / "out"
    out.mkdir()
    for name in names:
        (out / name).write_bytes(b"")
    return LegacyDb(tmp_path, ready=ready, output_dir=out)


@pytest.fixture
def populated(tmp_path):
    db = make_db(tmp_path, WORKBOOKS)
    for i, symbol in enumerate(("فولاد", "شبندر", "کیان"), start=1):
        db.add_watch("100%d" % i, symbol)
    db.set_meta(holdings_count="250", last_fetch_ts="2026-11-26T18:00:00")
    db.insert_sidecar("site_symbol_holdings", [("1001", 120), ("1002", 80)])
    return db


# ============================================================================================
# admin/overview
# ============================================================================================
def test_overview_requires_a_ready_sidecar(tmp_path):
    db = make_db(tmp_path, ready=False)
    with pytest.raises(ApiError) as caught:
        db.get("/admin/overview")
    assert (caught.value.status, caught.value.detail) == (503, NOT_READY_DETAIL)


def test_overview_exact_payload_when_everything_is_empty(tmp_path):
    db = make_db(tmp_path)
    assert db.get("/admin/overview") == ({
        "manifests_by_status": {"completed": 0, "failed": 0, "pending": 0, "processing": 0},
        "totals": {"total_discovered_files": 0, "last_successful_ingestion": None},
        "sqlite_health": {"healthy": True, "unique_symbols": 0, "holdings_records": 0},
        "latest_run": None,
        "ingestion_subprocess_running": False,
    }, 200, "json")


def test_overview_exact_payload_with_workbooks_and_metadata(populated):
    payload, status, kind = populated.get("/admin/overview")

    assert (status, kind) == (200, "json")
    assert payload == {
        # 4 completed (فولاد, شبندر, زاگرس, random) + 3 failed (.فولاد, .شبندر tmp, .hidden);
        # instrument_classification.xlsx and notes.txt are not counted. The counts differ on purpose
        # so that swapping completed/failed cannot go unnoticed.
        "manifests_by_status": {"completed": 4, "failed": 3, "pending": 0, "processing": 0},
        "totals": {"total_discovered_files": 7, "last_successful_ingestion": "2026-11-26T18:00:00"},
        "sqlite_health": {"healthy": True, "unique_symbols": 3, "holdings_records": 250},
        "latest_run": None,
        "ingestion_subprocess_running": False,
    }


def test_overview_hardcodes_health_and_process_flags(populated):
    # Pinned as-is: these fields are constants, not measurements.
    payload = populated.get("/admin/overview")[0]
    assert payload["sqlite_health"]["healthy"] is True
    assert payload["latest_run"] is None and payload["ingestion_subprocess_running"] is False
    assert payload["manifests_by_status"]["pending"] == payload["manifests_by_status"]["processing"] == 0


@pytest.mark.parametrize("raw,expected", [("0", 0), ("", 0), (None, 0), ("12", 12)])
def test_overview_holdings_count_defaults_to_zero(tmp_path, raw, expected):
    db = make_db(tmp_path)
    if raw is not None:
        db.set_meta(holdings_count=raw)
    assert db.get("/admin/overview")[0]["sqlite_health"]["holdings_records"] == expected


def test_overview_with_a_missing_output_directory_counts_no_files(tmp_path):
    db = LegacyDb(tmp_path, ready=True, output_dir=tmp_path / "does-not-exist")
    assert db.get("/admin/overview")[0]["totals"]["total_discovered_files"] == 0


def test_overview_never_touches_the_live_database(populated):
    populated.api = SiteApi(str(populated.tmp_path / "no-such-source.sqlite"), str(populated.sidecar),
                            "", str(populated.tmp_path / "out"))
    assert populated.get("/admin/overview")[1] == 200


def test_overview_in_local_mode_needs_no_credentials(populated):
    assert populated.get("/admin/overview")[1] == 200  # no auth concept exists in this layer


# ============================================================================================
# admin/manifests
# ============================================================================================
SORTED_ROWS = [
    {"file_name": ".hidden.xlsx", "symbol": None, "holdings_rows": None, "last_stage": "export",
     "status": "failed", "last_error": TEMP_FILE_ERROR},
    {"file_name": ".شبندر_1002.tmp-123-abc.xlsx", "symbol": "شبندر", "holdings_rows": 80,
     "last_stage": "export", "status": "failed", "last_error": TEMP_FILE_ERROR},
    {"file_name": ".فولاد_1001.xlsx", "symbol": ".فولاد", "holdings_rows": 120,  # dot kept in symbol
     "last_stage": "export", "status": "failed", "last_error": TEMP_FILE_ERROR},
    {"file_name": "random.xlsx", "symbol": None, "holdings_rows": None, "last_stage": "export",
     "status": "completed", "last_error": None},
    {"file_name": "زاگرس_1003.xlsx", "symbol": "زاگرس", "holdings_rows": None, "last_stage": "export",
     "status": "completed", "last_error": None},
    {"file_name": "شبندر_1002.xlsx", "symbol": "شبندر", "holdings_rows": 80, "last_stage": "export",
     "status": "completed", "last_error": None},
    {"file_name": "فولاد_1001.xlsx", "symbol": "فولاد", "holdings_rows": 120, "last_stage": "export",
     "status": "completed", "last_error": None},
]


def test_manifests_exact_rows_in_filename_order(populated):
    assert populated.get("/admin/manifests") == ({"rows": SORTED_ROWS}, 200, "json")


def test_manifests_do_not_require_sidecar_readiness(tmp_path):
    db = make_db(tmp_path, ["فولاد_1001.xlsx"], ready=False)
    assert db.get("/admin/manifests")[0]["rows"][0]["file_name"] == "فولاد_1001.xlsx"


def test_manifests_holdings_rows_is_null_when_the_instrument_is_unknown(tmp_path):
    db = make_db(tmp_path, ["ناشناس_9999.xlsx"])
    assert db.get("/admin/manifests")[0]["rows"][0]["holdings_rows"] is None


@pytest.mark.parametrize("status,names", [
    ("completed", ["random.xlsx", "زاگرس_1003.xlsx", "شبندر_1002.xlsx", "فولاد_1001.xlsx"]),
    ("failed", [".hidden.xlsx", ".شبندر_1002.tmp-123-abc.xlsx", ".فولاد_1001.xlsx"]),
    ("ALL", [r["file_name"] for r in SORTED_ROWS]),
    ("pending", []), ("processing", []),            # statuses the overview advertises, never produced
    ("FAILED", []), ("all", []), ("bogus", []),     # status is case-sensitive; unknown values match nothing
])
def test_manifests_status_filter(populated, status, names):
    rows = populated.get("/admin/manifests", {"status": [status]})[0]["rows"]
    assert [r["file_name"] for r in rows] == names


@pytest.mark.parametrize("q,names", [
    ("random", ["random.xlsx"]),
    (" random ", ["random.xlsx"]),                 # q is stripped
    ("RANDOM", []),                                # case-sensitive
    ("1002", [".شبندر_1002.tmp-123-abc.xlsx", "شبندر_1002.xlsx"]),
    ("فولاد", [".فولاد_1001.xlsx", "فولاد_1001.xlsx"]),
    ("nothing-matches", []),
    ("", [r["file_name"] for r in SORTED_ROWS]),
])
def test_manifests_text_filter_on_file_name_or_symbol(populated, q, names):
    rows = populated.get("/admin/manifests", {"q": [q]})[0]["rows"]
    assert [r["file_name"] for r in rows] == names


def test_manifests_status_and_text_filters_combine(populated):
    rows = populated.get("/admin/manifests", {"status": ["completed"], "q": ["فولاد"]})[0]["rows"]
    assert [r["file_name"] for r in rows] == ["فولاد_1001.xlsx"]


@pytest.mark.parametrize("limit,count", [(None, 50), ("2", 2), ("0", 1), ("-3", 1), ("999", 200),
                                         ("abc", 50), ("", 50)])
def test_manifests_limit_is_coerced_and_clamped(tmp_path, limit, count):
    db = make_db(tmp_path, ["f%03d_%d.xlsx" % (i, i) for i in range(205)])
    params = {} if limit is None else {"limit": [limit]}
    rows = db.get("/admin/manifests", params)[0]["rows"]
    assert len(rows) == count
    assert rows[0]["file_name"] == "f000_0.xlsx"  # always the first names in sorted order


def test_manifests_with_empty_or_missing_output_directory(tmp_path):
    assert make_db(tmp_path).get("/admin/manifests") == ({"rows": []}, 200, "json")
    other = tmp_path / "other"
    other.mkdir()
    missing = LegacyDb(other, ready=True, output_dir=tmp_path / "nope")
    assert missing.get("/admin/manifests") == ({"rows": []}, 200, "json")


# ============================================================================================
# public read-only mode: every admin route is hidden behind 404 (not 403)
# ============================================================================================
@pytest.mark.parametrize("method,path", [
    ("GET", "/admin/overview"), ("GET", "/admin/manifests"),
    ("POST", "/admin/ingestion/trigger"), ("POST", "/admin/identity/resolve"),
])
def test_public_read_only_mode_hides_admin_routes_with_404(populated, monkeypatch, method, path):
    monkeypatch.setenv("MARKET_PUBLIC_READ_ONLY", "true")
    with pytest.raises(ApiError) as caught:
        populated.call(method, path, body={})
    assert (caught.value.status, caught.value.detail) == (
        404, "مسیر API یافت نشد: %s /api/v1%s" % (method, path))


# ============================================================================================
# the two 501 endpoints: current behaviour is "not wired"; nothing may be implemented or changed here
# ============================================================================================
@pytest.mark.parametrize("path,detail", [
    ("/admin/ingestion/trigger", TRIGGER_501),
    ("/admin/identity/resolve", RESOLVE_501),
])
@pytest.mark.parametrize("body", [
    {}, {"symbol": "فولاد", "ins_code": "1001", "decision": "approve"}, {"force": True}, {"x": "y" * 5000},
])
def test_not_wired_endpoints_return_501_with_exact_text_for_any_body(populated, path, detail, body):
    with pytest.raises(ApiError) as caught:
        populated.call("POST", path, body=body)
    assert (caught.value.status, caught.value.detail) == (501, detail)


@pytest.mark.parametrize("path", ["/admin/ingestion/trigger", "/admin/identity/resolve"])
def test_not_wired_endpoints_have_no_side_effects(populated, path):
    populated.api.live().close()  # materialise any lazily created files before measuring
    before = populated.fingerprint()
    with pytest.raises(ApiError):
        populated.call("POST", path, body={"ins_code": "1001", "action": "resolve"})
    assert populated.fingerprint() == before


def test_resolve_says_nothing_is_pending_even_when_the_queue_has_candidates(tmp_path):
    # Pinned as-is: the message is a constant and does not consult the review queue.
    db = make_db(tmp_path)
    live = sqlite3.connect(db.source)
    live.executescript("""CREATE TABLE identity_link_candidates (ins_code TEXT, scheme_a TEXT, id_a TEXT,
        scheme_b TEXT, id_b TEXT, evidence TEXT, status TEXT);
        INSERT INTO identity_link_candidates VALUES ('2001','isin','IR1','cisin','C1','e','review');""")
    live.commit()
    live.close()
    assert len(db.get("/admin/identity/queue")[0]["queue"]) == 1
    with pytest.raises(ApiError) as caught:
        db.call("POST", "/admin/identity/resolve", body={"ins_code": "2001"})
    assert caught.value.detail == RESOLVE_501
    assert "هیچ لینک هویتی در انتظار تأیید نیست" in caught.value.detail


@pytest.mark.parametrize("method,path", [
    ("GET", "/admin/ingestion/trigger"), ("GET", "/admin/identity/resolve"),
    ("PUT", "/admin/ingestion/trigger"), ("DELETE", "/admin/identity/resolve"),
])
def test_wrong_method_on_the_501_paths_is_a_plain_404(populated, method, path):
    with pytest.raises(ApiError) as caught:
        populated.call(method, path, body={})
    assert (caught.value.status, caught.value.detail) == (
        404, "مسیر API یافت نشد: %s /api/v1%s" % (method, path))
