import pytest
from tools import fetch_tsetmc_industry_classification as source
from tools import run_sector_index_phase4_validation as runner
from sector_index_service.validation import independent


def test_industry_code_is_trimmed_and_numeric_codes_are_zero_padded():
    assert source.normalize_sector_code(" 27 ") == "27"
    assert source.normalize_sector_code(" 1 ") == "01"
    assert source.normalize_sector_code("40") == "40"
    assert source.normalize_sector_code(None) == ""


def test_identity_mapping_uses_csecval_not_cgrvalcot(monkeypatch):
    payload = {
        "instrumentIdentity": {
            "sector": {"dEven": 0, "cSecVal": "27 ", "lSecVal": "فلزات اساسي"},
            "subSector": {"cSoSecVal": 2720, "lSoSecVal": "فلزات گرانبها"},
            "cgrValCot": "N1",
            "zTitad": 123456789,
            "baseVol": 25000,
            "kAjCapValCpsIdx": "36",
        }
    }
    def fake_fetch(url, *args, **kwargs):
        if "/Instrument/GetInstrumentInfo/" in url:
            return {"instrumentInfo": {"zTitad": 123456789, "kAjCapValCpsIdx": "36"}}
        return payload

    monkeypatch.setattr(source, "fetch_json", fake_fetch)
    code, record = source.fetch_identity(
        "35425587644337450",
        {"ins_code": "35425587644337450", "market_group_code": "N1"},
        1,
    )
    assert code == "35425587644337450"
    assert record["sector_code"] == "27"
    assert record["sector_name"] == "فلزات اساسي"
    assert record["market_group_code"] == "N1"
    assert record["sector_code"] != record["market_group_code"]
    assert record["shares_outstanding"] == 123456789.0
    assert record["base_volume"] == 25000.0
    assert record["free_float_pct"] == 36.0
    assert record["instrument_info_status"] == "ok"


def test_official_index_catalogue_maps_numeric_sector_prefix(monkeypatch):
    payload = {
        "indexB1": [
            {"insCode": "32453344048876642", "lVal30": "27-فلزات اساسي"},
            {"insCode": "32097828799138957", "lVal30": "شاخص كل"},
            {"insCode": "34408080767216529", "lVal30": "01-زراعت"},
            {"insCode": "65675836323214668", "lVal30": "استخراج نفت جزكشف11"},
        ]
    }
    monkeypatch.setattr(source, "fetch_json", lambda *args, **kwargs: payload)
    rows = source.fetch_index_catalogue(1)
    assert {row["sector_code"]: row["index_code"] for row in rows} == {
        "27": "32453344048876642",
        "01": "34408080767216529",
        "11": "65675836323214668",
    }


def test_parse_index_series_uses_close_index_level():
    rows = [
        {"dEven": 20260101, "xNivInuClMresIbs": 1000.0},
        {"dEven": 20260102, "xNivInuClMresIbs": 1012.5},
    ]
    assert source.parse_index_series(rows) == [
        {"date": "2026-01-01", "close": 1000.0},
        {"date": "2026-01-02", "close": 1012.5},
    ]


def test_index_company_payload_captures_official_members_and_member_history(monkeypatch):
    payload = {
        "indexCompany": [
            {"insCode": "35425587644337450", "lVal30": "فملی"},
        ],
        "relatedCompanyThirtyDayHistory": [
            {"insCode": "35425587644337450", "dEven": 20260101, "pClosing": 1000},
        ],
        "indexHistory": [
            {"dEven": 20260101, "xNivInuClMresIbs": 1000.0},
            {"dEven": 20260102, "xNivInuClMresIbs": 1012.5},
        ],
    }
    monkeypatch.setattr(source, "fetch_json", lambda *args, **kwargs: payload)
    code, result = source.fetch_index_company_payload(
        {"sector_code": "27", "sector_name_official": "27-فلزات اساسی", "index_code": "32453344048876642"},
        1,
    )
    assert code == "27"
    assert result["member_count"] == 1
    assert result["member_history_count"] == 1
    assert result["index_history"] == [
        {"date": "2026-01-01", "close": 1000.0},
        {"date": "2026-01-02", "close": 1012.5},
    ]
    assert result["member_history_sample"][0]["pClosing"] == 1000



