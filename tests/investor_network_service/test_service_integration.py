import json
import sqlite3
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from investor_network_service import api
from investor_network_service.dataset_benchmark import load_dataset_benchmark
from investor_network_service.graph_builder import NetworkBuildError,build_network_snapshot
from investor_network_service.repository import NetworkRepositoryError, active_run, readonly_connection
from investor_network_service.runtime import readiness_payload


def _phase4(path, *, fingerprint="123:456",feature_run="feature-run-1"):
    conn=sqlite3.connect(path)
    conn.executescript("""
      CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
      INSERT INTO metadata VALUES('schema_version','1');
      INSERT INTO metadata VALUES('graph_type','co_investment_overlap');
      INSERT INTO metadata VALUES('graph_version','1.0.0');
      INSERT INTO metadata VALUES('built_at','2026-12-03T00:00:00+00:00');
      CREATE TABLE investor_nodes(
        investor_key TEXT PRIMARY KEY,id_scheme TEXT,shareholder_id INTEGER,display_name TEXT,
        shareholder_type TEXT,observed_company_count INTEGER,observed_date_count INTEGER,
        identity_confidence_mean REAL,identity_status_counts_json TEXT,sector_codes_json TEXT,
        relationship_count INTEGER,capital_tier_code TEXT,capital_tier_label_fa TEXT,
        capital_reference_value_rial REAL,capital_percentile_rank REAL,
        capital_classification_reason TEXT);
      CREATE TABLE co_investment_edges(
        investor_a TEXT,investor_b TEXT,score REAL,evidence_confidence REAL,identity_confidence REAL,
        common_company_count INTEGER,shared_observation_dates INTEGER,overlap_start_date TEXT,
        overlap_end_date TEXT);
      CREATE TABLE co_investment_evidence(
        investor_a TEXT,investor_b TEXT,company_key TEXT,family_id TEXT,
        instrument_codes_json TEXT,sector_codes_json TEXT,shared_dates_json TEXT,
        shared_observations_json TEXT,shared_date_count INTEGER,
        company_investor_prevalence INTEGER,rarity_weight REAL);
      INSERT INTO investor_nodes VALUES(
        'share_id:101','share_id',101,'Investor A','legal',3,4,1.0,'{}','["S1"]',1,
        'tier_1_large','بزرگ',1000000,0.9,NULL);
      INSERT INTO investor_nodes VALUES(
        'share_id:202','share_id',202,'Investor B','legal',3,4,0.9,'{}','["S1"]',1,
        'tier_2_medium','متوسط',500000,0.5,NULL);
      INSERT INTO investor_nodes VALUES(
        'name:Investor C','name',0,'Investor C','legal',3,4,1.0,'{}','[]',0,
        'unknown','نامشخص',NULL,NULL,'unstable');
      INSERT INTO co_investment_edges VALUES(
        'share_id:101','share_id:202',82.5,0.8,0.9,2,4,'2026-01-01','2026-03-01');
      INSERT INTO co_investment_evidence VALUES(
        'share_id:101','share_id:202','instrument:X',NULL,'["X"]','["S1"]',
        '["2026-01-01","2026-02-01"]','[]',2,5,0.7);
    """)
    conn.execute("INSERT INTO metadata VALUES('feature_run_id',?)",(feature_run,))
    conn.execute("INSERT INTO metadata VALUES('source_fingerprint',?)",(fingerprint,))
    conn.execute("INSERT INTO metadata VALUES('capital_classification_join','{}')")
    conn.commit()
    conn.close()


def _feature_store(path, *, fingerprint="123:456"):
    conn=sqlite3.connect(path)
    conn.executescript("""
      CREATE TABLE feature_runs(run_id TEXT PRIMARY KEY,feature_set_id TEXT,
        feature_set_version TEXT,status TEXT,completed_at TEXT,source_fingerprint TEXT);
      CREATE TABLE position_observations(run_id TEXT,investor_key TEXT);
    """)
    conn.execute("INSERT INTO feature_runs VALUES(?,?,?,?,?,?)",
        ("feature-run-1","investor_profile","1.0.0","completed","2026-12-03",fingerprint))
    conn.commit()
    conn.close()


