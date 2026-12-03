from tools import fetch_tsetmc_industry_classification as source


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
        }
    }
    monkeypatch.setattr(source, "fetch_json", lambda *args, **kwargs: payload)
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
    rows = source.fetch_index_catalogue()
    assert {row["sector_code"]: row["index_code"] for row in rows} == {
        "27": "32453344048876642",
        "01": "34408080767216529",
        "11": "65675836323214668",
    }


def test_official_index_history_uses_close_index_level(monkeypatch):
    payload = {
        "indexB2": [
            {"dEven": 20260101, "xNivInuClMresIbs": 1000.0},
            {"dEven": 20260102, "xNivInuClMresIbs": 1012.5},
        ]
    }
    monkeypatch.setattr(source, "fetch_json", lambda *args, **kwargs: payload)
    code, result = source.fetch_index_history(
        {"sector_code": "27", "index_code": "32453344048876642"},
        1,
    )
    assert code == "27"
    assert result["history_status"] == "ok"
    assert result["series"] == [
        {"date": "2026-01-01", "close": 1000.0},
        {"date": "2026-01-02", "close": 1012.5},
    ]



def test_related_company_mapping_uses_industry_code_from_requested_sector(monkeypatch):
    payload = {
        "relatedCompany": [
            {
                "instrument": {
                    "insCode": "35425587644337450",
                    "lVal18AFC": "فملی",
                    "sector": {"cSecVal": "27 ", "lSecVal": "فلزات اساسی"},
                }
            }
        ],
        "relatedCompanyThirtyDayHistory": [
            {"insCode": "35425587644337450", "dEven": 20260101, "pClosing": 1000}
        ],
    }
    monkeypatch.setattr(source, "fetch_json", lambda *args, **kwargs: payload)
    group_code, members, raw_members, history = source.fetch_related_company_members(
        {"sector_code": "27", "sector_name": "فلزات اساسی"},
        {"35425587644337450": {"ins_code": "35425587644337450", "market_group_code": "N1"}},
        1,
    )
    assert group_code == "27"
    assert len(members) == 1
    code, record = members[0]
    assert code == "35425587644337450"
    assert record["sector_code"] == "27"
    assert record["market_group_code"] == "N1"
    assert record["mapping_source"] == "GetRelatedCompany"
    assert raw_members[0]["insCode"] == "35425587644337450"
    assert history[0]["pClosing"] == 1000
