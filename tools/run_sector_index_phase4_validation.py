#!/usr/bin/env python3
"""Build Phase 4 read-only validation artifacts from the complete pinned workbook repository."""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from tools.audit_sector_index_testdata import audit_dataset
from sector_index_service.validation.independent import (
    ValidationInputError,
    calculate_member_price_index,
    compare_index_series,
    reconstruct_dated_share_history,
)
from sector_index_service.validation.methodology import (
    METHODOLOGY_FIELDS,
    assess_methodology_alignment,
)


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _member_instrument(row: dict) -> dict:
    nested = row.get("instrument")
    return nested if isinstance(nested, dict) else row


def _positive_number(value):
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return None
    return numeric if numeric > 0 else None


def _diagnostic_methodology(
    diagnostic: dict, *, index_type: str, weighting_method: str
) -> dict:
    """Describe the exact diagnostic methodology; never imply official parity."""
    return {
        "index_type": index_type,
        # The short-window diagnostic is rebased to its first common date;
        # that is not proof of the official index's historical base date/value.
        "base_date": None,
        "base_value": None,
        "comparison_window_start": diagnostic["first_date"],
        "comparison_base_value": diagnostic["base_value"],
        "return_basis": "price_return",
        "dividend_policy": "excluded_from_price_return_diagnostic",
        "member_universe": "fixed_current_official_membership_snapshot",
        "shares_basis": (
            "not_applicable" if weighting_method == "equal_weight"
            else "issued_shares" if weighting_method == "issued_share_market_cap"
            else "issued_shares_x_free_float_factor" if weighting_method == "free_float_market_cap"
            else diagnostic["weighting_basis"]
        ),
        "weighting_method": weighting_method,
        "adjustment_method": "daily_chain_linked_member_returns_without_official_divisor_replication",
        "corporate_action_policy": "not_applied_unverified",
        "suspension_policy": "synchronous_observed_closes_only_no_forward_fill",
        "price_basis": "TSETMC_relatedCompanyThirtyDayHistory_pClosing",
        "trading_calendar": "common_observed_member_dates_only",
        "source_reference": "internal://sector-index-validation/independent-method-v1",
    }