def test_independent_member_index_supports_equal_and_market_cap_weighting():
    history = [
        {"insCode": "A", "dEven": 20260101, "pClosing": 100},
        {"insCode": "B", "dEven": 20260101, "pClosing": 200},
        {"insCode": "A", "dEven": 20260102, "pClosing": 110},
        {"insCode": "B", "dEven": 20260102, "pClosing": 180},
    ]
    equal = independent.calculate_member_price_index(history, ["A", "B"])
    cap = independent.calculate_member_price_index(
        history, ["A", "B"], shares_outstanding={"A": 100, "B": 100}
    )
    assert equal["weighting_basis"] == "equal_weight"
    assert equal["series"]["2026-01-02"] == 1000.0
    assert cap["weighting_basis"] == "static_shares_market_value"
    assert cap["series"]["2026-01-02"] == pytest.approx(966.6666666667)


def test_independent_member_index_uses_only_synchronous_observed_closes():
    history = [
        {"insCode": "A", "dEven": 20260101, "pClosing": 100},
        {"insCode": "B", "dEven": 20260101, "pClosing": 200},
        {"insCode": "A", "dEven": 20260102, "pClosing": 110},
        {"insCode": "A", "dEven": 20260103, "pClosing": 121},
        {"insCode": "B", "dEven": 20260103, "pClosing": 200},
    ]
    result = independent.calculate_member_price_index(history, ["A", "B"])
    assert "2026-01-02" not in result["series"]
    assert result["series"]["2026-01-03"] == pytest.approx(1105.0)
    assert result["observation_count"] == 2
    assert result["stale_member_day_count"] == 0
    assert result["observed_member_day_count"] == 2



def test_csecval_group_without_published_index_is_reported_but_does_not_block_fetch():
    assert source.classification_fetch_status(
        1.0, [], [], True,
    ) == "pass"
    assert source.classification_fetch_status(
        1.0, [], ["27"], True,
    ) == "blocked"
    assert source.classification_fetch_status(
        1.0, ["35425587644337450"], [], True,
    ) == "blocked"
    assert source.classification_fetch_status(
        1.0, [], [], True, classification_only=True,
    ) == "pass"


def test_payload_number_rejects_zero_and_non_finite_values():
    assert source.payload_number(123.0) == 123.0
    assert source.payload_number(0) is None
    assert source.payload_number(None) is None
    assert source.payload_number("NaN") is None



def test_phase4_cap_weight_uses_identity_share_counts_when_index_payload_shares_are_zero():
    payload = {
        "official_sector_members": {
            "27": [
                {"insCode": "A", "instrument": {"insCode": "A", "zTitad": 0}},
                {"insCode": "B", "instrument": {"insCode": "B", "zTitad": 0}},
            ]
        },
        "official_member_instrument_details": {
            "A": {"shares_outstanding": 100.0},
            "B": {"shares_outstanding": 300.0},
        },
        "related_company_thirty_day_history": {
            "27": [
                {"insCode": "A", "dEven": 20260101, "pClosing": 100},
                {"insCode": "B", "dEven": 20260101, "pClosing": 200},
                {"insCode": "A", "dEven": 20260102, "pClosing": 110},
                {"insCode": "B", "dEven": 20260102, "pClosing": 180},
            ]
        },
        "official_industry_index_histories": {
            "27": {
                "index_code": "IDX-27",
                "series": [
                    {"date": "2026-01-01", "close": 1000},
                    {"date": "2026-01-02", "close": 1000},
                ],
            }
        },
    }
    rows = runner._compare_official_industry_members(payload)
    assert len(rows) == 1
    assert rows[0]["cap_weight_status"] == "compared"
    assert rows[0]["cap_weighting_basis"] == "current_total_shares_from_instrument_identity"
    assert rows[0]["cap_weight_matching_sessions"] == 2


