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


def _normalise_day(value) -> str:
    raw = str(value).strip()
    if len(raw) == 8 and raw.isdigit():
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    return raw[:10]


def calculate_member_price_index(
    member_history,
    member_codes,
    *,
    shares_outstanding: Mapping[str, float] | None = None,
    share_history=None,
    weights: Mapping[str, float] | None = None,
    free_float_factors: Mapping[str, float] | None = None,
    base_value: float = 1000.0,
) -> dict:
    """Independently chain-link a price index from official constituent closes.

    Missing daily closes are carried forward after each member's first valid
    close, matching the treatment of a suspended constituent with an unchanged
    exchange-published close. Membership is fixed to the supplied official
    indexCompany snapshot for this calculation window.
    """
    codes = sorted({str(code).strip() for code in member_codes if str(code).strip()})
    if not codes:
        raise ValidationInputError("official member list cannot be empty")
    if shares_outstanding is not None and share_history is not None:
        raise ValidationInputError("provide static shares or dated share history, not both")
    if weights is not None and (shares_outstanding is not None or share_history is not None):
        raise ValidationInputError("provide one weighting source only")
    if free_float_factors is not None and shares_outstanding is None:
        raise ValidationInputError("free-float factors require static shares outstanding")
    if free_float_factors is not None and share_history is not None:
        raise ValidationInputError("free-float factors cannot be combined with dated share history")

    prices: dict[str, dict[str, float]] = {code: {} for code in codes}
    for row in member_history:
        code = str(row.get("insCode") or row.get("ins_code") or row.get("instrumentCode") or "").strip()
        if code not in prices:
            continue
        day = _normalise_day(row.get("dEven") or row.get("date") or row.get("Date"))
        raw_price = row.get("pClosing")
        if raw_price is None:
            raw_price = row.get("close", row.get("price"))
        if not day:
            continue
        try:
            price = float(raw_price)
        except (TypeError, ValueError):
            continue
        if math.isfinite(price) and price > 0:
            prices[code][day] = price

    missing_price_members = [code for code in codes if not prices[code]]
    if missing_price_members:
        raise ValidationInputError(
            f"member price history missing for {len(missing_price_members)} official members"
        )

    share_rows = share_history
    if share_rows is None and shares_outstanding is None and weights is None:
        if any(row.get("zTitad") is not None or row.get("shares_outstanding") is not None for row in member_history):
            share_rows = member_history

    shares_by_day: dict[str, dict[str, float]] = {code: {} for code in codes}
    if share_rows is not None:
        for row in share_rows:
            code = str(row.get("insCode") or row.get("ins_code") or row.get("instrumentCode") or "").strip()
            if code not in shares_by_day:
                continue
            day = _normalise_day(row.get("dEven") or row.get("date") or row.get("Date"))
            raw_shares = row.get("zTitad")
            if raw_shares is None:
                raw_shares = row.get("shares_outstanding")
            try:
                value = float(raw_shares)
            except (TypeError, ValueError):
                continue
            if day and math.isfinite(value) and value > 0:
                shares_by_day[code][day] = value

    static_shares = None
    if shares_outstanding is not None:
        static_shares = {
            code: _finite_decimal(shares_outstanding.get(code), f"shares_outstanding[{code}]")
            for code in codes
        }
        if any(value <= 0 for value in static_shares.values()):
            raise ValidationInputError("shares outstanding must be positive for every official member")
        if free_float_factors is not None:
            factors = {
                code: _finite_decimal(free_float_factors.get(code), f"free_float_factors[{code}]")
                for code in codes
            }
            if any(value <= 0 or value > 1 for value in factors.values()):
                raise ValidationInputError("free-float factors must be in (0, 1]")
            static_shares = {
                code: static_shares[code] * factors[code]
                for code in codes
            }

    static_weights = None
    if weights is not None:
        static_weights = {
            code: _finite_decimal(weights.get(code), f"weight[{code}]")
            for code in codes
        }
        if any(value <= 0 for value in static_weights.values()):
            raise ValidationInputError("weights must be positive for every official member")

    first_dates = {code: min(prices[code]) for code in codes}
    start_date = max(first_dates.values())
    dates = sorted({day for code in codes for day in prices[code] if day >= start_date})
    if len(dates) < 2:
        raise ValidationInputError("at least two member-price dates are required")

    def latest_at_or_before(series: dict[str, float], day: str):
        candidates = [candidate for candidate in series if candidate <= day]
        if not candidates:
            return None
        return series[max(candidates)]

    last_prices = {
        code: latest_at_or_before(prices[code], start_date)
        for code in codes
    }
    if any(value is None for value in last_prices.values()):
        raise ValidationInputError("not all official members have a base-date close")

    last_shares = {}
    if share_rows is not None:
        for code in codes:
            last_shares[code] = latest_at_or_before(shares_by_day[code], start_date)
        if any(value is None for value in last_shares.values()):
            raise ValidationInputError("dated share history is incomplete for official members")
    elif static_shares is not None:
        last_shares = {code: float(value) for code, value in static_shares.items()}

    level = _finite_decimal(base_value, "base_value")
    if level <= 0:
        raise ValidationInputError("base value must be positive")
    result = {start_date: float(level)}
    stale_observations = 0
    member_observations = 0

    for day in dates[1:]:
        returns = {}
        prior_market_values = {}
        for code in codes:
            previous_price = last_prices[code]
            current_price = prices[code].get(day, previous_price)
            if day not in prices[code]:
                stale_observations += 1
            else:
                member_observations += 1
            returns[code] = current_price / previous_price - 1.0

            if last_shares:
                prior_market_values[code] = previous_price * last_shares[code]
            elif static_weights:
                prior_market_values[code] = float(static_weights[code])
            last_prices[code] = current_price

            if share_rows is not None:
                current_shares = shares_by_day[code].get(day)
                if current_shares is not None:
                    last_shares[code] = current_shares

        if prior_market_values:
            daily_return = independent_weighted_return(returns, prior_market_values)
        elif static_weights:
            daily_return = independent_weighted_return(returns, prior_market_values)
        else:
            daily_return = independent_equal_weight_return(returns)
        level *= _finite_decimal(1.0 + daily_return, f"daily_return[{day}]")
        result[day] = float(level)

    weighting = (
        "dated_shares_market_value"
        if share_rows is not None
        else "static_free_float_adjusted_market_value"
        if static_shares is not None and free_float_factors is not None
        else "static_shares_market_value"
        if static_shares is not None
        else "static_weights"
        if static_weights is not None
        else "equal_weight"
    )
    return {
        "series": result,
        "weighting_basis": weighting,
        "member_count": len(codes),
        "observation_count": len(result),
        "first_date": dates[0],
        "last_date": dates[-1],
        "stale_member_day_count": stale_observations,
        "observed_member_day_count": member_observations,
        "fixed_membership_snapshot": True,
        "base_value": float(base_value),
    }