def _compare_official_industry_members(industry_data: dict) -> list[dict]:
    members_by_group = industry_data.get("official_sector_members", {})
    history_by_group = industry_data.get("related_company_thirty_day_history", {})
    official_histories = industry_data.get("official_industry_index_histories", {})
    member_details = industry_data.get("official_member_instrument_details", {})
    comparisons = []

    for group_code, member_rows in sorted(members_by_group.items()):
        member_codes = []
        shares = {}
        for row in member_rows:
            instrument = _member_instrument(row)
            code = str(instrument.get("insCode") or row.get("insCode") or "").strip()
            if not code:
                continue
            member_codes.append(code)
            detail = member_details.get(code, {})
            shares_value = (
                _positive_number(detail.get("shares_outstanding"))
                or _positive_number(instrument.get("zTitad"))
                or _positive_number(row.get("zTitad"))
            )
            if shares_value is not None:
                shares[code] = shares_value

        member_history = history_by_group.get(group_code, [])
        official = official_histories.get(group_code, {})
        official_series = {
            row["date"]: row["close"]
            for row in official.get("series", [])
            if row.get("date") and row.get("close") is not None
        }
        row = {
            "group_code": group_code,
            "official_index_code": official.get("index_code", ""),
            "official_index_members": len(set(member_codes)),
            "member_history_rows": len(member_history),
            "official_index_history_rows": len(official_series),
            "equal_weight_status": "not_calculated",
            "cap_weight_status": "not_available",
            "comparison_status": "insufficient_data",
            "reason": "",
        }
        unique_codes = sorted(set(member_codes))
        if not unique_codes or not member_history or len(official_series) < 2:
            row["reason"] = "Official member list, member price history or index history is insufficient"
            comparisons.append(row)
            continue

        try:
            equal_result = calculate_member_price_index(
                member_history,
                unique_codes,
                weights={code: 1.0 for code in unique_codes},
            )
            equal_metrics = compare_index_series(equal_result["series"], official_series)
            row.update({
                "equal_weight_status": "compared",
                "equal_weight_matching_sessions": equal_metrics["matching_sessions"],
                "equal_weight_daily_return_correlation": equal_metrics["daily_return_correlation"],
                "equal_weight_daily_return_mae": equal_metrics["daily_return_mae"],
                "equal_weight_max_cumulative_divergence": equal_metrics["maximum_absolute_cumulative_return_divergence"],
                "equal_weight_first_common_date": equal_metrics["first_common_date"],
                "equal_weight_last_common_date": equal_metrics["last_common_date"],
                "equal_methodology_alignment": assess_methodology_alignment(
                    _diagnostic_methodology(
                        equal_result, index_type="industry_price", weighting_method="equal_weight"
                    ),
                    industry_data.get("official_methodologies", {}).get(f"industry:{group_code}", {}),
                ),
            })
        except (ValidationInputError, KeyError, TypeError, ValueError) as exc:
            row["equal_weight_status"] = "insufficient_data"
            row["equal_weight_error"] = f"{type(exc).__name__}: {exc}"

        share_codes = {
            str(item.get("insCode") or item.get("ins_code") or "").strip()
            for item in member_history
            if _positive_number(item.get("zTitad") or item.get("shares_outstanding")) is not None
        }
        share_changes_by_code = industry_data.get("official_member_share_changes", {})
        dated_share_rows, share_reconstruction = reconstruct_dated_share_history(
            member_history, unique_codes, share_changes_by_code, shares
        )
        row.update({
            "share_change_event_count": share_reconstruction["event_count"],
            "dated_share_member_coverage_pct": round(
                share_reconstruction["coverage_ratio"] * 100, 4
            ),
            "share_history_reconstruction_status": (
                "complete" if share_reconstruction["complete"] else "incomplete"
            ),
            "share_history_rejected_member_count": len(
                share_reconstruction["rejected_members"]
            ),
        })
        try:
            if share_reconstruction["complete"]:
                cap_result = calculate_member_price_index(
                    member_history, unique_codes, share_history=dated_share_rows
                )
                cap_basis = "dated_issued_shares_from_official_share_change_events"
            elif set(unique_codes).issubset(share_codes):
                cap_result = calculate_member_price_index(
                    member_history, unique_codes, share_history=member_history
                )
                cap_basis = "dated_shares_from_member_history"
            elif set(unique_codes).issubset(shares):
                # Industry price indices use issued-share market value; free-float
                # is a separate published index family and is not substituted here.
                cap_result = calculate_member_price_index(
                    member_history, unique_codes, shares_outstanding=shares
                )
                cap_basis = (
                    "current_total_shares_from_instrument_identity"
                    if all(_positive_number(member_details.get(code, {}).get("shares_outstanding")) for code in unique_codes)
                    else "current_total_shares_from_indexCompany"
                )
            else:
                cap_result = None
                cap_basis = "unavailable"
            if cap_result is not None:
                cap_metrics = compare_index_series(cap_result["series"], official_series)
                row.update({
                    "cap_weight_status": "compared",
                    "cap_weighting_basis": cap_basis,
                    "cap_weight_matching_sessions": cap_metrics["matching_sessions"],
                    "cap_weight_daily_return_correlation": cap_metrics["daily_return_correlation"],
                    "cap_weight_daily_return_mae": cap_metrics["daily_return_mae"],
                    "cap_weight_max_cumulative_divergence": cap_metrics["maximum_absolute_cumulative_return_divergence"],
                    "cap_weight_first_common_date": cap_metrics["first_common_date"],
                    "cap_weight_last_common_date": cap_metrics["last_common_date"],
                    "cap_methodology_alignment": assess_methodology_alignment(
                        _diagnostic_methodology(
                            cap_result, index_type="industry_price", weighting_method="market_cap"
                        ),
                        industry_data.get("official_methodologies", {}).get(f"industry:{group_code}", {}),
                    ),
                })
        except (ValidationInputError, KeyError, TypeError, ValueError) as exc:
            row["cap_weight_status"] = "insufficient_data"
            row["cap_weight_error"] = f"{type(exc).__name__}: {exc}"

        row["comparison_status"] = (
            "cap_weighted_and_equal_weight_compared"
            if row["cap_weight_status"] == "compared" and row["equal_weight_status"] == "compared"
            else "equal_weight_diagnostic_only"
            if row["equal_weight_status"] == "compared"
            else "insufficient_data"
        )
        if not row["reason"]:
            row["reason"] = (
                "Diagnostic comparison uses the current official member snapshot and 30-day member history; "
                "effective-dated membership, issued-share history, corporate-action treatment and official divisor methodology still require confirmation"
            )
        comparisons.append(row)
    return comparisons



