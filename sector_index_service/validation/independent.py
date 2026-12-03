"""Independent reference calculations and benchmark-comparison utilities.

This module intentionally has no imports from sector_index_service.engine.
It is an audit implementation, not a second production calculation path.
"""
from __future__ import annotations

import math
from decimal import Decimal
from statistics import mean, stdev
from typing import Mapping


class ValidationInputError(ValueError):
    pass


def _finite_decimal(value, label: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except Exception as exc:
        raise ValidationInputError(f"{label} is not numeric") from exc
    if not result.is_finite():
        raise ValidationInputError(f"{label} must be finite")
    return result


def independent_weighted_return(
    constituent_returns: Mapping[str, float],
    prior_market_values: Mapping[str, float],
) -> float:
    """Reference one-period cap-weighted return from prior market values."""
    if not constituent_returns or set(constituent_returns) != set(prior_market_values):
        raise ValidationInputError("returns and prior market values must have identical non-empty keys")
    returns = {key: _finite_decimal(value, f"return[{key}]") for key, value in constituent_returns.items()}
    weights = {key: _finite_decimal(value, f"market_value[{key}]") for key, value in prior_market_values.items()}
    if any(value < 0 for value in weights.values()):
        raise ValidationInputError("prior market values cannot be negative")
    denominator = sum(weights.values(), Decimal("0"))
    if denominator <= 0:
        raise ValidationInputError("prior market value sum must be positive")
    numerator = sum((returns[key] * weights[key] for key in sorted(returns)), Decimal("0"))
    return float(numerator / denominator)


def independent_equal_weight_return(constituent_returns: Mapping[str, float]) -> float:
    """Reference one-period arithmetic equal-weighted return."""
    if not constituent_returns:
        raise ValidationInputError("returns cannot be empty")
    values = [_finite_decimal(v, "constituent return") for v in constituent_returns.values()]
    return float(sum(values, Decimal("0")) / Decimal(len(values)))


def audit_index_rows(rows, *, tolerance: float = 1e-9) -> dict:
    """Check level/return/divisor invariants without invoking the production engine."""
    ordered = sorted(rows, key=lambda row: str(row["date"]))
    dates = [str(row["date"]) for row in ordered]
    if len(dates) != len(set(dates)):
        raise ValidationInputError("duplicate index dates")
    errors = []
    for index, row in enumerate(ordered):
        level = float(row["value"])
        if not math.isfinite(level) or level <= 0:
            errors.append({"date": dates[index], "code": "invalid_level"})
        count = row.get("constituent_count")
        if count is not None and int(count) <= 0:
            errors.append({"date": dates[index], "code": "invalid_constituent_count"})
        divisor = row.get("divisor")
        if divisor is not None and (not math.isfinite(float(divisor)) or float(divisor) <= 0):
            errors.append({"date": dates[index], "code": "invalid_divisor"})
        daily_return = row.get("daily_return")
        if index == 0:
            if daily_return is not None:
                errors.append({"date": dates[index], "code": "base_return_must_be_null"})
        elif daily_return is not None:
            expected = level / float(ordered[index - 1]["value"]) - 1.0
            if not math.isfinite(float(daily_return)) or abs(float(daily_return) - expected) > tolerance:
                errors.append({"date": dates[index], "code": "level_return_reconciliation"})
    return {
        "row_count": len(ordered),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "duplicate_dates": 0,
        "error_count": len(errors),
        "errors": errors,
        "passed": bool(ordered) and not errors,
    }


def _correlation(left: list[float], right: list[float]):
    if len(left) < 2:
        return None
    left_mean, right_mean = mean(left), mean(right)
    left_var = sum((x - left_mean) ** 2 for x in left)
    right_var = sum((x - right_mean) ** 2 for x in right)
    if left_var <= 0 or right_var <= 0:
        return None
    covariance = sum((x - left_mean) * (y - right_mean) for x, y in zip(left, right))
    return covariance / math.sqrt(left_var * right_var)


def compare_index_series(calculated: Mapping[str, float], reference: Mapping[str, float]) -> dict:
    """Compare two index-level maps after rebasing to the first common date.

    Returns are computed only over consecutive common observations. The caller
    must establish that both series have comparable methodology before treating
    the metrics as a tracking-error assessment.
    """
    calc = {str(day): float(value) for day, value in calculated.items()}
    ref = {str(day): float(value) for day, value in reference.items()}
    for label, series in (("calculated", calc), ("reference", ref)):
        for day, value in series.items():
            if not math.isfinite(value) or value <= 0:
                raise ValidationInputError(f"{label} series has invalid value at {day}")
    common = sorted(set(calc) & set(ref))
    union = set(calc) | set(ref)
    if len(common) < 2:
        raise ValidationInputError("at least two common dates are required")
    base = common[0]
    calc_base, ref_base = calc[base], ref[base]
    calc_norm = {day: calc[day] / calc_base * 1000.0 for day in common}
    ref_norm = {day: ref[day] / ref_base * 1000.0 for day in common}
    calc_returns, ref_returns = [], []
    for previous, current in zip(common, common[1:]):
        calc_returns.append(calc[current] / calc[previous] - 1.0)
        ref_returns.append(ref[current] / ref[previous] - 1.0)
    differences = [a - b for a, b in zip(calc_returns, ref_returns)]
    cumulative_differences = [
        (calc_norm[day] / 1000.0 - 1.0) - (ref_norm[day] / 1000.0 - 1.0)
        for day in common
    ]
    absolute = [abs(value) for value in differences]
    return {
        "first_common_date": common[0],
        "last_common_date": common[-1],
        "matching_sessions": len(common),
        "calculated_only_sessions": len(set(calc) - set(ref)),
        "reference_only_sessions": len(set(ref) - set(calc)),
        "daily_return_observations": len(differences),
        "daily_return_correlation": _correlation(calc_returns, ref_returns),
        "daily_return_mae": mean(absolute) if absolute else None,
        "daily_return_rmse": math.sqrt(mean([value * value for value in differences])) if differences else None,
        "maximum_absolute_daily_return_difference": max(absolute) if absolute else None,
        "tracking_error_sample_std": stdev(differences) if len(differences) > 1 else None,
        "maximum_absolute_cumulative_return_divergence": max(abs(x) for x in cumulative_differences),
        "calculated_base_value": calc_base,
        "reference_base_value": ref_base,
        "normalized_base_value": 1000.0,
        "date_union_count": len(union),
        "comparison_note": "Metrics are descriptive only until index type, universe, weighting, divisor, corporate actions and calendar are methodologically aligned.",
    }
