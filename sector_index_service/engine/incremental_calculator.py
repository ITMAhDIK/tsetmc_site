from __future__ import annotations

from dataclasses import asdict
from typing import Any, Mapping

from .corporate_actions import action_adjustments
from .constituent_manager import constituents_on_date
from .equal_weight import equal_weights, rebalance_key, weighted_return
from .market_cap import capitalization_weights, market_cap
from .total_return import price_return, total_return
from ..models.index import (
    IndexDefinition, IndexPoint, WeightingMethod, ReturnMethod,
)
from ..models.constituent import Constituent
from ..models.corporate_action import CorporateAction
from .index_calculator import DailyObservation, IndexCalculationError, _drift_weights


def _rows_from_state(state: Mapping[str, Any]) -> dict[str, DailyObservation]:
    return {
        instrument_id: DailyObservation(
            instrument_id=instrument_id,
            date=str(row["date"]),
            close=float(row["close"]),
            shares=float(row["shares"]),
            eligible=bool(row.get("eligible", True)),
            stale=bool(row.get("stale", False)),
            carried_forward=bool(row.get("carried_forward", False)),
            source_gap_verified=bool(row.get("source_gap_verified", False)),
        )
        for instrument_id, row in state["previous_rows"].items()
    }


def _serialize_rows(rows: Mapping[str, DailyObservation]) -> dict[str, dict[str, Any]]:
    return {
        key: {
            "date": row.date, "close": row.close, "shares": row.shares,
            "eligible": row.eligible, "stale": row.stale,
            "carried_forward": row.carried_forward,
            "source_gap_verified": row.source_gap_verified,
        }
        for key, row in sorted(rows.items())
    }


def initialize_index_state(
    definition: IndexDefinition,
    day: str,
    rows: Mapping[str, DailyObservation],
    constituents: tuple[Constituent, ...],
) -> tuple[IndexPoint, dict[str, Any]]:
    active = set(constituents_on_date(constituents, day, definition.group_code)) if constituents else {
        key for key, row in rows.items() if row.eligible
    }
    if not active:
        raise IndexCalculationError(f"no eligible constituents on base date {day}")
    missing = sorted(active - set(rows))
    if missing:
        raise IndexCalculationError(f"missing base-date constituent observations: {missing}")
    invalid = sorted(
        key for key in active if not rows[key].eligible or rows[key].stale
    )
    if invalid:
        raise IndexCalculationError(f"base-date constituents are ineligible or stale: {invalid}")

    if definition.weighting == WeightingMethod.CAPITALIZATION:
        weights = capitalization_weights({
            key: market_cap(key, rows[key].close, rows[key].shares).value
            for key in sorted(active)
        })
    else:
        weights = equal_weights(sorted(active))

    point = IndexPoint(
        day, definition.base_value, None, None, len(active),
        {
            "base": True,
            "weights": dict(weights),
            "applied_weights": dict(weights),
            "active_constituents": sorted(active),
        },
    )
    state = {
        "last_date": day,
        "value": definition.base_value,
        "previous_rows": _serialize_rows(rows),
        "previous_active": sorted(active),
        "weights": dict(weights),
        "last_rebalance_key": (
            rebalance_key(day, definition.rebalance_frequency)
            if definition.weighting == WeightingMethod.EQUAL else None
        ),
        "divisor": None,
        "stale_sessions": {},
    }
    return point, state


