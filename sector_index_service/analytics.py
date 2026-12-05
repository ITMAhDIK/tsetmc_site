"""Phase 7.1 per-member daily analytical input construction.

Rows are derived from the exact observation and membership snapshots consumed by
the index calculator. No source database is opened or modified here.
"""
from __future__ import annotations

from decimal import Decimal

from .engine.constituent_manager import active_constituents
from .engine.corporate_actions import actions_by_instrument_date
from .engine.total_return import constituent_return


_TOTAL_RETURN_VARIANTS = {
    "sector_cap_total_return",
    "sector_equal_total_return",
}


def build_member_daily_analytics(
    group_code, observations, constituents, series, *, actions=(),
    membership_provenance=None, tax_rate=Decimal("0"),
):
    """Build per-member returns consistent with each published index variant.

    Price-index rows use price returns; total-return-index rows include verified
    cash distributions using the same tax convention as the index calculation.
    Weights are always taken from the previous published close.
    """
    membership_provenance = membership_provenance or {}
    tax_rate = Decimal(str(tax_rate))
    if not tax_rate.is_finite() or tax_rate < 0 or tax_rate >= 1:
        raise ValueError("tax_rate must be finite and in [0,1)")
    by_day = {}
    for observation in observations:
        day_rows = by_day.setdefault(observation.date, {})
        if observation.ins_code in day_rows:
            raise ValueError(
                f"duplicate member observation {observation.date}/{observation.ins_code}"
            )
        day_rows[observation.ins_code] = observation
    days = sorted(by_day)
    action_map = actions_by_instrument_date(actions, total_return=False)
    members_by_day = {
        day: set(active_constituents(constituents, group_code, day))
        for day in days
    }
    membership_by_code = {}
    for member in constituents:
        if member.group_code == group_code:
            membership_by_code.setdefault(member.ins_code, []).append(member)

    output = []
    for index_id, index_rows in series.items():
        variant = index_id.rsplit(":", 1)[-1]
        is_total_return = variant in _TOTAL_RETURN_VARIANTS
        previous_weights = None
        previous_day = None
        for index_row in index_rows:
            day = index_row.date
            current_members = members_by_day.get(day, set())
            current_observations = by_day.get(day, {})
            for code in sorted(current_members):
                membership = next(
                    item for item in membership_by_code[code] if item.active_on(day)
                )
                provenance = membership_provenance.get(code, {})
                membership_source = str(provenance.get("source") or "unspecified")
                membership_confidence = str(provenance.get("confidence") or "unspecified")
                current = current_observations.get(code)
                prior = by_day.get(previous_day, {}).get(code) if previous_day else None
                prior_weight = (
                    previous_weights.get(code)
                    if previous_weights is not None else None
                )
                member_return = None
                if prior is not None and current is not None and prior_weight is not None:
                    member_return = float(constituent_return(
                        prior.close, current.close,
                        action_map.get((code, day), ()),
                        total_return=is_total_return,
                        tax_rate=tax_rate,
                    ))
                if previous_day is None:
                    quality = "base_observation"
                elif prior is None or current is None:
                    quality = "missing_member_observation"
                elif prior_weight is None:
                    quality = "missing_prior_weight"
                elif not current.source_reference or not prior.source_reference:
                    quality = "missing_price_source_provenance"
                elif membership_confidence not in {"verified", "source_confirmed"}:
                    quality = "membership_not_verified"
                else:
                    quality = "valid"
                output.append({
                    "index_id": index_id,
                    "date": day,
                    "ins_code": code,
                    "member_return": member_return,
                    "prior_weight": prior_weight,
                    "membership_valid_from": membership.valid_from,
                    "membership_valid_to": membership.valid_to,
                    "membership_source": membership_source,
                    "membership_confidence": membership_confidence,
                    "quality_status": quality,
                    "price_source_reference": (
                        current.source_reference if current is not None else ""
                    ),
                    "input_fingerprint": index_row.input_fingerprint,
                    "algorithm_version": index_row.algorithm_version,
                })
            previous_weights = index_row.weights or {}
            previous_day = day
    return output
