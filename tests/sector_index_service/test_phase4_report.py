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


def test_phase0_real_workbook_audit_artifact_flows_into_phase4_report(tmp_path):
    """Exercise the actual Phase 0 XLSX audit output as Phase 4 input."""
    from openpyxl import Workbook
    from tools.audit_sector_index_testdata import audit_dataset

    dataset = tmp_path / "dataset"
    dataset.mkdir()

    classification = Workbook()
    eligible = classification.active
    eligible.title = "Eligible_TSE"
    eligible.append(["ins_code", "Symbol", "Market", "flow", "cgrValCot", "Eligibility decision"])
    eligible.append(["A", "AAA", "TSE", "TSE", "MKT-1", "ELIGIBLE"])
    other = classification.create_sheet("Eligible_IFB")
    other.append(["ins_code", "Symbol", "Market", "flow", "cgrValCot", "Eligibility decision"])
    classification.save(dataset / "instrument_classification.xlsx")
    classification.close()

    workbook = Workbook()
    metadata = workbook.active
    metadata.title = "metadata"
    metadata.append(["key", "value"])
    metadata.append(["ins_code", "A"])
    metadata.append(["symbol", "AAA"])
    shares = workbook.create_sheet("company_history")
    shares.append(["date_gregorian", "total_company_shares"])
    shares.append(["2026-01-01", 100])
    shares.append(["2026-01-02", 100])
    prices = workbook.create_sheet("holdings_history")
    prices.append(["date_gregorian", "price", "valuation_status"])
    prices.append(["2026-01-01", 100, "ok"])
    prices.append(["2026-01-02", 105, "ok"])
    actions = workbook.create_sheet("corporate_actions")
    actions.append(["action_type", "verification_status"])
    workbook.save(dataset / "AAA.xlsx")
    workbook.close()

    phase0 = audit_dataset(dataset, minimum_workbooks=1)
    assert phase0["acceptance"]["phase0_dataset_gate_pass"] is True
    assert phase0["reconciliation"]["matched_classified_workbooks"] == 1
    assert phase0["reconciliation"]["instruments_with_at_least_two_aligned_dates"] == 1

    audit_path = tmp_path / "phase0-audit.json"
    audit_path.write_text(json.dumps(phase0, ensure_ascii=False), encoding="utf-8")
    industry = {
        "status": "pass",
        "instruments": {
            "A": {
                "sector_code": "01", "sector_name": "Test industry",
                "official_index_sector_code": "01", "official_index_member": True,
            }
        },
        "official_index_catalogue": [
            {"sector_code": "01", "index_code": "IDX-01", "sector_name_official": "Test industry"}
        ],
        "official_index_membership_counts": {"01": 1},
        "official_sector_members": {"01": [{"insCode": "A", "zTitad": 100}]},
        "related_company_thirty_day_history": {
            "01": [
                {"insCode": "A", "dEven": 20260101, "pClosing": 100, "zTitad": 100},
                {"insCode": "A", "dEven": 20260102, "pClosing": 105, "zTitad": 100},
            ]
        },
        "official_industry_index_histories": {
            "01": {
                "index_code": "IDX-01", "history_status": "ok", "observation_count": 2,
                "first_date": "2026-01-01", "last_date": "2026-01-02",
                "series": [
                    {"date": "2026-01-01", "close": 1000},
                    {"date": "2026-01-02", "close": 1050},
                ],
            }
        },
        "official_market_index_histories": {
            key: {"index_code": code, "history_status": "ok", "observation_count": 0, "series": []}
            for key, code in (
                ("tedpix", "32097828799138957"),
                ("equal_weight", "67130298613737946"),
                ("price_weighted", "5798407779416661"),
                ("price_equal_weight", "8384385859414435"),
            )
        },
        "official_member_instrument_details": {
            "A": {"shares_outstanding": 100, "free_float_pct": 25}
        },
        "official_methodologies": {},
        "official_member_share_changes": {},
    }
    industry_path = tmp_path / "official-industry.json"
    industry_path.write_text(json.dumps(industry, ensure_ascii=False), encoding="utf-8")

    result = runner.build_reports(
        dataset, tmp_path / "phase4-reports", "fixture-revision",
        industry_path, "fixture-tree-sha", audit_path,
    )

    assert result["group_count"] == 1
    with (tmp_path / "phase4-reports" / "group_coverage.csv").open(
        encoding="utf-8-sig", newline=""
    ) as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["group_code"] == "01"
    assert rows[0]["selected_classified_instruments"] == "1"
    assert rows[0]["matched_selected_instruments"] == "1"
    metrics = json.loads((tmp_path / "phase4-reports" / "benchmark_metrics.json").read_text())
    assert metrics["phase4_implementation_gate"] == "blocked_pending_methodology_alignment"
    assert metrics["status"] in {"diagnostic_comparison_available", "reference_data_collected_not_compared"}