def _compare_official_market_indices(industry_data: dict) -> list[dict]:
    """Compare price-return candidates only with official price-return benchmarks.

    TEDPIX and the official equal-weight index are total-return benchmarks.
    They are deliberately not compared with price-only member returns while a
    complete dividend ledger and reinvestment convention are unavailable.
    """
    members_by_index = industry_data.get("official_market_index_members", {})
    history_by_index = industry_data.get("related_market_index_thirty_day_history", {})
    official_histories = industry_data.get("official_market_index_histories", {})
    details = industry_data.get("official_member_instrument_details", {})
    specs = (
        ("tedpix_total_return", "TEDPIX — price and cash-return benchmark",
         "market_cap_total_return", "tedpix", "total_return"),
        ("equal_weight_total_return", "Equal-weight total-return benchmark",
         "equal_weight_total_return", "equal_weight", "total_return"),
        ("price_weighted_issued_shares", "Official weighted price index — issued-share candidate",
         "issued_share_market_cap", "price_weighted", "price_return"),
        ("price_weighted_free_float_candidate", "Official weighted price index — free-float candidate",
         "free_float_market_cap", "price_weighted", "price_return"),
        ("price_equal_weight", "Official equal-weight price index",
         "equal_weight", "price_equal_weight", "price_return"),
    )
    comparisons = []
    for key, name, weighting, source_key, return_basis in specs:
        member_rows = members_by_index.get(source_key, [])
        codes = sorted({
            str(_member_instrument(item).get("insCode") or item.get("insCode") or "").strip()
            for item in member_rows
            if str(_member_instrument(item).get("insCode") or item.get("insCode") or "").strip()
        })
        member_history = history_by_index.get(source_key, [])
        official = official_histories.get(source_key, {})
        official_series = {
            row["date"]: row["close"]
            for row in official.get("series", [])
            if row.get("date") and row.get("close") is not None
        }
        row = {
            "index_key": key,
            "index_name": name,
            "official_index_key": source_key,
            "official_index_code": official.get("index_code", ""),
            "return_basis": return_basis,
            "weighting_method": weighting,
            "official_index_members": len(codes),
            "member_history_rows": len(member_history),
            "official_index_history_rows": len(official_series),
            "comparison_status": "insufficient_data",
            "weighting_status": "not_checked",
            "matching_sessions": 0,
            "daily_return_correlation": None,
            "daily_return_mae": None,
            "daily_return_rmse": None,
            "maximum_absolute_cumulative_return_divergence": None,
            "first_common_date": None,
            "last_common_date": None,
            "reason": "",
        }
        if not codes or not member_history or len(official_series) < 2:
            row["reason"] = "Official market membership, member history or published index history is insufficient"
            comparisons.append(row)
            continue

        official_methodology = industry_data.get("official_methodologies", {}).get(source_key, {})
        if return_basis == "total_return":
            row.update({
                "comparison_status": "not_compared_missing_dividend_ledger",
                "weighting_status": "not_available",
                "methodology_alignment": assess_methodology_alignment(
                    {
                        "index_type": "market_total_return",
                        "base_date": None,
                        "base_value": None,
                        "return_basis": "total_return",
                        "dividend_policy": "complete_dividend_ledger_unavailable",
                        "member_universe": None,
                        "shares_basis": None,
                        "weighting_method": weighting,
                        "adjustment_method": None,
                        "corporate_action_policy": None,
                        "suspension_policy": None,
                        "price_basis": None,
                        "trading_calendar": None,
                        "source_reference": "internal://sector-index-validation/total-return-not-computed",
                    },
                    official_methodology,
                ),
                "reason": (
                    "The official benchmark is total return. A price-only diagnostic is not comparable; "
                    "a complete effective-dated cash-dividend ledger, entitlement/ex-date rules and "
                    "reinvestment convention are not yet validated."
                ),
            })
            comparisons.append(row)
            continue

        try:
            if weighting == "equal_weight":
                diagnostic = calculate_member_price_index(
                    member_history, codes, weights={code: 1.0 for code in codes}
                )
            elif weighting == "issued_share_market_cap":
                dated_share_codes = {
                    str(item.get("insCode") or item.get("ins_code") or "").strip()
                    for item in member_history
                    if _positive_number(item.get("zTitad") or item.get("shares_outstanding")) is not None
                }
                if set(codes).issubset(dated_share_codes):
                    diagnostic = calculate_member_price_index(member_history, codes)
                else:
                    shares = {
                        code: _positive_number(details.get(code, {}).get("shares_outstanding"))
                        for code in codes
                    }
                    if any(value is None for value in shares.values()):
                        raise ValidationInputError(
                            "issued-share market value unavailable for one or more official price-index members"
                        )
                    diagnostic = calculate_member_price_index(
                        member_history, codes, shares_outstanding=shares
                    )
            else:
                shares = {}
                free_float = {}
                for code in codes:
                    detail = details.get(code, {})
                    share_count = _positive_number(detail.get("shares_outstanding"))
                    free_float_pct = _positive_number(detail.get("free_float_pct"))
                    if share_count is None or free_float_pct is None or free_float_pct > 100:
                        raise ValidationInputError(
                            f"free-float market value unavailable for official member {code}"
                        )
                    shares[code] = share_count
                    free_float[code] = free_float_pct / 100.0
                diagnostic = calculate_member_price_index(
                    member_history, codes,
                    shares_outstanding=shares,
                    free_float_factors=free_float,
                )
            metrics = compare_index_series(diagnostic["series"], official_series)
            row.update({
                "comparison_status": "diagnostic_compared_fixed_current_membership",
                "weighting_status": "candidate_computed_not_methodology_certified",
                "weighting_basis": diagnostic["weighting_basis"],
                "matching_sessions": metrics["matching_sessions"],
                "daily_return_correlation": metrics["daily_return_correlation"],
                "daily_return_mae": metrics["daily_return_mae"],
                "daily_return_rmse": metrics["daily_return_rmse"],
                "maximum_absolute_cumulative_return_divergence": metrics["maximum_absolute_cumulative_return_divergence"],
                "first_common_date": metrics["first_common_date"],
                "last_common_date": metrics["last_common_date"],
                "methodology_alignment": assess_methodology_alignment(
                    _diagnostic_methodology(
                        diagnostic,
                        index_type="market_price",
                        weighting_method=weighting,
                    ),
                    official_methodology,
                ),
                "reason": (
                    "Price-return diagnostic candidate only: current membership and short-window "
                    "share/free-float data do not establish historical membership, official base, "
                    "dividend policy, divisor or corporate-action alignment"
                ),
            })
        except (ValidationInputError, KeyError, TypeError, ValueError) as exc:
            row["weighting_status"] = "not_available" if weighting != "equal_weight" else "equal_weight_diagnostic_failed"
            row["reason"] = f"{type(exc).__name__}: {exc}"
        comparisons.append(row)
    return comparisons

