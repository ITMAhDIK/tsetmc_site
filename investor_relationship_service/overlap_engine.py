"""Evidence-based co-investment network from dated disclosed positions.

This engine uses only stable canonical investor IDs and exact co-observation dates.
Its score is an evidence-strength index, never a probability or social-relationship claim.
"""
from __future__ import annotations

import itertools
import math
from collections import Counter, defaultdict
from datetime import date
from typing import Any, Iterable, Mapping

STABLE_SCHEMES = {"share_id", "holder_id"}
TRUSTED_IDENTITY_STATUSES = {
    "stable_source_share_id",
    "verified_same_source_row",
    "inferred_exact_match",
}
CORPORATE_ACTION_STATUSES = {
    "corporate_action",
    "source_corporate_action",
    "corporate_action_excluded",
}
ANOMALY_STATUSES = {
    "source_anomaly",
    "anomaly",
    "flagged_anomaly",
}
def _date(value: Any) -> date | None:
    if value is None:
        return None
    raw = str(value).strip().replace("/", "-")
    if len(raw) == 8 and raw.isdigit():
        raw = f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    try:
        return date.fromisoformat(raw[:10])
    except (TypeError, ValueError):
        return None


def _positive_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _company_key(
    ins_code: str,
    observed_date: date,
    family_memberships: Mapping[str, list[tuple[str, date | None, date | None]]],
) -> tuple[str, str | None]:
    for family_id, effective_from, effective_to in family_memberships.get(ins_code, []):
        if effective_from and observed_date < effective_from:
            continue
        if effective_to and observed_date > effective_to:
            continue
        return f"family:{family_id}", family_id
    return f"instrument:{ins_code}", None


def _rarity_weight(investor_population: int, company_prevalence: int) -> float:
    """Normalized inverse document frequency in [0, 1]; ubiquitous companies get 0."""
    if investor_population <= 1 or company_prevalence <= 0:
        return 0.0
    numerator = math.log((investor_population + 1) / (company_prevalence + 1))
    denominator = math.log(investor_population + 1)
    return max(0.0, min(1.0, numerator / denominator))