def calculate_next_index_point(
    definition: IndexDefinition,
    state: Mapping[str, Any],
    day: str,
    rows: Mapping[str, DailyObservation],
    constituents: tuple[Constituent, ...],
    actions: tuple[CorporateAction, ...],
) -> tuple[IndexPoint, dict[str, Any]]:
    if day <= str(state["last_date"]):
        raise IndexCalculationError("next calculation date must be after checkpoint date")

    previous_rows = _rows_from_state(state)
    previous_active = set(state["previous_active"])
    active = set(constituents_on_date(constituents, day, definition.group_code)) if constituents else {
        key for key, row in rows.items() if row.eligible
    }
    continuing = active & previous_active
    entrants = active - previous_active
    removed = previous_active - active

    current_rows = dict(rows)
    missing = sorted(active - set(current_rows))
    for key in missing:
        if key not in continuing or key not in previous_rows:
            raise IndexCalculationError(f"missing first active constituent observation on {day}: {key}")
        previous = previous_rows[key]
        current_rows[key] = DailyObservation(
            key, day, previous.close, previous.shares,
            eligible=True, stale=True, carried_forward=True,
        )

    ineligible = sorted(key for key in active if not current_rows[key].eligible)
    if ineligible:
        raise IndexCalculationError(f"active constituents marked ineligible on {day}: {ineligible}")

    stale_sessions = {
        str(key): int(value)
        for key, value in dict(state.get("stale_sessions") or {}).items()
    }
    stale = []
    for key in sorted(active):
        row = current_rows[key]
        if row.source_gap_verified and (not row.stale or not row.carried_forward):
            raise IndexCalculationError(
                f"verified no-price gap must be stale and carried forward for {key} on {day}"
            )
        if row.stale:
            if key not in continuing:
                raise IndexCalculationError(f"new constituent has stale entry price on {day}: {key}")
            if not row.carried_forward:
                raise IndexCalculationError(
                    f"stale prices require an explicit policy for suspended/stale source rows for {key} on {day}"
                )
            if row.close != previous_rows[key].close:
                raise IndexCalculationError(
                    f"stale observation must carry forward the previous close on {day}: {key}"
                )
            stale_sessions[key] = stale_sessions.get(key, 0) + 1
            stale_limit = 30 if row.source_gap_verified else 3
            if stale_sessions[key] > stale_limit:
                raise IndexCalculationError(
                    f"stale-price limit ({stale_limit} sessions) exceeded for {key} on {day}"
                )
            stale.append(key)
        else:
            stale_sessions[key] = 0

    if not continuing:
        raise IndexCalculationError(
            f"no continuing constituents on {day}; divisor transition required"
        )

    adjustments = action_adjustments(
        tuple(action for action in actions if action.instrument_id in continuing),
        day, require_verified=True,
    )
    returns: dict[str, float] = {}
    previous_caps: dict[str, float] = {}
    for key in sorted(continuing):
        previous, current = previous_rows[key], current_rows[key]
        multiplier, cash = adjustments.get(key, (1.0, 0.0))
        if current.stale:
            if multiplier != 1.0 or cash != 0.0:
                raise IndexCalculationError(
                    f"corporate action cannot be valued from a stale close for {key} on {day}"
                )
            daily_return = 0.0
        elif definition.return_method == ReturnMethod.TOTAL_RETURN:
            daily_return = total_return(previous.close, current.close, cash, multiplier)
        else:
            daily_return = price_return(previous.close / multiplier, current.close)
        returns[key] = daily_return
        previous_caps[key] = market_cap(key, previous.close, previous.shares).value

    value = float(state["value"])
    if definition.weighting == WeightingMethod.CAPITALIZATION:
        applied_weights = capitalization_weights(previous_caps)
        daily = weighted_return(returns, applied_weights)
        closing_caps = {
            key: market_cap(key, current_rows[key].close, current_rows[key].shares).value
            for key in sorted(active)
        }
        closing_weights = capitalization_weights(closing_caps)
        aggregate = sum(closing_caps.values())
        divisor = (
            aggregate / (value * (1.0 + daily))
            if definition.return_method == ReturnMethod.PRICE and aggregate > 0 else None
        )
        next_weights = closing_weights
        next_rebalance_key = None
        rebalance = None
    else:
        key = rebalance_key(day, definition.rebalance_frequency)
        equal_state = {
            str(symbol): float(weight)
            for symbol, weight in dict(state.get("weights") or {}).items()
        }
        if key != state.get("last_rebalance_key") or not equal_state:
            equal_state = equal_weights(sorted(continuing))
        else:
            equal_state = {symbol: weight for symbol, weight in equal_state.items()
                           if symbol in continuing}
            total = sum(equal_state.values())
            equal_state = (
                {symbol: weight / total for symbol, weight in equal_state.items()}
                if total > 0 else equal_weights(sorted(continuing))
            )
        applied_weights = dict(equal_state)
        daily = weighted_return(returns, equal_state)
        equal_state = _drift_weights(equal_state, returns, daily)
        if entrants or removed:
            equal_state = equal_weights(sorted(active))
        closing_weights = dict(equal_state)
        divisor = None
        next_weights = equal_state
        next_rebalance_key = key
        rebalance = key

    next_value = value * (1.0 + daily)
    point = IndexPoint(
        day, next_value, daily, divisor, len(active),
        {
            "previous_date": state["last_date"],
            "rebalance_key": rebalance,
            "entrants": sorted(entrants),
            "removed": sorted(removed),
            "excluded_stale": 0,
            "stale_constituents": stale,
            "stale_count": len(stale),
            "stale_price_policy": {
                "mode": "carry_forward",
                "max_unverified_consecutive_sessions": 3,
                "max_verified_no_price_record_sessions": 30,
            },
            "source_gap_verified_constituents": [
                key for key in stale if current_rows[key].source_gap_verified
            ],
            "weights": closing_weights,
            "applied_weights": applied_weights,
            "active_constituents": sorted(active),
        },
    )
    next_state = {
        "last_date": day,
        "value": next_value,
        "previous_rows": _serialize_rows(current_rows),
        "previous_active": sorted(active),
        "weights": dict(next_weights),
        "last_rebalance_key": next_rebalance_key,
        "divisor": divisor,
        "stale_sessions": {key: count for key, count in stale_sessions.items() if key in active},
    }
    return point, next_state