def _phase5(path):
    path.write_text(json.dumps({"schema_version":1,"validation_id":"phase5_synthetic_co_investment_v1",
        "repetitions":20,"aggregate":{"mean_precision":0.70,"mean_recall":1.0,
        "mean_false_positive_rate":0.01,"mean_false_discovery_rate":0.30}}),encoding="utf-8")


@pytest.fixture
def prepared(tmp_path):
    graph,feature,report,output=(tmp_path/"phase4.sqlite",tmp_path/"feature.sqlite",
        tmp_path/"phase5.json",tmp_path/"network.sqlite")
    _phase4(graph); _feature_store(feature); _phase5(report)
    graph_before,feature_before=graph.read_bytes(),feature.read_bytes()
    result=build_network_snapshot(phase4_graph_path=str(graph),feature_store_path=str(feature),
        phase5_report_path=str(report),output_db_path=str(output),run_id="network-run-1")
    return graph,feature,report,output,result,graph_before,feature_before


def test_phase6_builds_owned_snapshot_and_rejects_unstable_identities(prepared):
    graph,feature,_,output,result,graph_before,feature_before=prepared
    assert result["status"]=="completed"
    conn=readonly_connection(output)
    try:
        assert conn.execute("SELECT COUNT(*) FROM network_nodes").fetchone()[0]==2
        assert conn.execute("SELECT COUNT(*) FROM network_edges").fetchone()[0]==1
        assert conn.execute("SELECT value FROM service_metadata WHERE key='active_run_id'").fetchone()[0]=="network-run-1"
    finally:
        conn.close()
    assert graph.read_bytes()==graph_before
    assert feature.read_bytes()==feature_before


def test_phase6_all_required_api_endpoints(prepared,monkeypatch):
    *_,output,_,_,_=prepared
    monkeypatch.setattr(api,"settings",replace(api.settings,database_path=str(output)))
    client=TestClient(api.app)
    assert client.get("/healthz").status_code==200
    assert client.get("/readyz").status_code==200
    graph=client.get("/api/v1/network/graph").json()
    assert len(graph["nodes"])==2 and len(graph["edges"])==1
    investor=client.get("/api/v1/network/investors/share_id:101").json()
    assert investor["investor"]["capital_tier_code"]=="tier_1_large"
    connections=client.get("/api/v1/network/investors/share_id:101/connections").json()
    assert connections["connections"][0]["investor"]["investor_key"]=="share_id:202"
    assert client.get("/api/v1/network/tiers").json()["tiers"]
    assert client.get("/api/v1/network/communities").json()["communities"]


def test_phase6_api_rejects_unstable_identity_and_unknown_graph_type(prepared,monkeypatch):
    *_,output,_,_,_=prepared
    monkeypatch.setattr(api,"settings",replace(api.settings,database_path=str(output)))
    client=TestClient(api.app)
    assert client.get("/api/v1/network/investors/name:Investor%20C").status_code==422
    assert client.get("/api/v1/network/graph?graph_type=unknown").status_code==422


def test_phase6_checks_phase2_fingerprint_and_phase5_gate(tmp_path):
    graph,feature,report,output=(tmp_path/"g.sqlite",tmp_path/"f.sqlite",
        tmp_path/"p5.json",tmp_path/"o.sqlite")
    _phase4(graph); _feature_store(feature,fingerprint="mismatch"); _phase5(report)
    with pytest.raises(Exception,match="fingerprint"):
        build_network_snapshot(phase4_graph_path=str(graph),feature_store_path=str(feature),
            phase5_report_path=str(report),output_db_path=str(output))


def test_phase6_rejects_output_overwriting_source(tmp_path):
    graph,feature,report=tmp_path/"g.sqlite",tmp_path/"f.sqlite",tmp_path/"p5.json"
    _phase4(graph); _feature_store(feature); _phase5(report)
    with pytest.raises(NetworkBuildError,match="separate"):
        build_network_snapshot(phase4_graph_path=str(graph),feature_store_path=str(feature),
            phase5_report_path=str(report),output_db_path=str(graph))


