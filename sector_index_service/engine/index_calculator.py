from __future__ import annotations
from collections import defaultdict
from datetime import date as date_type
from math import isfinite
from dataclasses import dataclass
from typing import Iterable
from .market_cap import market_cap, capitalization_weights
from .equal_weight import equal_weights, rebalance_key, weighted_return
from .total_return import price_return, total_return
from .corporate_actions import action_adjustments
from ..models.index import IndexDefinition, IndexPoint, IndexSeries, WeightingMethod, ReturnMethod
from ..models.constituent import Constituent
from ..models.corporate_action import CorporateAction
from .constituent_manager import constituents_on_date

@dataclass(frozen=True)
class DailyObservation:
    instrument_id: str
    date: str
    close: float
    shares: float
    eligible: bool = True
    stale: bool = False
    carried_forward: bool = False
    source_gap_verified: bool = False

    def __post_init__(self) -> None:
        if not isfinite(self.close) or not isfinite(self.shares) or self.close <= 0 or self.shares <= 0:
            raise ValueError("close and shares must be finite and positive")
        if not self.instrument_id or not self.date:
            raise ValueError("instrument_id and date are required")
        date_type.fromisoformat(self.date)

class IndexCalculationError(ValueError):
    pass

def _drift_weights(weights: dict[str, float], returns: dict[str, float], portfolio_return: float) -> dict[str, float]:
    denominator = 1.0 + portfolio_return
    if denominator <= 0:
        raise IndexCalculationError("portfolio return would make index value non-positive")
    return {symbol: weight * (1.0 + returns[symbol]) / denominator for symbol, weight in weights.items() if symbol in returns}

