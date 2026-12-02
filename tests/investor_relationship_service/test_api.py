import sqlite3

from fastapi.testclient import TestClient

import investor_relationship_service.api as api


def create_database(path):
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        INSERT INTO metadata VALUES('schema_version','1');
        INSERT INTO metadata VALUES('built_at','2026-01-03T00:00:00Z');
        INSERT INTO metadata VALUES('source_refresh_marker','2026-01-03');
        INSERT INTO metadata VALUES('investors','2');
        INSERT INTO metadata VALUES('relationships','1');
        INSERT INTO metadata VALUES('events','2');
        INSERT INTO metadata VALUES('max_instrument_candidates_per_event','1000');
        INSERT INTO metadata VALUES('max_sector_candidates_per_event','20');
        CREATE TABLE investor_nodes(
            investor_key TEXT PRIMARY KEY,id_scheme TEXT,shareholder_id INTEGER,
            display_name TEXT,shareholder_type TEXT,event_count INTEGER,relationship_count INTEGER
        );
        CREATE TABLE relationship_edges(
            investor_a TEXT,investor_b TEXT,raw_score REAL,positive_raw_score REAL,
            opposition_raw_score REAL,normalized_score REAL,confidence_score REAL,
            identity_confidence REAL,same_instrument_count INTEGER,same_sector_count INTEGER,
            buy_buy_count INTEGER,sell_sell_count INTEGER,opposed_count INTEGER,
            first_evidence_date TEXT,last_evidence_date TEXT,
            PRIMARY KEY(investor_a,investor_b)
        );
        CREATE TABLE relationship_evidence(
            id INTEGER PRIMARY KEY,investor_a TEXT,investor_b TEXT,evidence_type TEXT,
            ins_code TEXT,symbol_a TEXT,symbol_b TEXT,sector_code TEXT,sector_name TEXT,
            direction_a TEXT,direction_b TEXT,start_date_a TEXT,end_date_a TEXT,
            start_date_b TEXT,end_date_b TEXT,distance_days INTEGER,temporal_weight REAL,
            recency_weight REAL,identity_confidence REAL,source_confidence REAL,
            contribution REAL,observation_count_a INTEGER,observation_count_b INTEGER
        );
    """)
    conn.executemany("INSERT INTO investor_nodes VALUES(?,?,?,?,?,?,?)", [
        ("share_id:1","share_id",1,"Investor One","legal",3,1),
        ("share_id:2","share_id",2,"Investor Two","individual",2,1),
    ])
    conn.execute(
        "INSERT INTO relationship_edges VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("share_id:1","share_id:2",0.7,0.7,0,20.7,0.35,0.72,1,0,1,0,0,"2026-01-01","2026-01-03"),
    )
    conn.execute(
        """INSERT INTO relationship_evidence VALUES
           (1,'share_id:1','share_id:2','same_instrument','X','X','X',NULL,NULL,
            'increase','increase','2026-01-01','2026-01-02','2026-01-02','2026-01-03',
            0,1.0,0.99,0.72,1.0,0.7,1,1)"""
    )
    conn.commit()
    conn.close()


def test_summary_search_and_relationship_detail(tmp_path, monkeypatch):
    path = tmp_path / "graph.sqlite"
    create_database(path)
    monkeypatch.setattr(api, "DB_PATH", str(path))
    client = TestClient(api.app)
    summary = client.get("/api/v1/investor-relationships/summary")
    assert summary.status_code == 200
    assert summary.json()["relationships"] == 1
    assert "not a complete trade-by-trade ledger" in " ".join(summary.json()["limitations"])
    search = client.get("/api/v1/investor-relationships/search", params={"q": "Investor"})
    assert search.status_code == 200
    assert len(search.json()["results"]) == 2
    detail = client.get("/api/v1/investor-relationships/share_id/1")
    assert detail.status_code == 200
    assert detail.json()["investor"]["investor_key"] == "share_id:1"
    assert detail.json()["neighbors"][0]["investor"]["investor_key"] == "share_id:2"
    assert detail.json()["neighbors"][0]["evidence"][0]["type"] == "same_instrument"


def test_api_rejects_non_global_ondate_identity(tmp_path, monkeypatch):
    path = tmp_path / "graph.sqlite"
    create_database(path)
    monkeypatch.setattr(api, "DB_PATH", str(path))
    response = TestClient(api.app).get("/api/v1/investor-relationships/ondate_share_id/99")
    assert response.status_code == 422


def test_api_returns_not_found_for_investor_without_network_edge(tmp_path, monkeypatch):
    path = tmp_path / "graph.sqlite"
    create_database(path)
    monkeypatch.setattr(api, "DB_PATH", str(path))
    response = TestClient(api.app).get("/api/v1/investor-relationships/share_id/999")
    assert response.status_code == 404