def test_phase6_preserves_prior_version_when_appending(prepared):
    graph,feature,report,output,_,_,_=prepared
    build_network_snapshot(phase4_graph_path=str(graph),feature_store_path=str(feature),
        phase5_report_path=str(report),output_db_path=str(output),run_id="network-run-2")
    conn=readonly_connection(output)
    try:
        assert conn.execute("SELECT COUNT(*) FROM network_runs").fetchone()[0]==2
        assert conn.execute("SELECT value FROM service_metadata WHERE key='active_run_id'").fetchone()[0]=="network-run-2"
    finally:
        conn.close()


def test_phase6_keeps_event_affinity_separate_even_for_same_investor(prepared,tmp_path,monkeypatch):
    graph,feature,report,output,_,_,_=prepared
    legacy=tmp_path/"event.sqlite"
    conn=sqlite3.connect(legacy)
    conn.executescript("""
      CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
      INSERT INTO metadata VALUES('schema_version','1');
      INSERT INTO metadata VALUES('built_at','2026-12-03T00:00:00Z');
      CREATE TABLE investor_nodes(investor_key TEXT,id_scheme TEXT,shareholder_id INTEGER,
        display_name TEXT,shareholder_type TEXT,event_count INTEGER);
      CREATE TABLE relationship_edges(investor_a TEXT,investor_b TEXT,normalized_score REAL,
        confidence_score REAL,identity_confidence REAL,same_instrument_count INTEGER,
        same_sector_count INTEGER,first_evidence_date TEXT,last_evidence_date TEXT);
      INSERT INTO investor_nodes VALUES('share_id:101','share_id',101,'Investor A','legal',5);
      INSERT INTO investor_nodes VALUES('share_id:303','share_id',303,'Investor C','legal',3);
      INSERT INTO relationship_edges VALUES('share_id:101','share_id:303',61,0.7,0.8,2,1,'2026-01-01','2026-02-01');
    """)
    conn.commit(); conn.close()
    build_network_snapshot(phase4_graph_path=str(graph),feature_store_path=str(feature),
        phase5_report_path=str(report),output_db_path=str(output),event_affinity_db_path=str(legacy),
        run_id="network-run-event")
    monkeypatch.setattr(api,"settings",replace(api.settings,database_path=str(output)))
    client=TestClient(api.app)
    assert len(client.get("/api/v1/network/graph").json()["edges"])==1
    event=client.get("/api/v1/network/graph?graph_type=event_affinity").json()
    assert len(event["edges"])==1 and event["edges"][0]["score_semantics"].startswith("event")
    assert len(client.get("/api/v1/network/investors/share_id:101?graph_type=event_affinity").json()["investor"]["investor_key"])>0
    conn=readonly_connection(output)
    try:
        communities=conn.execute("SELECT graph_type,COUNT(*) FROM network_communities WHERE run_id='network-run-event' GROUP BY graph_type").fetchall()
        assert {r["graph_type"] for r in communities}=={"co_investment_overlap","event_affinity"}
    finally:
        conn.close()


def test_phase6_dataset_benchmark_does_not_promote_legal_names(tmp_path):
    report=tmp_path/"real-data.json"
    report.write_text(json.dumps({
        "source_workbook_count":147,"eligible_observation_count":153674,
        "distinct_composite_identities":578,"distinct_instrument_count":147,
        "distinct_instrument_family_count":100,
        "windows":[{"window_days":0,"verified_share_id_network":{"candidate_pair_count":0}},
                   {"window_days":1,"verified_share_id_network":{"candidate_pair_count":0}}],
        "exact_legal_name_same_day_candidates":{"candidate_pair_count":729}
    }),encoding="utf-8")
    result=load_dataset_benchmark(report)
    assert result["verified_share_id_windows"][0]["verified_share_id_candidate_pairs"]==0
    assert result["exact_legal_name_candidate_pairs"]==729
    assert result["legal_name_candidates_promoted_to_identity"] is False
    assert result["used_as_phase4_investor_graph"] is False


def test_phase6_api_reports_not_ready_without_published_store(tmp_path,monkeypatch):
    missing=tmp_path/"missing.sqlite"
    monkeypatch.setattr(api,"settings",replace(api.settings,database_path=str(missing)))
    client=TestClient(api.app)
    assert client.get("/healthz").status_code==200
    assert client.get("/readyz").status_code==503