def calculate_index(
    definition: IndexDefinition,
    observations: Iterable[DailyObservation],
    constituents: Iterable[Constituent],
    actions: Iterable[CorporateAction] = (),
    *,
    max_stale_sessions: int = 3,
) -> IndexSeries:
    """Calculate one index from point-in-time closes and share counts.

    A missing price on a group session is carried forward for at most
    max_stale_sessions consecutive sessions. Carried values produce zero return
    and are explicitly marked in point metadata. Longer gaps fail closed.
    Entrants require a real first observation; no synthetic entry price is created.
    """
    if not isinstance(max_stale_sessions, int) or max_stale_sessions < 0:
        raise ValueError("max_stale_sessions must be a non-negative integer")
    by_date: dict[str, dict[str, DailyObservation]] = defaultdict(dict)
    for row in observations:
        if row.instrument_id in by_date[row.date]:
            raise IndexCalculationError(f"duplicate observation {row.instrument_id}/{row.date}")
        by_date[row.date][row.instrument_id] = row
    dates = sorted(by_date)
    if not dates:
        return IndexSeries(definition, ())
    members, action_rows = tuple(constituents), tuple(actions)
    values = definition.base_value
    first_rows = by_date[dates[0]]
    first_active = set(constituents_on_date(members, dates[0], definition.group_code)) if members else {
        s for s, row in first_rows.items() if row.eligible
    }
    if not first_active:
        raise IndexCalculationError(f"no eligible constituents on base date {dates[0]}")
    missing_first = sorted(first_active - set(first_rows))
    if missing_first:
        raise IndexCalculationError(f"missing base-date constituent observations: {missing_first}")
    ineligible_first = sorted(s for s in first_active if not first_rows[s].eligible or first_rows[s].stale)
    if ineligible_first:
        raise IndexCalculationError(f"base-date constituents are ineligible or stale: {ineligible_first}")
    base_caps = {
        symbol: market_cap(symbol, first_rows[symbol].close, first_rows[symbol].shares).value
        for symbol in sorted(first_active)
    }
    if definition.weighting == WeightingMethod.CAPITALIZATION:
        base_weights = capitalization_weights(base_caps)
    else:
        base_weights = equal_weights(sorted(first_active))
    points = [IndexPoint(dates[0], values, None, None, len(first_active),
                         {"base": True, "weights": dict(base_weights), "applied_weights": dict(base_weights),
                          "active_constituents": sorted(first_active), "market_cap": sum(base_caps.values()),
                          "advancing_count": None, "declining_count": None})]
    previous_rows = first_rows
    previous_active = first_active
    previous_date = dates[0]
    equal_weight_state: dict[str, float] = {}
    last_rebalance_key: str | None = None

    stale_runs: dict[str, int] = {}
    for date in dates[1:]:
        current_rows = dict(by_date[date])
        active = set(constituents_on_date(members, date, definition.group_code)) if members else {
            s for s, row in current_rows.items() if row.eligible
        }
        continuing = active & previous_active
        entrants = active - previous_active

        # A missing row on a group session is treated as a no-trade/stale close
        # only when a prior valid observation exists. Entrants still require a
        # real first observation; no synthetic entry price is ever created.
        for symbol in sorted(active):
            if symbol not in current_rows:
                if symbol not in continuing or symbol not in previous_rows:
                    raise IndexCalculationError(
                        f"missing first active constituent observation on {date}: {symbol}"
                    )
                previous = previous_rows[symbol]
                current_rows[symbol] = DailyObservation(
                    symbol, date, previous.close, previous.shares,
                    eligible=True, stale=True, carried_forward=True,
                )

        ineligible = sorted(s for s in active if not current_rows[s].eligible)
        if ineligible:
            raise IndexCalculationError(f"active constituents marked ineligible on {date}: {ineligible}")

        stale = []
        for symbol in sorted(active):
            row = current_rows[symbol]
            if row.source_gap_verified and (not row.stale or not row.carried_forward):
                raise IndexCalculationError(
                    f"verified no-price gap must be stale and carried forward for {symbol} on {date}"
                )
            if row.stale:
                if symbol not in continuing:
                    raise IndexCalculationError(f"new constituent has stale entry price on {date}: {symbol}")
                if not row.carried_forward:
                    raise IndexCalculationError(
                        f"stale prices require an explicit policy for suspended/stale source rows for {symbol} on {date}"
                    )
                if row.close != previous_rows[symbol].close:
                    raise IndexCalculationError(
                        f"stale observation must carry forward the previous close on {date}: {symbol}"
                    )
                stale_runs[symbol] = stale_runs.get(symbol, 0) + 1
                stale_limit = 30 if row.source_gap_verified else max_stale_sessions
                if row.source_gap_verified and not row.carried_forward:
                    raise IndexCalculationError(
                        f"verified no-price gap must use a carried-forward close for {symbol} on {date}"
                    )
                if stale_runs[symbol] > stale_limit:
                    raise IndexCalculationError(
                        f"stale-price limit ({stale_limit} sessions) exceeded for {symbol} on {date}"
                    )
                stale.append(symbol)
            else:
                stale_runs[symbol] = 0

        if not continuing:
            # A complete constituent turnover cannot produce a market return without
            # an explicit transition valuation. Keep the series from inventing one.
            raise IndexCalculationError(f"no continuing constituents on {date}; divisor transition required")

        relevant_actions = tuple(action for action in action_rows if action.instrument_id in continuing)
        adjustments = action_adjustments(relevant_actions, date, require_verified=True)
        returns: dict[str, float] = {}
        previous_caps: dict[str, float] = {}
        current_caps: dict[str, float] = {}
        for symbol in sorted(continuing):
            prev, curr = previous_rows[symbol], current_rows[symbol]
            multiplier, cash = adjustments.get(symbol, (1.0, 0.0))
            if curr.stale:
                if multiplier != 1.0 or cash != 0.0:
                    raise IndexCalculationError(
                        f"corporate action cannot be valued from a stale close for {symbol} on {date}"
                    )
                ret = 0.0
            elif definition.return_method == ReturnMethod.TOTAL_RETURN:
                ret = total_return(prev.close, curr.close, cash, multiplier)
            else:
                ret = price_return(prev.close / multiplier, curr.close)
            returns[symbol] = ret
            previous_caps[symbol] = market_cap(symbol, prev.close, prev.shares).value
            current_caps[symbol] = market_cap(symbol, curr.close, curr.shares).value

        closing_caps = {
            symbol: market_cap(symbol, current_rows[symbol].close, current_rows[symbol].shares).value
            for symbol in sorted(active)
        }
        aggregate_closing_market_cap = sum(closing_caps.values())

        if definition.weighting == WeightingMethod.CAPITALIZATION:
            weights = capitalization_weights(previous_caps)
            applied_weights = dict(weights)
            daily = weighted_return(returns, weights)
            # The divisor implied by the observed market value preserves continuity
            # across share-count changes and composition transitions.
            closing_weights = capitalization_weights(closing_caps)
            divisor = (aggregate_closing_market_cap / (values * (1.0 + daily)) if aggregate_closing_market_cap > 0 else None) if definition.return_method == ReturnMethod.PRICE else None
            rebalance = None
        else:
            key = rebalance_key(date, definition.rebalance_frequency)
            if key != last_rebalance_key or not equal_weight_state:
                equal_weight_state = equal_weights(sorted(continuing))
                last_rebalance_key = key
            else:
                equal_weight_state = {s: w for s, w in equal_weight_state.items() if s in continuing}
                total = sum(equal_weight_state.values())
                if total <= 0:
                    equal_weight_state = equal_weights(sorted(continuing))
                else:
                    equal_weight_state = {s: w / total for s, w in equal_weight_state.items()}
            applied_weights = dict(equal_weight_state)
            daily = weighted_return(returns, equal_weight_state)
            equal_weight_state = _drift_weights(equal_weight_state, returns, daily)
            # Effective membership changes trigger a one-off equal-weight reset;
            # new entrants start earning returns from the next session.
            if entrants or (previous_active - active):
                equal_weight_state = equal_weights(sorted(active))
            closing_weights = dict(equal_weight_state)
            divisor, rebalance = None, key

        values *= 1.0 + daily
        points.append(IndexPoint(date, values, daily, divisor, len(active), {
            "previous_date": previous_date,
            "rebalance_key": rebalance,
            "entrants": sorted(entrants),
            "removed": sorted(previous_active - active),
            "excluded_stale": 0,
            "stale_constituents": stale,
            "stale_count": len(stale),
            "stale_price_policy": {
                "mode": "carry_forward",
                "max_unverified_consecutive_sessions": max_stale_sessions,
                "max_verified_no_price_record_sessions": 30,
            },
            "source_gap_verified_constituents": [
                symbol for symbol in stale if current_rows[symbol].source_gap_verified
            ],
            "weights": closing_weights,
            "applied_weights": applied_weights,
            "active_constituents": sorted(active),
            "market_cap": aggregate_closing_market_cap,
            "advancing_count": sum(1 for value in returns.values() if value > 0),
            "declining_count": sum(1 for value in returns.values() if value < 0),
            "unchanged_count": sum(1 for value in returns.values() if value == 0),
            "constituent_returns": dict(returns),
        }))
        stale_runs = {symbol: count for symbol, count in stale_runs.items() if symbol in active}
        previous_rows, previous_active, previous_date = current_rows, active, date

    return IndexSeries(definition, tuple(points))

def build_four_indices(group_code: str, observations: Iterable[DailyObservation], constituents: Iterable[Constituent], actions: Iterable[CorporateAction] = (), base_value: float = 1000.0) -> dict[str, IndexSeries]:
    rows, members, events = tuple(observations), tuple(constituents), tuple(actions)
    specs = {
        "sector_cap_price": (WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE),
        "sector_equal_price": (WeightingMethod.EQUAL, ReturnMethod.PRICE),
        "sector_cap_total_return": (WeightingMethod.CAPITALIZATION, ReturnMethod.TOTAL_RETURN),
        "sector_equal_total_return": (WeightingMethod.EQUAL, ReturnMethod.TOTAL_RETURN),
    }
    return {
        code: calculate_index(IndexDefinition(code, group_code, weighting, method, base_value), rows, members, events)
        for code, (weighting, method) in specs.items()
    }