def _jaccard(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _weighted_jaccard(
    left: set[str],
    right: set[str],
    weights: Mapping[str, float],
) -> float:
    union = left | right
    denominator = sum(weights.get(key, 0.0) for key in union)
    if denominator <= 0:
        return 0.0
    numerator = sum(weights.get(key, 0.0) for key in left & right)
    return max(0.0, min(1.0, numerator / denominator))


def _score_components(
    *,
    weighted_jaccard: float,
    shared_dates: int,
    overlap_span_days: int,
    surprise_strength: float,
    sector_jaccard: float,
    company_rarity_weight: float,
) -> float:
    """Transparent, deterministic evidence-strength index before identity weighting."""
    date_recurrence = 1.0 - math.exp(-shared_dates / 4.0)
    date_spread = min(1.0, max(0.0, overlap_span_days) / 60.0)
    persistence = 0.65 * date_recurrence + 0.35 * date_spread
    return (
        0.50 * weighted_jaccard * company_rarity_weight
        + 0.30 * persistence
        + 0.15 * surprise_strength
        + 0.05 * sector_jaccard
    )


def _identity(row: Mapping[str, Any]) -> tuple[str, str, float] | None:
    key = str(row.get("investor_key") or "").strip()
    if ":" not in key:
        return None
    scheme, raw_id = key.split(":", 1)
    if scheme not in STABLE_SCHEMES:
        return None
    try:
        investor_id = int(raw_id)
    except (TypeError, ValueError, OverflowError):
        return None
    if investor_id <= 0:
        return None
    if str(row.get("id_scheme") or scheme).strip() != scheme:
        return None
    try:
        recorded_id = int(row.get("shareholder_id"))
    except (TypeError, ValueError, OverflowError):
        return None
    if recorded_id != investor_id:
        return None
    status = str(row.get("identity_status") or "").strip()
    if status not in TRUSTED_IDENTITY_STATUSES:
        return None
    confidence = _positive_number(row.get("identity_confidence"))
    if confidence is None or confidence > 1.0:
        return None
    return key, status, confidence


def _excluded_quality_status(row: Mapping[str, Any]) -> str | None:
    status = str(row.get("shares_change_status") or "").strip().lower()
    if status in CORPORATE_ACTION_STATUSES:
        return "corporate_action_flag"
    if status in ANOMALY_STATUSES or "anomal" in status:
        return "source_anomaly_flag"
    if status.startswith("corporate_action"):
        return "corporate_action_flag"
    return None


def build_co_investment_relationships(
    rows: Iterable[Mapping[str, Any]],
    *,
    eligible_instruments: Mapping[str, Mapping[str, Any]],
    family_memberships: Mapping[str, list[tuple[str, date | None, date | None]]] | None = None,
    corporate_action_dates: Mapping[str, set[date]] | None = None,
    as_of_date: date | str,
    min_common_companies: int = 2,
    min_shared_dates: int = 2,
    max_investors_per_company: int = 1500,
    max_candidate_pairs: int = 1_000_000,
    corporate_action_guard_days: int = 1,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any]]:
    """Build co-investment edges from exact same-date disclosed co-holdings.

    Non-observation is unknown: the algorithm never treats a missing row as a sale
    or a proof that a person did not hold an instrument.
    """
    cutoff = _date(as_of_date)
    if cutoff is None:
        raise ValueError("as_of_date must be a valid Gregorian date")
    if min_common_companies < 1 or min_shared_dates < 1:
        raise ValueError("minimum common companies and shared dates must be positive")
    if max_investors_per_company < 2 or max_candidate_pairs < 1:
        raise ValueError("candidate expansion limits are invalid")
    if corporate_action_guard_days < 0:
        raise ValueError("corporate_action_guard_days must be non-negative")

    memberships = family_memberships or {}
    action_dates = corporate_action_dates or {}
    company_date_members: dict[str, dict[date, dict[str, dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    company_investors: dict[str, set[str]] = defaultdict(set)
    company_sectors: dict[str, set[str]] = defaultdict(set)
    company_instruments: dict[str, set[str]] = defaultdict(set)
    investor_companies: dict[str, set[str]] = defaultdict(set)
    investor_dates: dict[str, set[date]] = defaultdict(set)
    investor_confidences: dict[str, list[float]] = defaultdict(list)
    investor_status_counts: dict[str, Counter[str]] = defaultdict(Counter)
    sector_conflicts: set[str] = set()

    metrics: Counter[str] = Counter()
    for row in rows:
        metrics["input_rows"] += 1
        ins_code = str(row.get("ins_code") or "").strip()
        universe_item = eligible_instruments.get(ins_code)
        if not ins_code or universe_item is None:
            metrics["excluded_out_of_scope_instrument"] += 1
            continue

        observed_date = _date(row.get("as_of_date"))
        if observed_date is None or observed_date > cutoff:
            metrics["excluded_invalid_or_future_date"] += 1
            continue
        identity = _identity(row)
        if identity is None:
            metrics["excluded_untrusted_identity"] += 1
            continue
        investor_key, identity_status, identity_confidence = identity

        shares = _positive_number(row.get("shares"))
        if shares is None:
            metrics["excluded_missing_or_nonpositive_shares"] += 1
            continue
        quality_reason = _excluded_quality_status(row)
        if quality_reason:
            metrics[f"excluded_{quality_reason}"] += 1
            continue

        guarded_action_dates = action_dates.get(ins_code, set())
        if any(
            abs((observed_date - action_date).days) <= corporate_action_guard_days
            for action_date in guarded_action_dates
        ):
            metrics["excluded_corporate_action_window"] += 1
            continue

        company_key, family_id = _company_key(ins_code, observed_date, memberships)
        member = company_date_members[company_key][observed_date].get(investor_key)
        if member is None:
            company_date_members[company_key][observed_date][investor_key] = {
                "identity_confidence": identity_confidence,
                "identity_status": identity_status,
                "instrument_codes": {ins_code},
                "source_observations": {
                    ins_code: {
                        "source_row_id": (
                            str(row["source_row_id"])
                            if row.get("source_row_id") is not None else None
                        ),
                        "source_id_scheme": str(row.get("source_id_scheme") or row.get("id_scheme") or ""),
                        "source_shareholder_id": row.get("source_shareholder_id", row.get("shareholder_id")),
                        "identity_status": identity_status,
                        "identity_confidence": identity_confidence,
                    }
                },
            }
            investor_companies[investor_key].add(company_key)
            investor_dates[investor_key].add(observed_date)
            confidence_index = len(investor_confidences[investor_key])
            investor_confidences[investor_key].append(identity_confidence)
            investor_status_counts[investor_key][identity_status] += 1
            company_investors[company_key].add(investor_key)
            company_date_members[company_key][observed_date][investor_key][
                "confidence_index"
            ] = confidence_index
        else:
            # Several verified equivalent share lines remain one economic-company
            # witness on a given date; they are not counted as independent companies.
            previous_confidence = member["identity_confidence"]
            member["identity_confidence"] = min(
                previous_confidence, identity_confidence
            )
            # Keep the witness-level status aligned with its weakest identity
            # evidence; source_observations below still retain every line's
            # original status and confidence.
            if (
                identity_confidence < previous_confidence
                or (
                    identity_confidence == previous_confidence
                    and identity_status == "inferred_exact_match"
                )
            ):
                member["identity_status"] = identity_status
            investor_confidences[investor_key][member["confidence_index"]] = (
                member["identity_confidence"]
            )
            investor_status_counts[investor_key][identity_status] += 1
            member["instrument_codes"].add(ins_code)
            member["source_observations"][ins_code] = {
                "source_row_id": (
                    str(row["source_row_id"])
                    if row.get("source_row_id") is not None else None
                ),
                "source_id_scheme": str(row.get("source_id_scheme") or row.get("id_scheme") or ""),
                "source_shareholder_id": row.get("source_shareholder_id", row.get("shareholder_id")),
                "identity_status": identity_status,
                "identity_confidence": identity_confidence,
            }
            metrics["collapsed_family_line_observations"] += 1

        company_instruments[company_key].add(ins_code)
        sector_code = str(
            row.get("sector_code") or universe_item.get("sector_code") or ""
        ).strip()
        if sector_code:
            company_sectors[company_key].add(sector_code)
        metrics["eligible_position_rows"] += 1

    for company_key, sector_codes in company_sectors.items():
        if len(sector_codes) > 1:
            sector_conflicts.add(company_key)
            company_sectors[company_key] = set()

    investor_keys = sorted(investor_companies)
    investor_population = len(investor_keys)
    if not investor_population:
        metrics["candidate_pairs"] = 0
        metrics["relationships"] = 0
        metrics["investors"] = 0
        return [], {}, dict(metrics)

    company_prevalence = {
        company_key: len(investors)
        for company_key, investors in company_investors.items()
    }
    rarity = {
        company_key: _rarity_weight(investor_population, prevalence)
        for company_key, prevalence in company_prevalence.items()
    }

    candidate_pairs: set[tuple[str, str]] = set()
    for company_key in sorted(company_investors):
        investors = sorted(company_investors[company_key])
        if len(investors) > max_investors_per_company:
            metrics["skipped_high_prevalence_companies"] += 1
            metrics["skipped_high_prevalence_pair_opportunities"] += (
                len(investors) * (len(investors) - 1) // 2
            )
            continue
        for left, right in itertools.combinations(investors, 2):
            candidate_pairs.add((left, right))
            if len(candidate_pairs) > max_candidate_pairs:
                raise RuntimeError(
                    "co-investment candidate-pair limit exceeded; refusing to publish "
                    "a silently truncated graph. Narrow the date window or raise the "
                    "explicit max_candidate_pairs safety limit."
                )

    metrics["candidate_pairs"] = len(candidate_pairs)
    metrics["investors"] = investor_population
    metrics["distinct_economic_companies"] = len(company_investors)
    metrics["company_sector_conflicts"] = len(sector_conflicts)
    metrics["identity_verified_rows"] = sum(
        counts["verified_same_source_row"] + counts["stable_source_share_id"]
        for counts in investor_status_counts.values()
    )
    metrics["identity_inferred_rows"] = sum(
        counts["inferred_exact_match"] for counts in investor_status_counts.values()
    )

    edges: list[dict[str, Any]] = []
    for investor_a, investor_b in sorted(candidate_pairs):
        portfolio_a = investor_companies[investor_a]
        portfolio_b = investor_companies[investor_b]
        common_keys = portfolio_a & portfolio_b
        company_evidence: list[dict[str, Any]] = []
        shared_dates_all: set[date] = set()
        weighted_common_mass = 0.0
        pair_confidence_values: list[float] = []
        pair_identity_statuses: list[str] = []

        for company_key in sorted(common_keys):
            dates_by_investor = company_date_members[company_key]
            shared_dates = sorted(
                observed
                for observed, members in dates_by_investor.items()
                if investor_a in members and investor_b in members
            )
            if not shared_dates:
                continue
            shared_dates_all.update(shared_dates)
            weight = rarity.get(company_key, 0.0)
            weighted_common_mass += weight
            for observed in shared_dates:
                member_a = dates_by_investor[observed][investor_a]
                member_b = dates_by_investor[observed][investor_b]
                pair_confidence_values.append(
                    min(
                        member_a["identity_confidence"],
                        member_b["identity_confidence"],
                    )
                )
                pair_identity_statuses.extend(
                    [member_a["identity_status"], member_b["identity_status"]]
                )
            codes = sorted(
                {
                    code
                    for observed in shared_dates
                    for investor_key in (investor_a, investor_b)
                    for code in dates_by_investor[observed][investor_key]["instrument_codes"]
                }
            )
            shared_observations = []
            for observed in shared_dates:
                member_a = dates_by_investor[observed][investor_a]
                member_b = dates_by_investor[observed][investor_b]
                shared_observations.append(
                    {
                        "date": observed.isoformat(),
                        "investor_a": {
                            "identity_status": member_a["identity_status"],
                            "identity_confidence": member_a["identity_confidence"],
                            "source_observations": [
                                {"ins_code": code, **member_a["source_observations"][code]}
                                for code in sorted(member_a["source_observations"])
                            ],
                        },
                        "investor_b": {
                            "identity_status": member_b["identity_status"],
                            "identity_confidence": member_b["identity_confidence"],
                            "source_observations": [
                                {"ins_code": code, **member_b["source_observations"][code]}
                                for code in sorted(member_b["source_observations"])
                            ],
                        },
                    }
                )
            sector_codes = sorted(company_sectors.get(company_key, set()))
            family_id = company_key.split(":", 1)[1] if company_key.startswith("family:") else None
            company_evidence.append(
                {
                    "company_key": company_key,
                    "family_id": family_id,
                    "instrument_codes": codes,
                    "sector_codes": sector_codes,
                    "shared_dates": [item.isoformat() for item in shared_dates],
                    "shared_observations": shared_observations,
                    "shared_date_count": len(shared_dates),
                    "first_shared_date": shared_dates[0].isoformat(),
                    "last_shared_date": shared_dates[-1].isoformat(),
                    "company_investor_prevalence": company_prevalence[company_key],
                    "rarity_weight": weight,
                }
            )

        common_company_count = len(company_evidence)
        shared_date_count = len(shared_dates_all)
        if (
            common_company_count < min_common_companies
            or shared_date_count < min_shared_dates
        ):
            continue

        portfolio_union = portfolio_a | portfolio_b
        weighted_union_mass = sum(rarity.get(key, 0.0) for key in portfolio_union)
        weighted_jaccard = (
            weighted_common_mass / weighted_union_mass if weighted_union_mass > 0 else 0.0
        )
        mean_common_company_rarity = (
            sum(rarity.get(key, 0.0) for key in common_keys) / len(common_keys)
            if common_keys else 0.0
        )

        sectors_a = {
            sector
            for company_key in portfolio_a
            for sector in company_sectors.get(company_key, set())
        }
        sectors_b = {
            sector
            for company_key in portfolio_b
            for sector in company_sectors.get(company_key, set())
        }
        common_sectors = sorted(sectors_a & sectors_b)
        sector_jaccard = _jaccard(sectors_a, sectors_b)

        # Use the actually observed economic-company universe for this graph window.
        # The full eligible exchange universe would inflate chance-lift when input
        # history coverage is incomplete.
        observed_universe_count = len(company_investors)
        expected_common = (
            len(portfolio_a) * len(portfolio_b) / max(1, observed_universe_count)
        )
        chance_lift = (common_company_count + 0.5) / (expected_common + 0.5)
        surprise_strength = (
            min(1.0, max(0.0, math.log(chance_lift) / math.log(10.0)))
            if chance_lift > 1.0
            else 0.0
        )

        first_shared = min(shared_dates_all)
        last_shared = max(shared_dates_all)
        span_days = (last_shared - first_shared).days
        persistence = 0.65 * (1.0 - math.exp(-shared_date_count / 4.0))
        persistence += 0.35 * min(1.0, span_days / 60.0)
        identity_confidence = (
            sum(pair_confidence_values) / len(pair_confidence_values)
            if pair_confidence_values
            else 0.0
        )
        base_strength = _score_components(
            weighted_jaccard=weighted_jaccard,
            shared_dates=shared_date_count,
            overlap_span_days=span_days,
            surprise_strength=surprise_strength,
            sector_jaccard=sector_jaccard,
            company_rarity_weight=mean_common_company_rarity,
        )
        score = max(0.0, min(100.0, 100.0 * base_strength * identity_confidence))
        evidence_confidence = identity_confidence
        evidence_confidence *= 1.0 - math.exp(-common_company_count / 2.0)
        evidence_confidence *= 1.0 - math.exp(-shared_date_count / 3.0)
        observed_date_denominator = min(
            len(investor_dates[investor_a]), len(investor_dates[investor_b])
        )
        shared_date_coverage = (
            shared_date_count / observed_date_denominator
            if observed_date_denominator
            else 0.0
        )

        edges.append(
            {
                "investor_a": investor_a,
                "investor_b": investor_b,
                "score": score,
                "evidence_confidence": evidence_confidence,
                "identity_confidence": identity_confidence,
                "common_company_count": common_company_count,
                "shared_company_date_count": sum(
                    item["shared_date_count"] for item in company_evidence
                ),
                "shared_observation_dates": shared_date_count,
                "shared_date_coverage_ratio": min(1.0, shared_date_coverage),
                "overlap_start_date": first_shared.isoformat(),
                "overlap_end_date": last_shared.isoformat(),
                "overlap_calendar_span_days": span_days,
                "portfolio_company_count_a": len(portfolio_a),
                "portfolio_company_count_b": len(portfolio_b),
                "weighted_company_jaccard": weighted_jaccard,
                "company_rarity_weight": mean_common_company_rarity,
                "expected_common_company_count": expected_common,
                "chance_lift": chance_lift,
                "chance_adjustment_strength": surprise_strength,
                "common_sector_count": len(common_sectors),
                "common_sector_codes": common_sectors,
                "sector_jaccard": sector_jaccard,
                "verified_or_direct_identity_evidence_count": sum(
                    1 for status in pair_identity_statuses
                    if status in {"stable_source_share_id", "verified_same_source_row"}
                ),
                "inferred_identity_evidence_count": sum(
                    1 for status in pair_identity_statuses
                    if status == "inferred_exact_match"
                ),
                "evidence": company_evidence,
            }
        )

    edges.sort(
        key=lambda item: (
            item["score"],
            item["common_company_count"],
            item["shared_observation_dates"],
            item["investor_a"],
            item["investor_b"],
        ),
        reverse=True,
    )

    nodes: dict[str, dict[str, Any]] = {}
    relationship_counts: Counter[str] = Counter()
    for edge in edges:
        relationship_counts[edge["investor_a"]] += 1
        relationship_counts[edge["investor_b"]] += 1

    for investor_key in investor_keys:
        scheme, raw_id = investor_key.split(":", 1)
        confidences = investor_confidences[investor_key]
        sectors = sorted(
            {
                sector
                for company_key in investor_companies[investor_key]
                for sector in company_sectors.get(company_key, set())
            }
        )
        nodes[investor_key] = {
            "investor_key": investor_key,
            "id_scheme": scheme,
            "shareholder_id": int(raw_id),
            "observed_company_count": len(investor_companies[investor_key]),
            "observed_date_count": len(investor_dates[investor_key]),
            "identity_confidence_mean": (
                sum(confidences) / len(confidences) if confidences else 0.0
            ),
            "identity_status_counts": dict(investor_status_counts[investor_key]),
            "sector_codes": sectors,
            "relationship_count": relationship_counts[investor_key],
        }

    metrics["relationships"] = len(edges)
    metrics["investors_with_relationships"] = sum(
        1 for node in nodes.values() if node["relationship_count"] > 0
    )
    metrics["unmatched_or_low_overlap_investors"] = (
        investor_population - metrics["investors_with_relationships"]
    )
    metrics["common_company_threshold"] = min_common_companies
    metrics["shared_date_threshold"] = min_shared_dates
    metrics["max_investors_per_company_candidate_source"] = max_investors_per_company
    metrics["max_candidate_pairs"] = max_candidate_pairs
    metrics["corporate_action_guard_days"] = corporate_action_guard_days
    return edges, nodes, dict(metrics)