def _phase3_store(path, *, feature_run="feature-run-1", fingerprint="123:456"):
    conn=sqlite3.connect(path)
    conn.executescript("""
      CREATE TABLE classification_runs(run_id TEXT PRIMARY KEY,model_id TEXT,model_version TEXT,
        status TEXT,completed_at TEXT,feature_run_id TEXT,source_fingerprint TEXT);
      CREATE TABLE investor_capital_tiers(run_id TEXT,investor_key TEXT,tier_code TEXT,
        tier_label_fa TEXT,reference_value_rial REAL,percentile_rank REAL,reason TEXT);
    """)
    conn.execute("INSERT INTO classification_runs VALUES(?,?,?,?,?,?,?)",
        ("tier-run-1","observed_equity_value_tier","1.0.0","completed","2026-12-03",
         feature_run,fingerprint))
    conn.execute("INSERT INTO investor_capital_tiers VALUES(?,?,?,?,?,?,?)",
        ("tier-run-1","share_id:101","tier_1_large","بزرگ",1000000,0.9,None))
    conn.commit(); conn.close()


def test_phase6_phase3_adapter_requires_exact_phase2_lineage(prepared,tmp_path):
    graph,feature,report,output,_,_,_=prepared
    classification=tmp_path/"classification.sqlite"
    _phase3_store(classification)
    result=build_network_snapshot(phase4_graph_path=str(graph),feature_store_path=str(feature),
        phase5_report_path=str(report),classification_store_path=str(classification),
        output_db_path=str(output),run_id="network-run-phase3")
    assert result["status"]=="completed"
    conn=readonly_connection(output)
    try:
        row=conn.execute("""SELECT capital_tier_code FROM network_nodes
            WHERE run_id='network-run-phase3' AND investor_key='share_id:101'""").fetchone()
        baseline_score=conn.execute("""SELECT score FROM network_edges
            WHERE run_id='network-run-1' AND graph_type='co_investment_overlap'""").fetchone()[0]
        classified_score=conn.execute("""SELECT score FROM network_edges
            WHERE run_id='network-run-phase3' AND graph_type='co_investment_overlap'""").fetchone()[0]
        assert row["capital_tier_code"]=="tier_1_large"
        assert classified_score==baseline_score
    finally:
        conn.close()


def test_phase6_phase3_rejects_mismatched_feature_run(prepared,tmp_path):
    graph,feature,report,output,_,_,_=prepared
    classification=tmp_path/"classification.sqlite"
    _phase3_store(classification,feature_run="different-feature-run")
    with pytest.raises(Exception,match="different Phase 2"):
        build_network_snapshot(phase4_graph_path=str(graph),feature_store_path=str(feature),
            phase5_report_path=str(report),classification_store_path=str(classification),
            output_db_path=str(output))



def test_phase6_event_affinity_does_not_mislabel_sector_count_as_shared_dates():
    from investor_network_service.affinity_engine import event_affinity_edge

    edge = event_affinity_edge({
        "investor_a": "share_id:1", "investor_b": "share_id:2",
        "normalized_score": 50, "confidence_score": 0.8, "identity_confidence": 0.9,
        "same_instrument_count": 3, "same_sector_count": 7,
        "first_evidence_date": "2026-01-01", "last_evidence_date": "2026-02-01",
    })
    assert edge["common_company_count"] == 3
    assert edge["shared_observation_dates"] == 0


