from __future__ import annotations

import json

from tools.validate_sector_index_benchmark_reference import main


def test_archived_tsetmc_sourced_candidate_stays_pending_methodology_alignment(tmp_path):
    catalogue = tmp_path / "catalogue.json"
    history = tmp_path / "history.json"
    methodology = tmp_path / "methodology.json"
    output_json = tmp_path / "report.json"
    output_md = tmp_path / "report.md"
    catalogue.write_text(json.dumps({"data": [{
        "key": "K-INDEX", "source": "tsetmc", "market": "bourse", "name": "شاخص آزمون"
    }]}), encoding="utf-8")
    history.write_text(json.dumps({"data": [
        {"date": "2026-01-02", "value": 1000},
        {"date": "2026-01-01", "value": 999},
    ]}), encoding="utf-8")
    methodology.write_text(json.dumps({
        "index_type": "sector_cap_price",
        "weighting": "capitalization",
        "return_method": "price_return",
        "base_date": "2026-01-01",
        "base_value": 1000,
        "membership_basis": "official_effective_dated",
        "shares_basis": "total_shares",
        "adjustment_method": "official_divisor",
        "rebalance_frequency": "daily",
        "currency": "IRR",
    }), encoding="utf-8")

    result = main([
        "--catalogue-json", str(catalogue),
        "--history-json", str(history),
        "--methodology-json", str(methodology),
        "--index-key", "K-INDEX",
        "--official-index-code", "EXACT-CODE-001",
        "--source-url", "https://www.tsetmc.com/Index/IndexInfo/EXACT-CODE-001",
        "--retrieved-at", "2026-12-09T12:00:00Z",
        "--output-json", str(output_json),
        "--output-md", str(output_md),
    ])
    assert result == 0
    report = json.loads(output_json.read_text(encoding="utf-8"))
    assert report["status"] == "pending_methodology_alignment"
    assert report["official_status"] == "not_independently_verified_from_tsetmc_archive"
    assert report["publication_allowed"] is False
    assert report["candidate_source"]["observation_count"] == 2
    assert report["candidate_source"]["first_observation_date"] == "2026-01-01"
    assert report["candidate_source"]["last_observation_date"] == "2026-01-02"
    assert report["raw_files"]["history"]["sha256"]
    assert "pending_methodology_alignment" in output_md.read_text(encoding="utf-8")


def test_benchmark_candidate_rejects_fundai_calculated_index(tmp_path):
    catalogue = tmp_path / "catalogue.json"
    history = tmp_path / "history.json"
    methodology = tmp_path / "methodology.json"
    catalogue.write_text(json.dumps({"data": [{
        "key": "K-INDEX", "source": "fundai", "market": "bourse", "name": "Index"
    }]}), encoding="utf-8")
    history.write_text(json.dumps({"data": [
        {"date": "2026-01-01", "value": 1000},
        {"date": "2026-01-02", "value": 1001},
    ]}), encoding="utf-8")
    methodology.write_text("{}", encoding="utf-8")
    result = main([
        "--catalogue-json", str(catalogue),
        "--history-json", str(history),
        "--methodology-json", str(methodology),
        "--index-key", "K-INDEX",
        "--official-index-code", "NOT-OFFICIAL",
        "--source-url", "https://www.tsetmc.com/index",
        "--retrieved-at", "2026-12-09T12:00:00Z",
        "--output-json", str(tmp_path / "blocked.json"),
        "--output-md", str(tmp_path / "blocked.md"),
    ])
    assert result == 1
    assert not (tmp_path / "blocked.json").exists()
    assert not (tmp_path / "blocked.md").exists()
