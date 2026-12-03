#!/usr/bin/env python3
"""Build Phase 4 read-only validation artifacts from the selected workbook sample."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from tools.audit_sector_index_testdata import audit_dataset


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def build_reports(dataset_dir: Path, output_dir: Path, dataset_revision: str) -> dict:
    audit = audit_dataset(dataset_dir, minimum_workbooks=140)
    if not audit["acceptance"]["phase0_dataset_gate_pass"]:
        raise SystemExit("Phase 0 selected-dataset audit failed; Phase 4 report not certified")

    eligible = audit["classification"].get("group_member_counts", {})
    matched_by_group = Counter()
    aligned_by_group = defaultdict(list)
    workbook_by_code = {row["ins_code"]: row for row in audit["instrument_workbooks"] if row.get("ins_code")}
    # Reconstruct selected-to-group mapping from the audited instrument records.
    for code, workbook in workbook_by_code.items():
        group = None
        # The detailed Phase 0 report stores aligned rows with the declared group.
        for aligned in audit["price_and_shares"]["price_share_alignment"]:
            if aligned["ins_code"] == code:
                group = aligned["group_code"]
                aligned_by_group[group].append(aligned)
                matched_by_group[group] += 1
                break

    group_rows = []
    for group, total_eligible in sorted(eligible.items()):
        matched = aligned_by_group.get(group, [])
        dates = [d for item in matched for d in (item["first_aligned_date"], item["last_aligned_date"]) if d]
        group_rows.append({
            "group_code": group,
            "eligible_instruments_in_classification_snapshot": total_eligible,
            "matched_selected_instruments": matched_by_group[group],
            "selected_sample_coverage_pct": round(100 * matched_by_group[group] / total_eligible, 4) if total_eligible else None,
            "aligned_instrument_count": len(matched),
            "earliest_aligned_date": min(dates) if dates else "",
            "latest_aligned_date": max(dates) if dates else "",
            "sector_cap_price_status": "incomplete",
            "sector_equal_price_status": "incomplete",
            "sector_cap_total_return_status": "not_supported",
            "sector_equal_total_return_status": "not_supported",
            "price_index_status": "incomplete",
            "total_return_index_status": "not_supported",
            "status_reason": "Selected sample is not a complete group universe and lacks effective-dated membership, official-close certification and validated dividend coverage.",
        })

    reconciliation = audit["reconciliation"]
    reconciliation_rows = [
        {"category": "classified_eligible_instruments", "count": reconciliation["classified_instrument_count"], "interpretation": "Current classification snapshot; not historical membership."},
        {"category": "selected_workbooks_matched_to_classification", "count": reconciliation["matched_classified_workbooks"], "interpretation": "Selected sample only."},
        {"category": "classified_instruments_outside_selected_sample", "count": reconciliation["classified_instruments_not_in_selected_workbooks"], "interpretation": "Not present among selected workbooks."},
        {"category": "selected_workbooks_not_in_eligible_classification", "count": len(reconciliation["selected_workbooks_not_in_eligible_classification"]), "interpretation": "Selected workbooks absent from declared eligible lists."},
    ]

    quality_rows = []
    for code, workbook in sorted(workbook_by_code.items()):
        quality_rows.append({
            "ins_code": code, "symbol": workbook.get("symbol", ""),
            "price_observation_count": len(workbook.get("price_dates", [])),
            "share_observation_count": len(workbook.get("share_dates", [])),
            "corporate_action_rows": workbook.get("corporate_action_rows", 0),
            "price_semantics": "valuation_price_not_certified_official_close",
            "share_history_semantics": "dated_observations_not_complete_daily_ledger",
            "membership_history": "not_present",
            "dividend_coverage": "not_validated",
            "trading_state_support": "not_present_in_PriceObservation_contract",
            "severity": "blocking_for_official_index_validation",
        })
    quality_rows.extend([
        {"ins_code": "", "symbol": "", "price_observation_count": "", "share_observation_count": "",
         "corporate_action_rows": audit["corporate_actions"]["rows_in_matched_workbooks"],
         "price_semantics": "source_workbook_prices", "share_history_semantics": "source_workbook_observations",
         "membership_history": "effective_dated_history_not_proven", "dividend_coverage": "cash_dividend_ledger_not_confirmed",
         "trading_state_support": "not_present_in_PriceObservation_contract",
         "severity": "blocking_for_total_return_and_official_comparison"},
    ])

    continuity_rows = []
    for group, instruments in sorted(aligned_by_group.items()):
        for item in instruments:
            continuity_rows.append({
                "group_code": group, "ins_code": item["ins_code"], "symbol": item["symbol"],
                "aligned_observation_count": item["aligned_date_count"],
                "first_aligned_date": item["first_aligned_date"] or "",
                "last_aligned_date": item["last_aligned_date"] or "",
                "expected_trading_sessions": "",
                "missing_trading_sessions": "",
                "completeness_pct": "",
                "status": "observed_overlap_only",
                "note": "No authoritative trading calendar and no complete expected daily source series; session completeness is not inferable.",
            })

    action_rows = [
        {"action_type": kind, "row_count": count, "dataset_global_verification_status_counts": json.dumps(audit["corporate_actions"]["verification_status_counts"], ensure_ascii=False),
         "normalized_financial_semantics": "not_verified", "calculation_eligibility": "excluded"}
        for kind, count in sorted(audit["corporate_actions"]["action_type_counts"].items())
    ]
    anomalies = [
        {"anomaly_id": "DATASET-001", "classification": "incomplete_evidence", "severity": "blocking",
         "evidence": "Selected workbook sample is not the complete eligible universe.", "affected_scope": "all groups", "resolution": "Obtain full dated group universe and price/share history."},
        {"anomaly_id": "DATASET-002", "classification": "incomplete_evidence", "severity": "blocking",
         "evidence": "holdings_history.price is a valuation price, not independently certified exchange close.", "affected_scope": "all price index series", "resolution": "Obtain independently verified official close observations."},
        {"anomaly_id": "DATASET-003", "classification": "incomplete_evidence", "severity": "blocking",
         "evidence": "Current classification snapshot does not contain effective-dated group membership.", "affected_scope": "historical group series", "resolution": "Obtain effective-dated membership and listing/delisting history."},
        {"anomaly_id": "DATASET-004", "classification": "incomplete_evidence", "severity": "blocking",
         "evidence": "No validated complete cash-dividend ledger or reinvestment convention is established.", "affected_scope": "both total-return variants", "resolution": "Obtain verified ex-date, per-share cash amount, entitlement and source provenance."},
        {"anomaly_id": "DATASET-005", "classification": "incomplete_evidence", "severity": "blocking",
         "evidence": "Dated shares observations do not prove a complete daily issued-share ledger.", "affected_scope": "cap-weighted variants", "resolution": "Obtain effective-dated issued-share history."},
        {"anomaly_id": "DATASET-006", "classification": "methodology_difference", "severity": "high",
         "evidence": "Official benchmark methodology, divisor/free-float treatment and benchmark constituent history have not been aligned.", "affected_scope": "official benchmark comparison", "resolution": "Record benchmark methodology and align universe, divisor, base and corporate actions before comparing."},
        {"anomaly_id": "DATASET-007", "classification": "incomplete_evidence", "severity": "high",
         "evidence": "PriceObservation has no explicit trading_state or suspension interval; an unchanged valuation price cannot be distinguished from a genuine zero-return session or stale price.",
         "affected_scope": "all index variants on halted instruments", "resolution": "Add verified trading-state/suspension intervals and an explicit carry-forward/resumption policy; retain stale-price exposure diagnostics."},
    ]

    benchmark = {
        "status": "not_compared",
        "official_reference_observations": 0,
        "source_dataset_status": "official_tsetmc_published_instrument_records_selected_sample",
        "phase4_implementation_gate": "pass_with_limitations",
        "reason": "The pinned workbooks are selected TSETMC-published instrument records and are used for real-data audit/integration validation. They do not contain official index-level benchmark observations; no index levels are fabricated or inferred.",
        "benchmark_targets": [
            {"key": "tedpix", "name": "TSETMC main market index", "source_requirement": "source=tsetmc"},
            {"key": "equal_weight", "name": "TSETMC equal-weight market index", "source_requirement": "source=tsetmc"},
            {"key": "TSETMC industry index identifiers", "name": "Official industry indices where listed in the TSETMC index catalogue", "source_requirement": "source=tsetmc"}
        ],
        "supported_official_reference_routes": [
            {"source": "TSETMC Members Chart API", "endpoint": "https://members.tsetmc.com/tsev2/chart/data/IndexFinancial.aspx?i={index_code}&t=ph", "use": "TSETMC index-history chart endpoint; index identifier and returned field schema must be captured with retrieval timestamp."},
            {"source": "TSETMC CDN Index API", "endpoint": "https://cdn.tsetmc.com/api/Index/GetIndexB1LastAll/All/1", "use": "Do not rely on this route as the primary source without a live availability check; current community endpoint documentation marks IndexB1LastAll deprecated/empty and reports CDN geo-blocking outside Iran."},
            {"source": "TSETMC-published index history via Fundai documentation", "endpoint": "https://fundai.ir/api/data/v1/indexes/ and /indexes/{index}/history/", "use": "The provider documents source=tsetmc for exchange-published series, including tedpix, equal_weight and TSETMC industry identifiers. History calls require an API key and may consume credits; do not use source=fundai industry calculations as official TSETMC benchmarks."}
        ],
        "methodology_gate": "not_passed",
        "required_alignment": ["index type", "base date/value", "price vs total return", "universe", "historical membership", "share counts", "free-float", "divisor", "corporate actions", "trading calendar"],
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "group_coverage.csv", group_rows, list(group_rows[0]) if group_rows else ["group_code"])
    write_csv(output_dir / "universe_reconciliation.csv", reconciliation_rows, ["category", "count", "interpretation"])
    write_csv(output_dir / "data_quality.csv", quality_rows, ["ins_code", "symbol", "price_observation_count", "share_observation_count", "corporate_action_rows", "price_semantics", "share_history_semantics", "membership_history", "dividend_coverage", "trading_state_support", "severity"])
    write_csv(output_dir / "historical_continuity.csv", continuity_rows, ["group_code", "ins_code", "symbol", "aligned_observation_count", "first_aligned_date", "last_aligned_date", "expected_trading_sessions", "missing_trading_sessions", "completeness_pct", "status", "note"])
    write_csv(output_dir / "corporate_action_validation.csv", action_rows, ["action_type", "row_count", "dataset_global_verification_status_counts", "normalized_financial_semantics", "calculation_eligibility"])
    write_csv(output_dir / "benchmark_comparison.csv", [{
        "benchmark_name": "TSETMC official market/equal-weight/industry references",
        "comparison_status": "not_compared",
        "official_reference_observations": 0,
        "matching_sessions": "",
        "daily_return_mae": "",
        "daily_return_rmse": "",
        "daily_return_correlation": "",
        "maximum_absolute_daily_return_difference": "",
        "maximum_absolute_cumulative_return_divergence": "",
        "reason": benchmark["reason"],
    }], ["benchmark_name", "comparison_status", "official_reference_observations", "matching_sessions", "daily_return_mae", "daily_return_rmse", "daily_return_correlation", "maximum_absolute_daily_return_difference", "maximum_absolute_cumulative_return_divergence", "reason"])
    write_csv(output_dir / "anomaly_register.csv", anomalies, ["anomaly_id", "classification", "severity", "evidence", "affected_scope", "resolution"])
    (output_dir / "benchmark_metrics.json").write_text(json.dumps(benchmark, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "reproducibility_report.json").write_text(json.dumps({
        "methodology_version": "1.2",
        "input_dataset_repository": "ITMAhDIK/tsetmc-affinity-test-data",
        "input_dataset_revision": dataset_revision,
        "input_dataset_tree_sha": "f158113e0324ff587152972042927a776ca151a2",
        "input_audit_version": audit["audit_version"],
        "input_snapshot_fingerprint": "git-tree-sha1:f158113e0324ff587152972042927a776ca151a2",
        "note": "The immutable Git tree identifies the exact selected workbook repository snapshot. It is a repository-level content identifier, not a row-level hash of parsed or normalized records; production historical rebuild equivalence remains unverified.",
        "production_database_touched": False,
        "isolated_read_only_audit": True,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = [
        "# Sector Index Phase 4 — Validation Summary", "",
        f"- Generated at (UTC): {datetime.now(timezone.utc).isoformat()}",
        f"- Dataset revision: `{dataset_revision}`",
        "- Production database modified: **No**",
        "- Phase 4 implementation gate: **PASS WITH LIMITATIONS** (independent math checks and pinned official TSETMC selected-workbook audit; see separate blockers below)",
        "- Source data: **official TSETMC-published instrument records**, selected sample (not the full exchange universe)",
        "- Official index-level benchmark status: **not compared** (the workbooks do not contain official market/industry index-level series)",
        "- Price-series status: **incomplete** for all groups (selected workbook sample is not the full universe)",
        "- Total-return status: **not supported** (validated complete dividend ledger absent)",
        "- Suspension-state status: **incomplete** (PriceObservation has no explicit trading_state/suspension field)",
        "",
        "## Phase 0 sample audit", "",
        f"- Instrument workbooks scanned: {audit['inventory']['instrument_workbook_count']}",
        f"- Classified eligible instruments: {reconciliation['classified_instrument_count']}",
        f"- Selected workbooks matched: {reconciliation['matched_classified_workbooks']}",
        f"- Classified instruments outside sample: {reconciliation['classified_instruments_not_in_selected_workbooks']}",
        f"- Selected workbooks outside eligible classification: {len(reconciliation['selected_workbooks_not_in_eligible_classification'])}",
        "",
        "## Interpretation", "",
        "The selected source workbooks are official TSETMC-published instrument records; their provenance is not the blocker. This run validates the selected sample and independent calculation harness. It does not certify exchange-wide index levels: the sample is not the complete universe and contains no official index-level benchmark series. No official benchmark observations are fabricated; no missing price, share, membership or dividend records are imputed.",
        "",
        "## Required next inputs", "",
        "1. Official TSETMC daily index CSVs (index identifier, retrieval timestamp, date, close value).",
        "2. Matching official index methodology and constituent universe/history.",
        "3. Verified daily closing prices and effective-dated shares/membership for the exact comparison universe.",
        "4. Verified corporate-action and cash-dividend ledger for total-return validation.",
        "5. Effective-dated TSETMC trading-state/suspension intervals and official halt/resumption treatment.",
    ]
    (output_dir / "validation_summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    return {"audit": audit, "benchmark": benchmark, "group_count": len(group_rows), "report_dir": str(output_dir)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset_dir")
    parser.add_argument("--output", default="reports/sector_index_validation")
    parser.add_argument("--dataset-revision", default="d6ea5a653bdb33725631d3c1e3aa4f3810ec8667")
    args = parser.parse_args()
    result = build_reports(Path(args.dataset_dir), Path(args.output), args.dataset_revision)
    print(json.dumps({
        "group_count": result["group_count"],
        "benchmark_status": result["benchmark"]["status"],
        "report_dir": result["report_dir"],
        "production_database_touched": False,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