def build_reports(
    dataset_dir: Path,
    output_dir: Path,
    dataset_revision: str,
    industry_classification_path: Path | None = None,
    dataset_tree_sha: str | None = None,
    audit_report_path: Path | None = None,
) -> dict:
    # Reuse the exact Phase 0 artifact produced earlier in the same CI job.
    # This avoids reopening and parsing every XLSX workbook a second time.
    if audit_report_path is not None:
        audit = json.loads(audit_report_path.read_text(encoding="utf-8"))
    else:
        audit = audit_dataset(dataset_dir, minimum_workbooks=240)
    if not audit["acceptance"]["phase0_dataset_gate_pass"]:
        raise SystemExit("Phase 0 selected-dataset audit failed; Phase 4 report not certified")
    if industry_classification_path is None or not industry_classification_path.is_file():
        raise SystemExit("Official cSecVal industry classification is required; cgrValCot is a market group, not an industry")
    industry_data = json.loads(industry_classification_path.read_text(encoding="utf-8"))
    if industry_data.get("status") != "pass":
        raise SystemExit("Official TSETMC industry classification fetch did not pass its coverage gate")
    industry_instruments = industry_data.get("instruments", {})
    official_catalogue = {
        str(item.get("sector_code") or "").strip(): item
        for item in industry_data.get("official_index_catalogue", [])
    }
    official_histories = industry_data.get("official_industry_index_histories", {})
    industry_names = {
        code: str(item.get("sector_name_official") or "")
        for code, item in official_catalogue.items()
    }
    sector_counts = Counter()
    for item in industry_instruments.values():
        code = str(item.get("sector_code") or "").strip()
        name = str(item.get("sector_name") or "").strip()
        if code and name:
            industry_names.setdefault(code, name)
    # cSecVal identifies the sector; official_index_membership_counts is the
    # denominator for comparison with the exchange's actual industry indices.
    for official in industry_instruments.values():
        sector_code = str(official.get("sector_code") or "").strip()
        if sector_code:
            sector_counts[sector_code] += 1
    audit["classification"]["industry_group_member_counts"] = dict(sorted(sector_counts.items()))
    audit["classification"]["industry_group_count"] = len(sector_counts)
    for aligned in audit["price_and_shares"]["price_share_alignment"]:
        official = industry_instruments.get(aligned["ins_code"], {})
        aligned["market_group_code"] = aligned.get("market_group_code") or aligned.get("group_code", "")
        aligned["group_code"] = str(official.get("sector_code") or "").strip()
        aligned["official_index_sector_code"] = str(official.get("official_index_sector_code") or "").strip()
        aligned["official_index_member"] = bool(official.get("official_index_member"))
    if any(not row["group_code"] for row in audit["price_and_shares"]["price_share_alignment"]):
        raise SystemExit("A selected workbook is missing official cSecVal industry classification")

    eligible = industry_data.get("official_index_membership_counts", {})
    matched_by_group = Counter()
    aligned_by_group = defaultdict(list)
    workbook_by_code = {row["ins_code"]: row for row in audit["instrument_workbooks"] if row.get("ins_code")}
    # Reconstruct selected-to-group mapping from the audited instrument records.
    for code, workbook in workbook_by_code.items():
        for aligned in audit["price_and_shares"]["price_share_alignment"]:
            if aligned["ins_code"] == code:
                official_group = aligned.get("official_index_sector_code")
                if aligned.get("official_index_member") and official_group:
                    aligned_by_group[official_group].append(aligned)
                    matched_by_group[official_group] += 1
                break

    selected_classified_by_group = Counter()
    for code in workbook_by_code:
        official = industry_instruments.get(code, {})
        sector_code = str(official.get("sector_code") or "").strip()
        if sector_code:
            selected_classified_by_group[sector_code] += 1

    group_rows = []
    for group in sorted(set(eligible) | set(sector_counts)):
        total_eligible = int(eligible.get(group, 0))
        matched = aligned_by_group.get(group, [])
        dates = [d for item in matched for d in (item["first_aligned_date"], item["last_aligned_date"]) if d]
        official_index = official_catalogue.get(group, {})
        official_history = official_histories.get(group, {})
        index_published = bool(official_index)
        group_rows.append({
            "group_code": group,
            "industry_name": industry_names.get(group, ""),
            "official_index_published": index_published,
            "official_index_code": official_index.get("index_code", ""),
            "official_index_history_status": (
                official_history.get("history_status", "not_fetched")
                if index_published else "not_published"
            ),
            "official_index_observation_count": official_history.get("observation_count", 0),
            "official_index_member_count": total_eligible,
            "official_membership_status": (
                "available" if total_eligible > 0 else
                "empty_membership_snapshot" if index_published else
                "not_published"
            ),
            "selected_classified_instruments": selected_classified_by_group[group],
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
            "status_reason": (
                "No official industry index is published for this cSecVal group; the classified group is retained but excluded from official benchmark comparison."
                if not index_published else
                "The official index catalogue and history exist, but the current GetIndexCompany membership snapshot is empty; no constituent index is fabricated."
                if total_eligible == 0 else
                "Selected sample is not a complete group universe and lacks effective-dated membership, official-close certification and validated dividend coverage."
            ),
        })


    reconciliation = audit["reconciliation"]
    reconciliation_rows = [
        {"category": "classified_eligible_instruments", "count": reconciliation["classified_instrument_count"], "interpretation": "Current classification snapshot; not historical membership."},
        {"category": "selected_workbooks_matched_to_classification", "count": reconciliation["matched_classified_workbooks"], "interpretation": "Selected sample only."},
        {"category": "classified_instruments_outside_selected_sample", "count": reconciliation["classified_instruments_not_in_selected_workbooks"], "interpretation": "Not present among selected workbooks."},
        {"category": "selected_workbooks_not_in_eligible_classification", "count": len(reconciliation["selected_workbooks_not_in_eligible_classification"]), "interpretation": "Selected workbooks absent from declared eligible lists."},
    ]

    member_history_by_group = industry_data.get("related_company_thirty_day_history", {})
    quality_rows = []
    for code, workbook in sorted(workbook_by_code.items()):
        official = industry_instruments.get(code, {})
        official_group = str(official.get("official_index_sector_code") or "").strip()
        member_history = member_history_by_group.get(official_group, [])
        code_history = [
            row for row in member_history
            if str(row.get("insCode") or row.get("ins_code") or row.get("instrumentCode") or "").strip() == code
        ]
        official_share_observations = sum(
            1 for row in code_history
            if _positive_number(row.get("zTitad") or row.get("shares_outstanding")) is not None
        )
        quality_rows.append({
            "ins_code": code, "symbol": workbook.get("symbol", ""),
            "price_observation_count": len(workbook.get("price_dates", [])),
            "share_observation_count": len(workbook.get("share_dates", [])),
            "official_member_history_observations": len(code_history),
            "official_30_day_share_observations": official_share_observations,
            "corporate_action_rows": workbook.get("corporate_action_rows", 0),
            "price_semantics": "valuation_price_not_certified_official_close",
            "share_history_semantics": (
                "official_30_day_share_observations_available; full_historical_issued_share_ledger_not_proven"
                if official_share_observations else
                "workbook_dated_observations_not_complete_daily_ledger"
            ),
            "membership_history": (
                "no_official_index_published_for_cSecVal_group"
                if not official_group and official.get("sector_code") else
                "official_30_day_member_history_only; full_effective_dated_membership_not_proven"
                if code_history else
                "current_official_membership_snapshot_only; member_history_missing"
            ),
            "dividend_coverage": "not_validated",
            "trading_state_support": "explicit_engine_status_supported; historical_source_intervals_unavailable",
            "severity": (
                "informational_no_official_index_published"
                if not official_group and official.get("sector_code") else
                "blocking_for_official_index_validation"
            ),
        })
    quality_rows.extend([
        {"ins_code": "", "symbol": "", "price_observation_count": "", "share_observation_count": "",
         "official_member_history_observations": "", "official_30_day_share_observations": "",
         "corporate_action_rows": audit["corporate_actions"]["rows_in_matched_workbooks"],
         "price_semantics": "source_workbook_prices",
         "share_history_semantics": "official_30_day_share_observations_where_present; complete historical issued-share ledger not established",
         "membership_history": "official_30_day_member_history_available; full_effective_dated_history_not_proven",
         "dividend_coverage": "cash_dividend_ledger_not_confirmed",
         "trading_state_support": "explicit_engine_status_supported; historical_source_intervals_unavailable",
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
         "evidence": "Official current index membership and 30-day member history are available, but full effective-dated membership across the historical index series is not established.", "affected_scope": "historical group series", "resolution": "Obtain effective-dated membership and listing/delisting history beyond the 30-day API window."},
        {"anomaly_id": "DATASET-004", "classification": "incomplete_evidence", "severity": "blocking",
         "evidence": "No validated complete cash-dividend ledger or reinvestment convention is established.", "affected_scope": "both total-return variants", "resolution": "Obtain verified ex-date, per-share cash amount, entitlement and source provenance."},
        {"anomaly_id": "DATASET-005", "classification": "incomplete_evidence", "severity": "blocking",
         "evidence": "Official member history may expose issued-share observations for 30 days, but neither this window nor workbook observations prove a complete historical issued-share ledger.", "affected_scope": "cap-weighted variants", "resolution": "Obtain effective-dated issued-share and free-float history across the full comparison period."},
        {"anomaly_id": "DATASET-006", "classification": "methodology_difference", "severity": "high",
         "evidence": "Official benchmark methodology, divisor/free-float treatment and benchmark constituent history have not been aligned.", "affected_scope": "official benchmark comparison", "resolution": "Record benchmark methodology and align universe, divisor, base and corporate actions before comparing."},
        {"anomaly_id": "DATASET-007", "classification": "incomplete_evidence", "severity": "high",
         "evidence": "The calculation engine supports explicit suspension state, but the official source dataset does not provide complete historical suspension/resumption intervals.",
         "affected_scope": "all index variants on halted instruments", "resolution": "Obtain verified historical suspension/resumption intervals and map them to source-referenced carried-forward closes; retain stale-price exposure diagnostics."},
    ]

    benchmark_comparisons = _compare_official_industry_members(industry_data)
    market_benchmark_comparisons = _compare_official_market_indices(industry_data)
    cap_compared_groups = sum(row.get("cap_weight_status") == "compared" for row in benchmark_comparisons)
    equal_compared_groups = sum(row.get("equal_weight_status") == "compared" for row in benchmark_comparisons)
    market_compared_candidates = sum(
        row.get("comparison_status") == "diagnostic_compared_fixed_current_membership"
        for row in market_benchmark_comparisons
    )
    official_reference_observations = (
        sum(int(item.get("observation_count", 0)) for item in official_histories.values())
        + sum(
            int(item.get("observation_count", 0))
            for item in industry_data.get("official_market_index_histories", {}).values()
        )
    )
    benchmark_status = (
        "diagnostic_comparison_available"
        if cap_compared_groups or equal_compared_groups or market_compared_candidates
        else "reference_data_collected_not_compared"
        if official_reference_observations
        else "not_compared"
    )
    benchmark = {
        "status": benchmark_status,
        "official_reference_observations": official_reference_observations,
        "official_member_share_change_event_count": industry_data.get("official_member_share_change_event_count", 0),
        "official_member_share_change_fetch_success_count": industry_data.get("official_member_share_change_fetch_success_count", 0),
        "groups_with_complete_dated_share_reconstruction": sum(
            row.get("share_history_reconstruction_status") == "complete"
            for row in benchmark_comparisons
        ),
        "official_member_instrument_detail_count": industry_data.get("official_member_instrument_detail_count", 0),
        "official_member_share_count_coverage": industry_data.get("official_member_share_count_coverage", 0),
        "official_member_free_float_coverage": sum(
            1 for item in industry_data.get("official_member_instrument_details", {}).values()
            if _positive_number(item.get("free_float_pct")) is not None
            and _positive_number(item.get("free_float_pct")) <= 100
        ),
        "source_dataset_status": "official_tsetmc_index_membership_member_history_and_index_history",
        "phase4_implementation_gate": "blocked_pending_methodology_alignment",
        "reason": "Price-return diagnostics are compared only with official price-index series. TEDPIX and the official equal-weight index are total-return benchmarks and are not compared with price-only returns while a complete dividend ledger and reinvestment convention are unavailable. Issued-share and free-float candidates are reported separately for the weighted price index; neither is certified without an official methodology manifest. Historical membership, base/divisor adjustments, corporate actions and trading-state treatment also remain to be aligned.",
        "benchmark_targets": [
            {"key": "industry", "name": "Official TSETMC industry indices", "index_count": len(official_catalogue)},
            {"key": "tedpix_total_return", "name": "TEDPIX — price and cash-return benchmark", "index_code": "32097828799138957"},
            {"key": "equal_weight_total_return", "name": "Equal-weight total-return benchmark", "index_code": "67130298613737946"},
            {"key": "price_weighted_issued_shares", "name": "Weighted price index — issued-share candidate", "index_code": "5798407779416661"},
            {"key": "price_weighted_free_float_candidate", "name": "Weighted price index — free-float candidate", "index_code": "5798407779416661"},
            {"key": "price_equal_weight", "name": "Equal-weight price index", "index_code": "8384385859414435"},
        ],
        "comparison_counts": {
            "official_industry_groups": len(official_catalogue),
            "groups_with_equal_weight_diagnostic": equal_compared_groups,
            "groups_with_cap_weight_diagnostic": cap_compared_groups,
            "groups_with_any_comparison": sum(
                row.get("comparison_status") != "insufficient_data"
                for row in benchmark_comparisons
            ),
            "market_index_candidates_with_diagnostic_comparison": market_compared_candidates,
        },
        "industry_index_comparisons": benchmark_comparisons,
        "market_index_comparisons": market_benchmark_comparisons,
        "official_market_index_histories": industry_data.get("official_market_index_histories", {}),
        "official_industry_index_history_status": {
            code: {
                "index_code": row.get("index_code"),
                "history_status": row.get("history_status"),
                "observation_count": row.get("observation_count", 0),
                "first_date": row.get("first_date"),
                "last_date": row.get("last_date"),
                "member_count": row.get("member_count", 0),
                "member_history_count": row.get("member_history_count", 0),
            }
            for code, row in official_histories.items()
        },
        "supported_official_reference_routes": [
            {"source": "TSETMC CDN Index API", "endpoint": "https://cdn.tsetmc.com/api/Index/GetIndexB1LastAll/All/1", "use": "Official index catalogue and industry index identifiers."},
            {"source": "TSETMC CDN Index Membership API", "endpoint": "https://cdn.tsetmc.com/api/ClosingPrice/GetIndexCompany/{index_code}", "use": "Official current indexCompany membership, relatedCompanyThirtyDayHistory member prices and indexHistory published index levels."},
            {"source": "TSETMC CDN Instrument Identity API", "endpoint": "https://cdn.tsetmc.com/api/Instrument/GetInstrumentIdentity/{ins_code}", "use": "Official sector.cSecVal/lSecVal industry classification and current issued-share count; cgrValCot is a market group code."},
            {"source": "TSETMC CDN Instrument Info API", "endpoint": "https://cdn.tsetmc.com/api/Instrument/GetInstrumentInfo/{ins_code}", "use": "Cross-check current issued-share count and collect the current free-float percentage as a separate field."},
        ],
        "methodology_gate": "not_passed",
        "methodology_alignment": {
            "required_fields": list(METHODOLOGY_FIELDS),
            "official_methodology_manifest_count": len(industry_data.get("official_methodologies", {})),
            "comparison_status_counts": {
                status: sum(
                    item.get("methodology_alignment", {}).get("status") == status
                    for item in market_benchmark_comparisons
                )
                + sum(
                    item.get(f"{weight}_methodology_alignment", {}).get("status") == status
                    for item in benchmark_comparisons
                    for weight in ("equal", "cap")
                )
                for status in ("aligned", "mismatch", "unverified")
            },
            "status": (
                "aligned"
                if all(
                    item.get("methodology_alignment", {}).get("status") == "aligned"
                    for item in market_benchmark_comparisons
                ) and all(
                    item.get("equal_methodology_alignment", {}).get("status") == "aligned"
                    and item.get("cap_methodology_alignment", {}).get("status") == "aligned"
                    for item in benchmark_comparisons
                )
                else "blocked"
            ),
        },
        "required_alignment": list(METHODOLOGY_FIELDS),
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    write_csv(output_dir / "group_coverage.csv", group_rows, list(group_rows[0]) if group_rows else ["group_code"])
    write_csv(output_dir / "universe_reconciliation.csv", reconciliation_rows, ["category", "count", "interpretation"])
    write_csv(output_dir / "data_quality.csv", quality_rows, ["ins_code", "symbol", "price_observation_count", "share_observation_count", "official_member_history_observations", "official_30_day_share_observations", "corporate_action_rows", "price_semantics", "share_history_semantics", "membership_history", "dividend_coverage", "trading_state_support", "severity"])
    write_csv(output_dir / "historical_continuity.csv", continuity_rows, ["group_code", "ins_code", "symbol", "aligned_observation_count", "first_aligned_date", "last_aligned_date", "expected_trading_sessions", "missing_trading_sessions", "completeness_pct", "status", "note"])
    write_csv(output_dir / "corporate_action_validation.csv", action_rows, ["action_type", "row_count", "dataset_global_verification_status_counts", "normalized_financial_semantics", "calculation_eligibility"])
    benchmark_fields = [
        "group_code", "official_index_code", "official_index_members", "member_history_rows",
        "official_index_history_rows", "share_change_event_count",
        "dated_share_member_coverage_pct", "share_history_reconstruction_status",
        "share_history_rejected_member_count", "equal_weight_status", "equal_weight_matching_sessions",
        "equal_weight_daily_return_correlation", "equal_weight_daily_return_mae",
        "equal_weight_max_cumulative_divergence", "cap_weight_status", "cap_weighting_basis",
        "cap_weight_matching_sessions", "cap_weight_daily_return_correlation",
        "cap_weight_daily_return_mae", "cap_weight_max_cumulative_divergence",
        "equal_methodology_alignment_status", "cap_methodology_alignment_status",
        "comparison_status", "reason",
    ]
    benchmark_csv_rows = [
        row | {
            "equal_methodology_alignment_status": row.get("equal_methodology_alignment", {}).get("status", "unverified"),
            "cap_methodology_alignment_status": row.get("cap_methodology_alignment", {}).get("status", "unverified"),
        }
        for row in benchmark_comparisons
    ]
    write_csv(output_dir / "benchmark_comparison.csv", benchmark_csv_rows, benchmark_fields)
    market_benchmark_fields = [
        "index_key", "index_name", "official_index_key", "official_index_code",
        "return_basis", "weighting_method",
        "official_index_members", "member_history_rows", "official_index_history_rows",
        "comparison_status", "weighting_status", "weighting_basis", "matching_sessions",
        "daily_return_correlation", "daily_return_mae", "daily_return_rmse",
        "maximum_absolute_cumulative_return_divergence", "first_common_date",
        "last_common_date", "methodology_alignment_status", "reason",
    ]
    market_benchmark_csv_rows = [
        row | {
            "methodology_alignment_status": row.get("methodology_alignment", {}).get("status", "unverified")
        }
        for row in market_benchmark_comparisons
    ]
    write_csv(
        output_dir / "market_benchmark_comparison.csv",
        market_benchmark_csv_rows, market_benchmark_fields,
    )
    write_csv(output_dir / "anomaly_register.csv", anomalies, ["anomaly_id", "classification", "severity", "evidence", "affected_scope", "resolution"])
    (output_dir / "benchmark_metrics.json").write_text(json.dumps(benchmark, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "reproducibility_report.json").write_text(json.dumps({
        "methodology_version": "1.2",
        "input_dataset_repository": "ITMAhDIK/tsetmc-affinity-test-data",
        "input_dataset_revision": dataset_revision,
        "input_dataset_tree_sha": dataset_tree_sha,
        "input_audit_version": audit["audit_version"],
        "input_snapshot_fingerprint": f"git-tree-sha1:{dataset_tree_sha}" if dataset_tree_sha else None,
        "note": "The immutable Git tree identifies the exact complete workbook repository snapshot used for this run. It is a repository-level content identifier, not a row-level hash of parsed or normalized records; production historical rebuild equivalence remains unverified.",
        "production_database_touched": False,
        "isolated_read_only_audit": True,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = [
        "# Sector Index Phase 4 — Validation Summary", "",
        f"- Generated at (UTC): {datetime.now(timezone.utc).isoformat()}",
        f"- Dataset revision: `{dataset_revision}`",
        "- Production database modified: **No**",
        "- Phase 4 implementation gate: **BLOCKED** pending official index weighting and divisor methodology alignment",
        "- Industry classification: **official cSecVal/lSecVal** fetched from TSETMC; cgrValCot retained separately as market-group metadata",
        "- Source data: **all instrument workbooks in the pinned test-data repository** (not the full exchange universe)",
        f"- Official index-level benchmark status: **{benchmark['status']}** ({benchmark['comparison_counts']['groups_with_equal_weight_diagnostic']} industry equal-weight, {benchmark['comparison_counts']['groups_with_cap_weight_diagnostic']} industry cap-weight and {benchmark['comparison_counts']['market_index_candidates_with_diagnostic_comparison']} market-index weighting candidates computed)",
        "- Price-series status: **incomplete** for all groups (the repository is a test sample, not the full exchange universe)",
        "- Total-return status: **not supported** (validated complete dividend ledger absent)",
        "- Suspension-state status: **synthetic engine policy tested; historical source coverage incomplete** (verified suspension provenance is required for carry-forward observations)",
        "",
        "## Phase 0 complete repository audit", "",
        f"- Instrument workbooks scanned: {audit['inventory']['instrument_workbook_count']}",
        f"- Classified eligible instruments: {reconciliation['classified_instrument_count']}",
        f"- Repository workbooks matched to eligible official identities: {reconciliation['matched_classified_workbooks']}",
        f"- Eligible official instruments without a repository workbook: {reconciliation['classified_instruments_not_in_selected_workbooks']}",
        f"- Repository workbooks outside eligible classification: {len(reconciliation['selected_workbooks_not_in_eligible_classification'])}",
        "",
        "## Interpretation", "",
        "Every instrument workbook in the pinned repository is audited. Official industry index membership, 30-day constituent price histories and published index levels are collected from TSETMC. Independent equal-weight and available market-cap-weighted diagnostics are calculated against those official levels. The Phase 4 gate remains blocked until historical membership, official share-count/free-float basis, dividend policy, divisor adjustments, corporate actions and trading-state treatment are methodologically aligned. No missing observations are fabricated or imputed.",
        "",
        "## Required next inputs", "",
        "1. Official weighting/share-count basis (issued shares versus free float) and divisor adjustment rules for each market and industry index.",
        "2. Effective-dated index membership beyond the 30-day member-history window, plus historical issued-share counts and free-float factors where the official methodology requires them.",
        "3. Verified corporate-action adjustment factors and cash-dividend ledger for total-return validation.",
        "4. Effective-dated trading-state/suspension intervals and official halt/resumption treatment.",
    ]
    (output_dir / "validation_summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8")
    return {"audit": audit, "benchmark": benchmark, "group_count": len(group_rows), "report_dir": str(output_dir)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset_dir")
    parser.add_argument("--output", default="reports/sector_index_validation")
    parser.add_argument("--dataset-revision", default="d6ea5a653bdb33725631d3c1e3aa4f3810ec8667")
    parser.add_argument("--industry-classification", required=True)
    parser.add_argument("--dataset-tree-sha", required=True)
    parser.add_argument("--audit-report", type=Path)
    args = parser.parse_args()
    result = build_reports(
        Path(args.dataset_dir), Path(args.output), args.dataset_revision,
        Path(args.industry_classification), args.dataset_tree_sha, args.audit_report,
    )
    print(json.dumps({
        "group_count": result["group_count"],
        "benchmark_status": result["benchmark"]["status"],
        "phase4_implementation_gate": result["benchmark"]["phase4_implementation_gate"],
        "official_reference_observations": result["benchmark"]["official_reference_observations"],
        "report_dir": result["report_dir"],
        "production_database_touched": False,
    }, ensure_ascii=False, indent=2))
    if result["benchmark"]["status"] != "compared":
        raise SystemExit("Phase 4 remains blocked: member-price diagnostics are available, but official weights, divisor and historical-membership methodology are not yet aligned")


if __name__ == "__main__":
    main()
