import sqlite3

from fastapi.testclient import TestClient

from investor_relationship_service import api
from investor_relationship_service.overlap_repository import _create_projection_schema


def _create_overlap_db(path):
    conn = sqlite3.connect(path)
    try:
        _create_projection_schema(conn)
        with conn:
            conn.executemany(
                "INSERT INTO metadata(key,value) VALUES(?,?)",
                [
                    ("schema_version", "1"),
                    ("graph_type", "co_investment_overlap"),
                    ("graph_version", "1.0.0"),
                    ("built_at", "2026-03-01T00:00:00Z"),
                    ("feature_run_id", "phase2-run-test"),
                    ("score_semantics", "0-100 deterministic co-investment evidence-strength index"),
                    ("investors", "2"),
                    ("relationships", "1"),
                ],
            )
            conn.executemany(
                """
                INSERT INTO investor_nodes(
                    investor_key,id_scheme,shareholder_id,display_name,shareholder_type,
                    observed_company_count,observed_date_count,identity_confidence_mean,
                    identity_status_counts_json,sector_codes_json,relationship_count,
                    capital_tier_code,capital_tier_label_fa,capital_reference_value_rial,
                    capital_percentile_rank,capital_classification_reason
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                [
                    (
                        "share_id:1","share_id",1,"Investor One","legal",4,10,1.0,
                        '{"stable_source_share_id":4}', '["S1","S2"]', 1,
                        "tier_1_large","بزرگ",10000.0,0.9,None,
                    ),
                    (
                        "share_id:2","share_id",2,"Investor Two","individual",3,8,0.85,
                        '{"inferred_exact_match":4}', '["S1"]', 1,
                        "unknown","نامشخص",None,None,"insufficient_valid_snapshots",
                    ),
                ],
            )
            conn.execute(
                """
                INSERT INTO co_investment_edges(
                    investor_a,investor_b,score,evidence_confidence,identity_confidence,
                    common_company_count,shared_company_date_count,shared_observation_dates,
                    shared_date_coverage_ratio,overlap_start_date,overlap_end_date,
                    overlap_calendar_span_days,portfolio_company_count_a,portfolio_company_count_b,
                    weighted_company_jaccard,company_rarity_weight,expected_common_company_count,
                    chance_lift,chance_adjustment_strength,common_sector_count,
                    common_sector_codes_json,sector_jaccard,
                    verified_or_direct_identity_evidence_count,inferred_identity_evidence_count
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    "share_id:1","share_id:2",71.25,0.8,0.9,2,6,3,0.3,
                    "2026-01-01","2026-02-01",31,4,3,0.7,0.6,0.5,2.0,0.3,
                    1,'["S1"]',0.5,2,4,
                ),
            )
            conn.execute(
                """
                INSERT INTO co_investment_evidence(
                    investor_a,investor_b,company_key,family_id,instrument_codes_json,
                    sector_codes_json,shared_dates_json,shared_observations_json,shared_date_count,
                    first_shared_date,last_shared_date,company_investor_prevalence,rarity_weight
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    "share_id:1","share_id:2","instrument:A",None,
                    '["A"]','["S1"]','["2026-01-01","2026-02-01"]',
                    '[{"date":"2026-01-01","investor_a":{"identity_status":"stable_source_share_id","identity_confidence":1.0,"source_observations":[{"ins_code":"A","source_row_id":"row-a","source_id_scheme":"share_id","source_shareholder_id":1}]},"investor_b":{"identity_status":"inferred_exact_match","identity_confidence":0.85,"source_observations":[{"ins_code":"A","source_row_id":"row-b","source_id_scheme":"holder_id","source_shareholder_id":99}]}}]',
                    2,"2026-01-01","2026-02-01",12,0.6,
                ),
            )
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn.close()


def test_overlap_summary_and_details_return_edge_evidence_and_capital_tier(tmp_path, monkeypatch):
    path = tmp_path / "overlap.sqlite"
    _create_overlap_db(path)
    monkeypatch.setattr(api, "OVERLAP_DB_PATH", str(path))
    client = TestClient(api.app)

    summary = client.get("/api/v1/investor-overlap/summary")
    assert summary.status_code == 200
    assert summary.json()["graph_type"] == "co_investment_overlap"
    assert summary.json()["relationships"] == 1

    response = client.get(
        "/api/v1/investor-overlap/share_id/1?include_evidence=true"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["investor"]["capital_tier"]["code"] == "tier_1_large"
    assert payload["neighbors"][0]["investor"]["capital_tier"]["code"] == "unknown"
    relationship = payload["neighbors"][0]["relationship"]
    assert relationship["score"] == 71.25
    assert relationship["common_company_count"] == 2
    assert relationship["score_semantics"] == "co-investment evidence strength, not probability"
    assert payload["neighbors"][0]["evidence"][0]["shared_dates"] == [
        "2026-01-01", "2026-02-01"
    ]
    assert payload["neighbors"][0]["evidence"][0]["shared_observations"][0][
        "investor_b"
    ]["source_observations"][0]["source_row_id"] == "row-b"


def test_overlap_api_rejects_noncanonical_identity_schemes(tmp_path, monkeypatch):
    path = tmp_path / "overlap.sqlite"
    _create_overlap_db(path)
    monkeypatch.setattr(api, "OVERLAP_DB_PATH", str(path))
    response = TestClient(api.app).get(
        "/api/v1/investor-overlap/ondate_share_id/100"
    )
    assert response.status_code == 422


def test_overlap_api_rejects_missing_graph_without_falling_back_to_event_graph(tmp_path, monkeypatch):
    missing = tmp_path / "missing.sqlite"
    monkeypatch.setattr(api, "OVERLAP_DB_PATH", str(missing))
    response = TestClient(api.app).get("/api/v1/investor-overlap/summary")
    assert response.status_code == 503


def test_overlap_api_filters_by_score_and_can_omit_evidence(tmp_path, monkeypatch):
    path = tmp_path / "overlap.sqlite"
    _create_overlap_db(path)
    monkeypatch.setattr(api, "OVERLAP_DB_PATH", str(path))
    client = TestClient(api.app)

    filtered = client.get(
        "/api/v1/investor-overlap/share_id/1?min_score=80&include_evidence=false"
    )
    assert filtered.status_code == 200
    assert filtered.json()["neighbors"] == []

    unfiltered = client.get(
        "/api/v1/investor-overlap/share_id/1?min_score=70&include_evidence=false"
    )
    assert unfiltered.status_code == 200
    assert "evidence" not in unfiltered.json()["neighbors"][0]