def test_phase6_active_run_rejects_unsupported_service_schema(tmp_path):
    path = tmp_path / "unsupported.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE service_metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE network_runs(
          run_id TEXT PRIMARY KEY,schema_version INTEGER,service_version TEXT,
          status TEXT,created_at TEXT,node_count INTEGER,edge_count INTEGER);
        CREATE TABLE network_nodes(run_id TEXT,graph_type TEXT,investor_key TEXT);
        CREATE TABLE network_edges(run_id TEXT,graph_type TEXT,investor_a TEXT,investor_b TEXT);
        CREATE TABLE network_communities(run_id TEXT,graph_type TEXT,community_id TEXT);
        INSERT INTO service_metadata VALUES('schema_version','2');
        INSERT INTO service_metadata VALUES('active_run_id','old-run');
        INSERT INTO network_runs VALUES('old-run',1,'1.0.0','completed','2026-12-03',0,0);
    """)
    conn.commit()
    conn.close()
    conn = readonly_connection(path)
    try:
        with pytest.raises(NetworkRepositoryError, match="schema version"):
            active_run(conn)
    finally:
        conn.close()



def test_phase6_compose_declares_service_owned_volume_and_proxy_route():
    root = __import__("pathlib").Path(__file__).resolve().parents[2]
    compose = (root / "docker-compose.market.production.yml").read_text(encoding="utf-8")
    caddy = (root / "Caddyfile.market").read_text(encoding="utf-8")
    volume_section = compose.rsplit("\nvolumes:\n", 1)[-1]
    assert "\n  investor_network_data:\n" in "\n" + volume_section
    assert "investor_network_data:/var/lib/tloomberg/investor-network" in compose
    assert "@investorNetwork path /api/v1/network/*" in caddy
    assert "reverse_proxy investor-network-api:8000" in caddy



def test_phase6_metadata_surfaces_missing_family_and_corporate_action_coverage(prepared):
    *_, output, _, _, _ = prepared
    conn = readonly_connection(output)
    try:
        row = conn.execute(
            "SELECT metadata_json FROM network_runs WHERE run_id='network-run-1'"
        ).fetchone()
        metadata = json.loads(row["metadata_json"])
    finally:
        conn.close()
    assert metadata["phase4_graph"]["instrument_family_groups"] == 0
    assert metadata["data_quality_status"] == "warning"
    warnings = metadata["data_quality_warnings"]
    assert any("families" in warning for warning in warnings)
    assert any("Corporate-action" in warning for warning in warnings)



def test_phase6_readiness_exposes_operational_and_data_quality_states(prepared):
    *_, output, _, _, _ = prepared
    payload = readiness_payload(str(output))
    assert payload["status"] == "ready"
    assert payload["data_quality_status"] == "warning"
    assert any("families" in warning for warning in payload["data_quality_warnings"])



def test_phase8_shadow_build_compares_models_and_preserves_every_source(prepared, tmp_path):
    from tools.phase8_shadow_build import run_shadow_build

    graph, feature, report, _, _, graph_before, feature_before = prepared
    report_before = report.read_bytes()
    manifest = tmp_path / "shadow-manifest.json"
    manifest.write_text(json.dumps({
        "models": [
            {
                "model_id": "baseline-v1",
                "phase4_graph_path": str(graph),
                "feature_store_path": str(feature),
                "phase5_report_path": str(report),
            },
            {
                "model_id": "candidate-v2",
                "phase4_graph_path": str(graph),
                "feature_store_path": str(feature),
                "phase5_report_path": str(report),
            },
        ]
    }), encoding="utf-8")

    result = run_shadow_build(
        manifest, tmp_path / "shadow-output", min_nodes=2, repeats=2
    )

    assert result["mode"] == "shadow_build"
    assert result["production_activation"] is False
    assert result["merge_or_deployment_performed"] is False
    assert result["release_gate"] == "blocked"  # fixture deliberately has unresolved data-quality warnings
    assert len(result["models"]) == 2
    for model in result["models"]:
        assert model["build_status"] == "completed"
        assert model["protected_inputs_unchanged"] is True
        assert model["snapshot"]["nodes"] == 2
        assert model["snapshot"]["edges"] == 1
        assert model["api"]["http_status"]["readyz"] == 200
        assert model["api"]["http_status"]["graph"] == 200
        assert model["api"]["http_status"]["investor_detail"] == 200
        assert model["api"]["latency_ms"]["graph"]["p95"] >= 0
    assert result["models"][1]["comparison_to_first_model"]["node_delta"] == 0
    assert result["models"][1]["comparison_to_first_model"]["edge_delta"] == 0
    assert graph.read_bytes() == graph_before
    assert feature.read_bytes() == feature_before
    assert report.read_bytes() == report_before


def test_phase8_shadow_manifest_rejects_unsafe_model_paths(tmp_path):
    from tools.phase8_shadow_build import ShadowBuildError, run_shadow_build

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"models": [{"model_id": "../overwrite"}]}), encoding="utf-8")
    with pytest.raises(ShadowBuildError, match="safe model_id"):
        run_shadow_build(manifest, tmp_path / "out", min_nodes=1, repeats=1)
