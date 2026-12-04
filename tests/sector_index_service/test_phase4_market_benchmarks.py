from __future__ import annotations

import pytest

from tools import fetch_tsetmc_industry_classification as fetcher
from tools import run_sector_index_phase4_validation as runner


def _member_history():
    return [
        {"insCode": "LARGE", "dEven": 20260101, "pClosing": 100},
        {"insCode": "SMALL", "dEven": 20260101, "pClosing": 100},
        {"insCode": "LARGE", "dEven": 20260102, "pClosing": 110},
        {"insCode": "SMALL", "dEven": 20260102, "pClosing": 100},
    ]


def _market_data(*, include_free_float=True):
    details = {
        "LARGE": {"shares_outstanding": 10000, "free_float_pct": 90 if include_free_float else None},
        "SMALL": {"shares_outstanding": 1000, "free_float_pct": 100 if include_free_float else None},
    }
    members = {
        "tedpix": [{"insCode": "LARGE"}, {"insCode": "SMALL"}],
        "equal_weight": [{"insCode": "LARGE"}, {"insCode": "SMALL"}],
    }
    histories = {
        "tedpix": _member_history(),
        "equal_weight": _member_history(),
    }
    official = {
        "tedpix": {
            "index_code": "32097828799138957",
            "observation_count": 2,
            "series": [
                {"date": "2026-01-01", "close": 1000},
                {"date": "2026-01-02", "close": 1090},
            ],
        },
        "equal_weight": {
            "index_code": "67130298613737946",
            "observation_count": 2,
            "series": [
                {"date": "2026-01-01", "close": 1000},
                {"date": "2026-01-02", "close": 1050},
            ],
        },
    }
    return {
        "official_market_index_members": members,
        "related_market_index_thirty_day_history": histories,
        "official_market_index_histories": official,
        "official_member_instrument_details": details,
    }


def test_market_benchmarks_use_official_member_endpoint_and_known_index_codes(monkeypatch):
    calls = []

    def fake_fetch(item, timeout):
        calls.append((item["sector_code"], item["index_code"], timeout))
        return {
            **item,
            "members": [{"insCode": f"{item['sector_code']}-A"}],
            "member_count": 1,
            "member_history": [{"insCode": f"{item['sector_code']}-A"}],
            "member_history_count": 1,
            "index_history": [],
            "index_history_count": 0,
        }

    monkeypatch.setattr(fetcher, "fetch_index_company_payload", fake_fetch)
    result = fetcher.fetch_market_index_memberships(4.5)

    assert calls == [
        ("tedpix", fetcher.MAIN_INDEX_CODE, 4.5),
        ("equal_weight", fetcher.EQUAL_WEIGHT_INDEX_CODE, 4.5),
    ]
    assert result["tedpix"]["membership_status"] == "ok"
    assert result["equal_weight"]["membership_status"] == "ok"
    assert result["tedpix"]["members"] == [{"insCode": "tedpix-A"}]


def test_phase4_compares_tedpix_against_issued_share_and_free_float_candidates():
    result = runner._compare_official_market_indices(_market_data())
    by_key = {row["index_key"]: row for row in result}

    assert set(by_key) == {
        "tedpix_issued_shares", "tedpix_free_float_candidate", "equal_weight"
    }
    issued = by_key["tedpix_issued_shares"]
    free_float = by_key["tedpix_free_float_candidate"]
    equal = by_key["equal_weight"]

    assert issued["comparison_status"] == "diagnostic_compared_fixed_current_membership"
    assert issued["weighting_basis"] == "static_shares_market_value"
    assert issued["daily_return_mae"] == pytest.approx(0.00090909090909091)
    assert free_float["comparison_status"] == "diagnostic_compared_fixed_current_membership"
    assert free_float["weighting_basis"] == "static_free_float_adjusted_market_value"
    assert free_float["daily_return_mae"] == pytest.approx(0.0)
    assert equal["comparison_status"] == "diagnostic_compared_fixed_current_membership"
    assert equal["weighting_basis"] == "static_weights"
    assert equal["daily_return_mae"] == pytest.approx(0.0)
    assert issued["methodology_alignment"]["status"] == "unverified"
    assert free_float["methodology_alignment"]["status"] == "unverified"
    assert equal["methodology_alignment"]["status"] == "unverified"
    assert "base_date" in issued["methodology_alignment"]["calculated_missing_fields"]


def test_phase4_issued_share_tedpix_candidate_does_not_require_free_float_data():
    result = runner._compare_official_market_indices(_market_data(include_free_float=False))
    by_key = {row["index_key"]: row for row in result}

    assert by_key["tedpix_issued_shares"]["comparison_status"] == "diagnostic_compared_fixed_current_membership"
    assert by_key["tedpix_issued_shares"]["weighting_basis"] == "static_shares_market_value"
    assert by_key["tedpix_free_float_candidate"]["comparison_status"] == "insufficient_data"
    assert by_key["tedpix_free_float_candidate"]["weighting_status"] == "not_available"
    assert "free-float market value unavailable" in by_key["tedpix_free_float_candidate"]["reason"]
    assert by_key["equal_weight"]["comparison_status"] == "diagnostic_compared_fixed_current_membership"


def test_phase4_does_not_substitute_total_shares_when_tedpix_free_float_is_missing():
    result = runner._compare_official_market_indices(_market_data(include_free_float=False))
    by_key = {row["index_key"]: row for row in result}

    assert by_key["tedpix"]["comparison_status"] == "insufficient_data"
    assert by_key["tedpix"]["weighting_status"] == "not_available"
    assert "free-float market value unavailable" in by_key["tedpix"]["reason"]
    assert by_key["equal_weight"]["comparison_status"] == "diagnostic_compared_fixed_current_membership"