def reconstruct_dated_share_history(
    member_history,
    member_codes,
    share_changes_by_code,
    current_shares,
):
    """Reconstruct issued shares on each official member-price date.

    The provider's share-change events are treated as a dated step function.
    A code is accepted only when the event chain is internally continuous and
    its final new-share count reconciles to the current instrument identity.
    """
    codes = sorted({str(code).strip() for code in member_codes if str(code).strip()})
    price_dates = {code: set() for code in codes}
    for row in member_history:
        code = str(row.get("insCode") or row.get("ins_code") or "").strip()
        if code not in price_dates:
            continue
        day = _normalise_day(row.get("dEven") or row.get("date") or row.get("Date"))
        if day:
            price_dates[code].add(day)

    output = []
    accepted = []
    rejected = {}
    event_counts = {}
    for code in codes:
        dates = sorted(price_dates[code])
        try:
            current = _finite_decimal(current_shares.get(code), f"current_shares[{code}]")
        except ValidationInputError:
            rejected[code] = "missing_current_shares_or_member_price_dates"
            continue
        if current <= 0 or not dates:
            rejected[code] = "missing_current_shares_or_member_price_dates"
            continue

        source = share_changes_by_code.get(code) or {}
        if source.get("status") != "ok":
            rejected[code] = "share_change_source_unavailable"
            continue
        events = []
        seen = set()
        for event in source.get("events", []):
            day = _normalise_day(event.get("dEven"))
            try:
                old = _finite_decimal(event.get("numberOfShareOld"), f"{code}.old_shares")
                new = _finite_decimal(event.get("numberOfShareNew"), f"{code}.new_shares")
            except ValidationInputError:
                continue
            if not day or old <= 0 or new <= 0:
                continue
            key = (day, old, new)
            if key not in seen:
                seen.add(key)
                events.append((day, old, new))
        events.sort(key=lambda item: item[0])
        event_counts[code] = len(events)

        by_day = {}
        ambiguous = False
        for day, old, new in events:
            if day in by_day and by_day[day] != (old, new):
                ambiguous = True
                break
            by_day[day] = (old, new)
        if ambiguous:
            rejected[code] = "multiple_distinct_share_changes_on_same_date"
            continue

        if events:
            for previous, following in zip(events, events[1:]):
                if abs(previous[2] - following[1]) > max(Decimal("0.01"), abs(previous[2]) * Decimal("1e-8")):
                    rejected[code] = "share_change_event_chain_discontinuity"
                    break
            if code in rejected:
                continue
            latest_new = events[-1][2]
            if abs(latest_new - current) > max(Decimal("0.01"), abs(current) * Decimal("1e-8")):
                rejected[code] = "latest_share_change_does_not_reconcile_to_current_identity"
                continue

        for day in dates:
            prior = [event for event in events if event[0] <= day]
            if prior:
                shares = prior[-1][2]
            elif events:
                shares = events[0][1]
            else:
                shares = current
            output.append({
                "insCode": code,
                "dEven": int(day.replace("-", "")),
                "zTitad": float(shares),
            })
        accepted.append(code)

    return output, {
        "member_count": len(codes),
        "accepted_member_count": len(accepted),
        "coverage_ratio": len(accepted) / len(codes) if codes else 0.0,
        "event_count": sum(event_counts.values()),
        "rejected_members": rejected,
        "complete": len(accepted) == len(codes) and bool(codes),
    }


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