def test_phase4_cap_weight_prefers_free_float_adjusted_shares():
    history = [
        {"insCode": "A", "dEven": 20260101, "pClosing": 100},
        {"insCode": "B", "dEven": 20260101, "pClosing": 200},
        {"insCode": "A", "dEven": 20260102, "pClosing": 110},
        {"insCode": "B", "dEven": 20260102, "pClosing": 180},
    ]
    result = independent.calculate_member_price_index(
        history,
        ["A", "B"],
        shares_outstanding={"A": 100, "B": 300},
        free_float_factors={"A": 0.5, "B": 0.25},
    )
    assert result["weighting_basis"] == "static_free_float_adjusted_market_value"
    assert result["series"]["2026-01-02"] == pytest.approx(950.0)


def test_official_share_change_events_are_deduplicated_and_validated(monkeypatch):
    payload = {
        "instrumentShareChange": [
            {"dEven": 20260101, "numberOfShareOld": 100, "numberOfShareNew": 200},
            {"dEven": 20260101, "numberOfShareOld": 100, "numberOfShareNew": 200},
            {"dEven": 20260201, "numberOfShareOld": 200, "numberOfShareNew": 400},
            {"dEven": 20260202, "numberOfShareOld": 0, "numberOfShareNew": 800},
        ]
    }
    monkeypatch.setattr(source, "fetch_json", lambda *args, **kwargs: payload)
    code, result = source.fetch_share_changes("ABC", 1)
    assert code == "ABC"
    assert result["status"] == "ok"
    assert result["event_count"] == 2
    assert result["events"] == [
        {"insCode": "ABC", "dEven": 20260101, "numberOfShareOld": 100.0, "numberOfShareNew": 200.0},
        {"insCode": "ABC", "dEven": 20260201, "numberOfShareOld": 200.0, "numberOfShareNew": 400.0},
    ]


def test_reconstruct_dated_shares_from_official_share_change_events():
    member_history = [
        {"insCode": "A", "dEven": 20260101, "pClosing": 100},
        {"insCode": "A", "dEven": 20260102, "pClosing": 50},
        {"insCode": "B", "dEven": 20260101, "pClosing": 200},
        {"insCode": "B", "dEven": 20260102, "pClosing": 210},
    ]
    events = {
        "A": {
            "status": "ok",
            "events": [
                {"dEven": 20260102, "numberOfShareOld": 100, "numberOfShareNew": 200},
            ],
        },
        "B": {"status": "ok", "events": []},
    }
    rows, report = independent.reconstruct_dated_share_history(
        member_history, ["A", "B"], events, {"A": 200, "B": 300}
    )
    by_code_day = {(r["insCode"], r["dEven"]): r["zTitad"] for r in rows}
    assert by_code_day[("A", 20260101)] == 100
    assert by_code_day[("A", 20260102)] == 200
    assert by_code_day[("B", 20260101)] == 300
    assert by_code_day[("B", 20260102)] == 300
    assert report["complete"] is True
    assert report["coverage_ratio"] == 1.0


def test_reconstruct_dated_shares_rejects_event_chain_not_reconciled_to_identity():
    member_history = [{"insCode": "A", "dEven": 20260101, "pClosing": 100}]
    events = {
        "A": {
            "status": "ok",
            "events": [
                {"dEven": 20250101, "numberOfShareOld": 100, "numberOfShareNew": 200},
            ],
        }
    }
    rows, report = independent.reconstruct_dated_share_history(
        member_history, ["A"], events, {"A": 300}
    )
    assert rows == []
    assert report["complete"] is False
    assert report["rejected_members"]["A"] == (
        "latest_share_change_does_not_reconcile_to_current_identity"
    )


def test_reconstruct_dated_shares_reports_missing_current_shares_without_crashing():
    rows, report = independent.reconstruct_dated_share_history(
        [{"insCode": "A", "dEven": 20260101, "pClosing": 100}],
        ["A"],
        {"A": {"status": "ok", "events": []}},
        {},
    )
    assert rows == []
    assert report["complete"] is False
    assert report["rejected_members"]["A"] == "missing_current_shares_or_member_price_dates"
