"""Strict methodology gate for official index benchmark comparisons."""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

METHODOLOGY_FIELDS = (
    "index_type",
    "base_date",
    "base_value",
    "return_basis",
    "dividend_policy",
    "member_universe",
    "shares_basis",
    "weighting_method",
    "adjustment_method",
    "corporate_action_policy",
    "suspension_policy",
    "price_basis",
    "trading_calendar",
)


def _present(value):
    return value is not None and value != "" and value != [] and value != {}


def _canonical(field, value):
    if field == "base_value":
        try:
            number = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("base_value must be numeric") from exc
        if not number.is_finite() or number <= 0:
            raise ValueError("base_value must be finite and positive")
        return str(number.normalize())
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def assess_methodology_alignment(calculated: dict, official: dict) -> dict:
    """Require every methodology dimension and a verified official source.

    Missing or unverified source evidence is never treated as an alignment.
    """
    if not isinstance(calculated, dict) or not isinstance(official, dict):
        raise ValueError("calculated and official methodology manifests must be objects")

    calculated_missing = [field for field in METHODOLOGY_FIELDS if not _present(calculated.get(field))]
    official_missing = [field for field in METHODOLOGY_FIELDS if not _present(official.get(field))]
    mismatches = []
    for field in METHODOLOGY_FIELDS:
        if field in calculated_missing or field in official_missing:
            continue
        left = _canonical(field, calculated[field])
        right = _canonical(field, official[field])
        if left != right:
            mismatches.append({
                "field": field,
                "calculated": calculated[field],
                "official": official[field],
            })

    official_evidence_verified = (
        official.get("verified") is True
        and bool(str(official.get("source_reference") or "").strip())
    )
    calculated_provenance_present = bool(
        str(calculated.get("source_reference") or "").strip()
    )
    if calculated_missing or official_missing or not official_evidence_verified or not calculated_provenance_present:
        status = "unverified"
    elif mismatches:
        status = "mismatch"
    else:
        status = "aligned"

    return {
        "status": status,
        "calculated_missing_fields": calculated_missing,
        "official_missing_fields": official_missing,
        "mismatches": mismatches,
        "official_evidence_verified": official_evidence_verified,
        "official_source_reference": official.get("source_reference"),
        "calculated_source_reference": calculated.get("source_reference"),
    }
