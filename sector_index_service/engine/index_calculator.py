"""Pure deterministic sector-index calculation core."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext

from ..models.index import IndexVariant, IndexValue
from .constituent_manager import active_constituents, validate_membership_intervals, rebalance_due
from .corporate_actions import actions_by_instrument_date
from .divisor_adjustment import adjust_divisor
from .market_cap import instrument_market_cap
from .equal_weight import weighted_return, normalize_weights, drift_weights
from .total_return import constituent_return

ALGORITHM_VERSION = "1.2"
PRICE_VARIANTS = (IndexVariant.SECTOR_CAP_PRICE, IndexVariant.SECTOR_EQUAL_PRICE)
ALL_VARIANTS = tuple(IndexVariant)


class IndexCalculationError(ValueError):
    """Invalid or incomplete calculation snapshot."""


class TotalReturnDataUnavailable(IndexCalculationError):
    """The selected data has no validated complete dividend coverage."""


@dataclass(frozen=True)
class PriceObservation:
    date: str
    ins_code: str
    close: float
    shares_outstanding: float
    group_code: str = ""
    trading_status: str = "trading"
    trading_status_source_ref: str = ""
    source_reference: str = ""

    def __post_init__(self):
        try:
            date.fromisoformat(self.date)
        except ValueError:
            raise ValueError("date must be Gregorian YYYY-MM-DD") from None
        if not self.ins_code:
            raise ValueError("ins_code is required")
        close = Decimal(str(self.close))
        shares = Decimal(str(self.shares_outstanding))
        if not close.is_finite() or not shares.is_finite():
            raise ValueError("price and shares must be finite")
        if close <= 0 or shares <= 0:
            raise ValueError("price and shares must be positive")
        if self.trading_status not in {"trading", "suspended"}:
            raise ValueError("trading_status must be trading or suspended")
        if self.trading_status == "suspended" and not self.trading_status_source_ref.strip():
            raise ValueError("suspended observations require a source reference")


@dataclass(frozen=True)
class CorporateActionCoverage:
    start_date: str
    end_date: str
    complete: bool
    validated: bool
    source_ref: str
    dividend_convention: str = "gross_cash_reinvested_at_ex_date_close"
    tax_rate: str = "0"

    def __post_init__(self):
        try:
            start = date.fromisoformat(self.start_date)
            end = date.fromisoformat(self.end_date)
        except ValueError:
            raise ValueError("coverage dates must be Gregorian YYYY-MM-DD") from None
        if end < start or not self.source_ref:
            raise ValueError("invalid corporate-action coverage interval or source")
        if self.dividend_convention != "gross_cash_reinvested_at_ex_date_close":
            raise ValueError("unsupported dividend convention")
        tax = Decimal(str(self.tax_rate))
        if not tax.is_finite() or tax < 0 or tax >= 1:
            raise ValueError("tax_rate must be finite and in [0,1)")


def _decimal(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise IndexCalculationError("non-finite numerical input")
    return result


def _index_id(group, variant):
    return f"{group}:{variant.value}"


def _fingerprint(group, observations, constituents, actions, base_date, base_value, coverage, rebalance_frequency):
    payload = {
        "algorithm_version": ALGORITHM_VERSION,
        "persisted_output_schema_version": "1.3",
        "group": group,
        "base_date": base_date,
        "base_value": str(base_value),
        "rebalance_frequency": rebalance_frequency,
        "observations": sorted(
            [[x.date, x.ins_code, str(x.close), str(x.shares_outstanding), x.group_code,
              x.trading_status, x.trading_status_source_ref, x.source_reference]
             for x in observations]
        ),
        "constituents": sorted(
            [[x.ins_code, x.group_code, x.valid_from, x.valid_to] for x in constituents]
        ),
        "actions": sorted(
            [[x.action_id, x.ins_code, x.effective_date, x.action_type.value,
              str(x.share_ratio_new_over_old), str(x.cash_dividend_per_share), str(x.rights_value_per_share), x.verified]
             for x in actions]
        ),
        "coverage": None if coverage is None else [
            coverage.start_date, coverage.end_date, coverage.complete,
            coverage.validated, coverage.source_ref, coverage.dividend_convention,
            str(coverage.tax_rate),
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _validate_tr_coverage(coverage, first_date, last_date):
    if not isinstance(coverage, CorporateActionCoverage):
        raise TotalReturnDataUnavailable(
            "total-return indices require a validated CorporateActionCoverage record"
        )
    if not coverage.complete or not coverage.validated:
        raise TotalReturnDataUnavailable("corporate-action coverage is not complete and validated")
    if coverage.start_date > first_date or coverage.end_date < last_date:
        raise TotalReturnDataUnavailable(
            f"dividend coverage must span {first_date} through {last_date}"
        )


def _calculate(group_code, observations, constituents, actions, *, base_date, base_value,
               variants, coverage=None, rebalance_frequency="monthly"):
    if not group_code:
        raise ValueError("group_code is required")
    base = _decimal(base_value)
    if base <= 0:
        raise ValueError("base_value must be positive")
    if rebalance_frequency not in {"monthly", "quarterly"}:
        raise ValueError("rebalance_frequency must be monthly or quarterly")
    observations = tuple(observations)
    constituents = tuple(constituents)
    actions = tuple(actions)
    if not observations:
        raise IndexCalculationError("no observations supplied")
    validate_membership_intervals(constituents)

    by_day = defaultdict(dict)
    for row in observations:
        if row.group_code and row.group_code != group_code:
            raise IndexCalculationError(f"wrong group for {row.ins_code}: {row.group_code}")
        if row.ins_code in by_day[row.date]:
            raise IndexCalculationError(f"duplicate observation {row.date}/{row.ins_code}")
        by_day[row.date][row.ins_code] = row
    days = sorted(day for day in by_day if base_date is None or day >= base_date)
    if not days:
        raise IndexCalculationError("no observations in requested range")
    if base_date is not None and days[0] != base_date:
        raise IndexCalculationError(f"base date {base_date} has no observations")
    first_date, last_date = days[0], days[-1]

    tr_requested = any(v in {
        IndexVariant.SECTOR_CAP_TOTAL_RETURN, IndexVariant.SECTOR_EQUAL_TOTAL_RETURN
    } for v in variants)
    if tr_requested:
        _validate_tr_coverage(coverage, first_date, last_date)
    action_map = actions_by_instrument_date(actions, total_return=tr_requested)
    fingerprint = _fingerprint(
        group_code, observations, constituents, actions, first_date, base, coverage,
        rebalance_frequency,
    )

    output = {_index_id(group_code, variant): [] for variant in variants}
    levels = {variant: base for variant in variants}
    previous = {}
    previous_members = ()
    previous_date = None
    divisor = None
    equal_price_weights = {}
    equal_total_weights = {}
    cap_total_weights = {}
    started = False

    with localcontext() as context:
        context.prec = 34
        for day in days:
            members = active_constituents(constituents, group_code, day)
            if not members:
                if started:
                    raise IndexCalculationError(f"no active constituents on {day}")
                continue
            daily = by_day[day]
            required = set(members) | set(previous_members)
            missing = sorted(required - set(daily))
            if missing:
                raise IndexCalculationError(
                    f"missing active or removal-date observations on {day}: {','.join(missing)}"
                )
            current = {code: daily[code] for code in members}
            aggregate = sum(
                (_decimal(current[code].close) * _decimal(current[code].shares_outstanding)
                 for code in members), Decimal("0")
            )
            if aggregate <= 0:
                raise IndexCalculationError("aggregate market capitalization must be positive")

            if not started:
                divisor = aggregate / base
                equal_price_weights = normalize_weights({code: Decimal("1") for code in members})
                equal_total_weights = dict(equal_price_weights)
                cap_total_weights = normalize_weights({
                    code: _decimal(instrument_market_cap(current[code])) for code in members
                })
                base_cap_weights = normalize_weights({
                    code: instrument_market_cap(current[code]) for code in members
                })
                base_weights_by_variant = {
                    IndexVariant.SECTOR_CAP_PRICE: base_cap_weights,
                    IndexVariant.SECTOR_EQUAL_PRICE: equal_price_weights,
                    IndexVariant.SECTOR_CAP_TOTAL_RETURN: cap_total_weights,
                    IndexVariant.SECTOR_EQUAL_TOTAL_RETURN: equal_total_weights,
                }
                for variant in variants:
                    output[_index_id(group_code, variant)].append(IndexValue(
                        _index_id(group_code, variant), day, float(base), None,
                        float(divisor) if variant == IndexVariant.SECTOR_CAP_PRICE else None,
                        float(aggregate), len(members), cumulative_return=0.0,
                        input_fingerprint=fingerprint, algorithm_version=ALGORITHM_VERSION,
                        weights={code: float(weight) for code, weight in base_weights_by_variant[variant].items()},
                    ))
                previous, previous_members, previous_date, started = current, members, day, True
                continue

            changed = set(previous_members) != set(members)
            previous_caps = {
                code: _decimal(previous[code].close) * _decimal(previous[code].shares_outstanding)
                for code in previous_members
            }
            previous_total = sum(previous_caps.values(), Decimal("0"))
            if previous_total <= 0:
                raise IndexCalculationError("previous market capitalization must be positive")

            price_returns = {}
            total_returns = {}
            for code in previous_members:
                today = daily[code]
                event_actions = action_map.get((code, day), ())
                if today.trading_status == "suspended" and _decimal(today.close) != _decimal(previous[code].close):
                    raise IndexCalculationError(
                        f"suspended constituent {code} on {day} must use its official carried-forward close"
                    )
                price_returns[code] = constituent_return(
                    previous[code].close, today.close, event_actions, total_return=False
                )
                if tr_requested:
                    total_returns[code] = constituent_return(
                        previous[code].close, today.close, event_actions,
                        total_return=True, tax_rate=Decimal(str(coverage.tax_rate)),
                    )

            cap_price_return = weighted_return(price_returns, previous_caps)
            previous_cap_level = levels[IndexVariant.SECTOR_CAP_PRICE]
            target_cap_level = levels[IndexVariant.SECTOR_CAP_PRICE] * (
                Decimal("1") + cap_price_return
            )
            if target_cap_level <= 0:
                raise IndexCalculationError("cap price index would become non-positive")
            divisor = adjust_divisor(divisor, aggregate, target_cap_level)
            cap_price_level = aggregate / divisor

            equal_price_return = weighted_return(price_returns, equal_price_weights)
            if IndexVariant.SECTOR_CAP_PRICE in variants:
                levels[IndexVariant.SECTOR_CAP_PRICE] = cap_price_level
            if IndexVariant.SECTOR_EQUAL_PRICE in variants:
                levels[IndexVariant.SECTOR_EQUAL_PRICE] *= Decimal("1") + equal_price_return

            cap_total_return = equal_total_return = None
            if tr_requested:
                cap_total_return = weighted_return(total_returns, cap_total_weights)
                equal_total_return = weighted_return(total_returns, equal_total_weights)
                levels[IndexVariant.SECTOR_CAP_TOTAL_RETURN] *= Decimal("1") + cap_total_return
                levels[IndexVariant.SECTOR_EQUAL_TOTAL_RETURN] *= Decimal("1") + equal_total_return

            # Returns use prior-close weights. New membership and scheduled
            # rebalance changes are applied only after the current close.
            if changed or rebalance_due(previous_date, day, rebalance_frequency):
                equal_price_weights = normalize_weights({code: Decimal("1") for code in members})
                equal_total_weights = dict(equal_price_weights)
                cap_total_weights = normalize_weights({
                    code: _decimal(current[code].close) * _decimal(current[code].shares_outstanding)
                    for code in members
                })
            else:
                equal_price_weights = drift_weights(equal_price_weights, price_returns)
                if tr_requested:
                    equal_total_weights = drift_weights(equal_total_weights, total_returns)
                    cap_total_weights = drift_weights(cap_total_weights, total_returns)

            closing_cap_weights = normalize_weights({
                code: instrument_market_cap(current[code]) for code in members
            })
            closing_weights_by_variant = {
                IndexVariant.SECTOR_CAP_PRICE: closing_cap_weights,
                IndexVariant.SECTOR_EQUAL_PRICE: equal_price_weights,
                IndexVariant.SECTOR_CAP_TOTAL_RETURN: cap_total_weights,
                IndexVariant.SECTOR_EQUAL_TOTAL_RETURN: equal_total_weights,
            }

            for variant in variants:
                if variant == IndexVariant.SECTOR_CAP_PRICE:
                    level = levels[variant]
                    daily_return = level / previous_cap_level - Decimal("1")
                    row_divisor = divisor
                elif variant == IndexVariant.SECTOR_EQUAL_PRICE:
                    level, daily_return, row_divisor = levels[variant], equal_price_return, None
                elif variant == IndexVariant.SECTOR_CAP_TOTAL_RETURN:
                    level, daily_return, row_divisor = levels[variant], cap_total_return, None
                else:
                    level, daily_return, row_divisor = levels[variant], equal_total_return, None
                output[_index_id(group_code, variant)].append(IndexValue(
                    _index_id(group_code, variant), day, float(level), float(daily_return),
                    float(row_divisor) if row_divisor is not None else None,
                    float(aggregate), len(members),
                    cumulative_return=float(level / base - Decimal("1")),
                    input_fingerprint=fingerprint, algorithm_version=ALGORITHM_VERSION,
                    weights={code: float(weight) for code, weight in closing_weights_by_variant[variant].items()},
                ))
            previous, previous_members, previous_date = current, members, day

    if not started:
        raise IndexCalculationError("no complete base-date constituent set")
    return output


def calculate_price_indices(group_code, observations, constituents, actions=(), *,
                            base_date=None, base_value=1000.0, rebalance_frequency="monthly"):
    """Calculate price-only series; does not claim dividend completeness."""
    return _calculate(
        group_code, observations, constituents, actions, base_date=base_date,
        base_value=base_value, variants=PRICE_VARIANTS,
        rebalance_frequency=rebalance_frequency,
    )


def calculate_sector_indices(group_code, observations, constituents, actions=(), *,
                             base_date=None, base_value=1000.0, coverage=None,
                             rebalance_frequency="monthly"):
    """Calculate all four independent series; TR requires validated full-range coverage."""
    observations = tuple(observations)
    dates = sorted(x.date for x in observations if base_date is None or x.date >= base_date)
    if not dates:
        raise IndexCalculationError("no observations in requested range")
    return _calculate(
        group_code, observations, constituents, actions, base_date=base_date,
        base_value=base_value, variants=ALL_VARIANTS, coverage=coverage,
        rebalance_frequency=rebalance_frequency,
    )
