from investor_relationship_service.phase5_validation import (
    build_manual_review_sample,
    run_synthetic_validation,
)


def test_phase5_planted_truth_and_negative_controls_have_low_false_positive_rate():
    report = run_synthetic_validation(seed=20261203, repetitions=8)
    aggregate = report["aggregate"]
    assert aggregate["mean_precision"] >= 0.55
    assert aggregate["mean_recall"] == 1.0
    assert aggregate["mean_false_positive_rate"] <= 0.02
    assert aggregate["mean_false_discovery_rate"] <= 0.50
    assert aggregate["mean_precision_at_6"] == 1.0
    assert aggregate["mean_ndcg_at_6"] == 1.0
    assert aggregate["common_name_identity_invariant_all_trials"]
    assert aggregate["price_and_share_scale_invariant_all_trials"]
    assert aggregate["corporate_action_safe_all_trials"]


def test_phase5_temporal_permutation_and_missingness_are_reported():
    report = run_synthetic_validation(seed=20261203, repetitions=5)
    assert report["aggregate"]["mean_temporal_null_edge_count"] >= 0
    assert 0.0 <= report["aggregate"]["mean_missingness_edge_retention"] <= 1.0
    assert all("temporal_permutation_null" in trial for trial in report["trials"])


def test_phase5_rejects_invalid_repetition_count():
    import pytest
    with pytest.raises(ValueError):
        run_synthetic_validation(repetitions=0)


def test_phase5_manual_review_is_read_only_and_stratified(tmp_path):
    import sqlite3

    path = tmp_path / "graph.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE investor_nodes(investor_key TEXT PRIMARY KEY,display_name TEXT);
        CREATE TABLE co_investment_edges(
          investor_a TEXT, investor_b TEXT, score REAL, evidence_confidence REAL,
          identity_confidence REAL, common_company_count INTEGER,
          shared_observation_dates INTEGER, overlap_start_date TEXT, overlap_end_date TEXT);
        CREATE TABLE co_investment_evidence(
          investor_a TEXT, investor_b TEXT, company_key TEXT, family_id TEXT,
          instrument_codes_json TEXT, sector_codes_json TEXT, shared_dates_json TEXT,
          shared_observations_json TEXT, shared_date_count INTEGER,
          company_investor_prevalence INTEGER, rarity_weight REAL);
        INSERT INTO investor_nodes VALUES('share_id:1','Investor 1');
        INSERT INTO investor_nodes VALUES('share_id:2','Investor 2');
        INSERT INTO co_investment_edges VALUES(
          'share_id:1','share_id:2',75,0.8,0.9,2,3,'2026-01-01','2026-02-01');
        INSERT INTO co_investment_evidence VALUES(
          'share_id:1','share_id:2','instrument:A',NULL,'["A"]','["S1"]',
          '["2026-01-01"]','[]',1,2,0.7);
    """)
    conn.commit()
    conn.close()

    before = path.read_bytes()
    report = build_manual_review_sample(str(path), limit=5)
    after = path.read_bytes()
    assert before == after
    assert report["actual_sample_size"] == 1
    item = report["review_items"][0]
    assert item["review_status"] == "unreviewed"
    assert item["review_label"] is None
    assert item["review_stratum"] == "60-79"
    assert item["evidence"][0]["instrument_codes"] == ["A"]


def test_phase5_manual_review_refuses_missing_graph(tmp_path):
    import pytest
    with pytest.raises(FileNotFoundError):
        build_manual_review_sample(str(tmp_path / "missing.sqlite"))



def test_phase5_manual_review_limit_is_respected_across_available_strata(tmp_path):
    import sqlite3

    path = tmp_path / "stratified.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE investor_nodes(investor_key TEXT PRIMARY KEY, display_name TEXT);
            CREATE TABLE co_investment_edges(
                investor_a TEXT, investor_b TEXT, score REAL,
                evidence_confidence REAL, identity_confidence REAL,
                common_company_count INTEGER, shared_observation_dates INTEGER,
                overlap_start_date TEXT, overlap_end_date TEXT
            );
            CREATE TABLE co_investment_evidence(
                investor_a TEXT, investor_b TEXT, company_key TEXT, family_id TEXT,
                instrument_codes_json TEXT, sector_codes_json TEXT,
                shared_dates_json TEXT, shared_observations_json TEXT,
                shared_date_count INTEGER, company_investor_prevalence INTEGER,
                rarity_weight REAL
            );
        """)
        for index, (score, _) in enumerate(
            [(20, "0-39"), (50, "40-59"), (70, "60-79"), (90, "80-100")]
        ):
            left, right = f"share_id:{index * 2 + 1}", f"share_id:{index * 2 + 2}"
            conn.execute("INSERT INTO investor_nodes VALUES (?, ?)", (left, left))
            conn.execute("INSERT INTO investor_nodes VALUES (?, ?)", (right, right))
            conn.execute(
                "INSERT INTO co_investment_edges VALUES (?, ?, ?, 0.8, 0.9, 2, 2, ?, ?)",
                (left, right, score, "2026-01-01", "2026-01-02"),
            )

    report = build_manual_review_sample(str(path), limit=2, seed=7)
    assert report["actual_sample_size"] == 2
    assert len({item["review_stratum"] for item in report["review_items"]}) == 2
