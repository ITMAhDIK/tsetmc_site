import csv
import json

from tools import run_sector_index_phase4_validation as runner


def test_phase4_report_uses_official_sector_codes_not_phase0_market_groups(tmp_path, monkeypatch):
    audit = {
        "audit_version": 2,
        "acceptance": {"phase0_dataset_gate_pass": True},
        "inventory": {"instrument_workbook_count": 3},
        "classification": {
            "exists": True,
            # Phase 0 keeps cgrValCot counts here and omits the instrument map.
            "group_member_counts": {"N1": 900, "N2": 273},
        },
        "reconciliation": {
            "classified_instrument_count": 4,
            "matched_classified_workbooks": 3,
            "classified_instruments_not_in_selected_workbooks": 1,
            "selected_workbooks_not_in_eligible_classification": [],
        },
        "instrument_workbooks": [
            {"ins_code": "I1", "symbol": "AAA", "price_dates": ["2026-01-01"],
             "share_dates": ["2026-01-01"], "corporate_action_rows": 0},
            {"ins_code": "I3", "symbol": "BBB", "price_dates": ["2026-01-01"],
             "share_dates": ["2026-01-01"], "corporate_action_rows": 0},
            {"ins_code": "I4", "symbol": "CCC", "price_dates": ["2026-01-01"],
             "share_dates": ["2026-01-01"], "corporate_action_rows": 0},
        ],
        "price_and_shares": {
            "price_share_alignment": [
                {"ins_code": "I1", "symbol": "AAA", "group_code": "N1",
                 "first_aligned_date": "2026-01-01", "last_aligned_date": "2026-01-01",
                 "aligned_date_count": 1},
                {"ins_code": "I3", "symbol": "BBB", "group_code": "N2",
                 "first_aligned_date": "2026-01-01", "last_aligned_date": "2026-01-01",
                 "aligned_date_count": 1},
                {"ins_code": "I4", "symbol": "CCC", "group_code": "N3",
                 "first_aligned_date": "2026-01-01", "last_aligned_date": "2026-01-01",
                 "aligned_date_count": 1},
            ]
        },
        "corporate_actions": {
            "rows_in_matched_workbooks": 0,
            "action_type_counts": {},
            "verification_status_counts": {},
        },
    }
    monkeypatch.setattr(runner, "audit_dataset", lambda *args, **kwargs: audit)

    industry_data = {
        "status": "pass",
        "instruments": {
            "I1": {"sector_code": "01", "sector_name": "کشاورزی",
                   "official_index_sector_code": "01", "official_index_member": True},
            "I2": {"sector_code": "01", "sector_name": "کشاورزی",
                   "official_index_sector_code": "01", "official_index_member": True},
            "I3": {"sector_code": "27", "sector_name": "فلزات اساسی",
                   "official_index_sector_code": "27", "official_index_member": True},
            "I4": {"sector_code": "46", "sector_name": "تجارت عمده فروشی به جز وسایل نقلیه موتور",
                   "official_index_sector_code": "", "official_index_member": False},
        },
        "official_index_catalogue": [
            {"sector_code": "01", "index_code": "IDX-01", "sector_name_official": "کشاورزی"},
            {"sector_code": "27", "index_code": "IDX-27", "sector_name_official": "فلزات اساسی"},
            {"sector_code": "33", "index_code": "IDX-33", "sector_name_official": "ابزار پزشکی"},
        ],
        "official_index_membership_counts": {"01": 2, "27": 1, "33": 0},
        "official_sector_members": {
            "01": [{"insCode": "I1"}, {"insCode": "I2"}],
            "27": [{"insCode": "I3"}],
        },
        "related_company_thirty_day_history": {
            "01": [
                {"insCode": "I1", "dEven": 20260101, "pClosing": 100, "zTitad": 100},
                {"insCode": "I2", "dEven": 20260101, "pClosing": 200, "zTitad": 100},
                {"insCode": "I1", "dEven": 20260102, "pClosing": 110, "zTitad": 100},
                {"insCode": "I2", "dEven": 20260102, "pClosing": 180, "zTitad": 100},
            ],
            "27": [
                {"insCode": "I3", "dEven": 20260101, "pClosing": 100, "zTitad": 100},
                {"insCode": "I3", "dEven": 20260102, "pClosing": 110, "zTitad": 100},
            ],
        },
        "official_industry_index_histories": {
            "01": {"index_code": "IDX-01", "history_status": "ok", "observation_count": 100,
                   "first_date": "2020-01-01", "last_date": "2026-01-01",
                   "series": [{"date": "2026-01-01", "close": 1000},
                              {"date": "2026-01-02", "close": 1000}]},
            "27": {"index_code": "IDX-27", "history_status": "ok", "observation_count": 120,
                   "first_date": "2020-01-01", "last_date": "2026-01-01",
                   "series": [{"date": "2026-01-01", "close": 1000},
                              {"date": "2026-01-02", "close": 1100}]},
        },
        "official_market_index_histories": {
            "tedpix": {"history_status": "ok", "observation_count": 2, "series": []},
            "equal_weight": {"history_status": "ok", "observation_count": 2, "series": []},
        },
    }
    classification_path = tmp_path / "official-classification.json"
    classification_path.write_text(json.dumps(industry_data, ensure_ascii=False), encoding="utf-8")
    audit_path = tmp_path / "phase0-audit.json"
    audit_path.write_text(json.dumps(audit, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(
        runner, "audit_dataset",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("Phase 0 audit should be reused")),
    )

    result = runner.build_reports(
        tmp_path / "dataset",
        tmp_path / "reports",
        "dataset-revision",
        classification_path,
        "fixture-tree-sha",
        audit_path,
    )

    assert result["group_count"] == 4
    with (tmp_path / "reports" / "group_coverage.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        rows = {row["group_code"]: row for row in csv.DictReader(handle)}

    assert set(rows) == {"01", "27", "33", "46"}
    assert rows["01"]["official_index_member_count"] == "2"
    assert rows["01"]["matched_selected_instruments"] == "1"
    assert rows["01"]["selected_sample_coverage_pct"] == "50.0"
    assert rows["27"]["official_index_member_count"] == "1"
    assert rows["27"]["matched_selected_instruments"] == "1"
    assert rows["27"]["selected_sample_coverage_pct"] == "100.0"
    assert rows["33"]["official_index_published"] == "True"
    assert rows["33"]["official_index_member_count"] == "0"
    assert rows["33"]["official_membership_status"] == "empty_membership_snapshot"
    assert "membership snapshot is empty" in rows["33"]["status_reason"]
    assert rows["46"]["official_index_published"] == "False"
    assert rows["46"]["official_index_history_status"] == "not_published"
    assert rows["46"]["official_index_member_count"] == "0"
    assert rows["46"]["selected_classified_instruments"] == "1"
    assert "No official industry index is published" in rows["46"]["status_reason"]

    reproducibility = json.loads((tmp_path / "reports" / "reproducibility_report.json").read_text())
    assert reproducibility["input_dataset_tree_sha"] == "fixture-tree-sha"
    assert reproducibility["input_snapshot_fingerprint"] == "git-tree-sha1:fixture-tree-sha"

    metrics = json.loads((tmp_path / "reports" / "benchmark_metrics.json").read_text())
    assert metrics["status"] == "diagnostic_comparison_available"
    assert metrics["phase4_implementation_gate"] == "blocked_pending_methodology_alignment"
    assert metrics["comparison_counts"]["groups_with_equal_weight_diagnostic"] == 2
    assert metrics["comparison_counts"]["groups_with_cap_weight_diagnostic"] == 2
    assert {row["index_key"] for row in metrics["market_index_comparisons"]} == {
        "tedpix_total_return", "equal_weight_total_return",
        "price_weighted_issued_shares", "price_weighted_free_float_candidate",
        "price_equal_weight",
    }
    assert all(row["comparison_status"] == "insufficient_data" for row in metrics["market_index_comparisons"])

    with (tmp_path / "reports" / "data_quality.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        quality = {row["ins_code"]: row for row in csv.DictReader(handle) if row["ins_code"]}
    assert quality["I1"]["official_member_history_observations"] == "2"
    assert quality["I1"]["official_30_day_share_observations"] == "2"
    assert quality["I1"]["membership_history"] == (
        "official_30_day_member_history_only; full_effective_dated_membership_not_proven"
    )
    assert quality["I4"]["membership_history"] == "no_official_index_published_for_cSecVal_group"
    assert quality["I4"]["severity"] == "informational_no_official_index_published"
