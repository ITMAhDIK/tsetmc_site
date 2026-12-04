from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable
from .market_cap import market_cap, capitalization_weights
from .equal_weight import equal_weights, rebalance_key, weighted_return
from .total_return import price_return, total_return
from .corporate_actions import action_adjustments
from .divisor_adjustment import adjust_divisor
from ..models.index import IndexDefinition, IndexPoint, IndexSeries, WeightingMethod, ReturnMethod
from ..models.constituent import Constituent
from ..models.corporate_action import CorporateAction

@dataclass(frozen=True)
class DailyObservation:
    instrument_id: str
    date: str
    close: float
    shares: float
    eligible: bool = True
    stale: bool = False

    def __post_init__(self) -> None:
        if self.close <= 0 or self.shares <= 0:
            raise ValueError("close and shares must be positive")

class IndexCalculationError(ValueError):
    pass

def calculate_index(definition: IndexDefinition, observations: Iterable[DailyObservation], constituents: Iterable[Constituent], actions: Iterable[CorporateAction] = ()) -> IndexSeries:
    """Calculate one independent sector series from point-in-time observations.

    Input observations must contain actual closes and the share count applicable to
    that date. No adjusted-close field is accepted as a substitute for verified
    dividend/action data. Missing returns are surfaced as errors, not dropped.
    """
    by_date: dict[str, dict[str, DailyObservation]] = defaultdict(dict)
    for row in observations:
        if row.instrument_id in by_date[row.date]:
            raise IndexCalculationError(f"duplicate observation {row.instrument_id}/{row.date}")
        by_date[row.date][row.instrument_id] = row
    dates = sorted(by_date)
    if not dates:
        return IndexSeries(definition, ())
    members = tuple(constituents)
    action_rows = tuple(actions)
    values = definition.base_value
    points: list[IndexPoint] = [IndexPoint(dates[0], values, None, None, len(by_date[dates[0]]), {"base": True})]
    previous_rows = by_date[dates[0]]
    prior_weights: dict[str, float] = {}
    previous_date = dates[0]
    previous_aggregate = sum(market_cap(k, v.close, v.shares).value for k, v in previous_rows.items() if v.eligible and not v.stale)
    divisor = previous_aggregate / values if previous_aggregate > 0 else 1.0
    last_rebalance_key: str | None = None
    for date in dates[1:]:
        current_rows = by_date[date]
        active = set(__import__("sector_index_service.engine.constituent_manager", fromlist=["constituents_on_date"]).constituents_on_date(members, date, definition.group_code))
        # If no effective-dated membership was supplied, use the observed eligible universe.
        if not members:
            active = {s for s, row in current_rows.items() if row.eligible}
        eligible = active & set(previous_rows) & set(current_rows)
        invalid = sorted(s for s in eligible if previous_rows[s].stale or current_rows[s].stale)
        if invalid:
            raise IndexCalculationError(f"stale prices require an explicit policy: {invalid}")
        if not eligible:
            raise IndexCalculationError(f"no overlapping eligible constituents on {date}")
        missing = sorted(s for s in active if s not in previous_rows or s not in current_rows)
        if missing:
            raise IndexCalculationError(f"missing constituent observations on {date}: {missing}")
        adjustments = action_adjustments(action_rows, date, require_verified=True)
        returns: dict[str, float] = {}
        current_caps: dict[str, float] = {}
        for symbol in sorted(eligible):
            prev, curr = previous_rows[symbol], current_rows[symbol]
            multiplier, cash = adjustments.get(symbol, (1.0, 0.0))
            if definition.return_method == ReturnMethod.TOTAL_RETURN:
                ret = total_return(prev.close, curr.close, cash, multiplier)
            else:
                # Stock splits/bonus issues change share units, not economic price return.
                ret = price_return(prev.close / multiplier, curr.close)
            returns[symbol] = ret
            current_caps[symbol] = market_cap(symbol, curr.close, curr.shares).value
        if definition.weighting == WeightingMethod.CAPITALIZATION:
            weights = capitalization_weights({s: market_cap(s, previous_rows[s].close, previous_rows[s].shares).value for s in eligible})
            daily = weighted_return(returns, weights)
        else:
            key = rebalance_key(date, definition.rebalance_frequency)
            if key != last_rebalance_key or not prior_weights:
                prior_weights = equal_weights(sorted(eligible))
                last_rebalance_key = key
            daily = weighted_return(returns, prior_weights)
        values *= 1.0 + daily
        # Keep a divisor trace for cap-weighted series; the return chain is the
        # canonical calculation path while action continuity is independently auditable.
        aggregate = sum(current_caps.values())
        if definition.weighting == WeightingMethod.CAPITALIZATION and aggregate > 0:
            divisor = aggregate / values
        points.append(IndexPoint(date, values, daily, divisor if definition.weighting == WeightingMethod.CAPITALIZATION else None, len(eligible), {"previous_date": previous_date, "rebalance_key": rebalance_key(date, definition.rebalance_frequency) if definition.weighting == WeightingMethod.EQUAL else None, "excluded_stale": 0}))
        previous_rows, previous_date = current_rows, date
        previous_aggregate = aggregate
    return IndexSeries(definition, tuple(points))

def build_four_indices(group_code: str, observations: Iterable[DailyObservation], constituents: Iterable[Constituent], actions: Iterable[CorporateAction] = (), base_value: float = 1000.0) -> dict[str, IndexSeries]:
    rows, members, events = tuple(observations), tuple(constituents), tuple(actions)
    specs = {
        "sector_cap_price": (WeightingMethod.CAPITALIZATION, ReturnMethod.PRICE),
        "sector_equal_price": (WeightingMethod.EQUAL, ReturnMethod.PRICE),
        "sector_cap_total_return": (WeightingMethod.CAPITALIZATION, ReturnMethod.TOTAL_RETURN),
        "sector_equal_total_return": (WeightingMethod.EQUAL, ReturnMethod.TOTAL_RETURN),
    }
    result = {}
    for code, (weighting, method) in specs.items():
        definition = IndexDefinition(code, group_code, weighting, method, base_value)
        result[code] = calculate_index(definition, rows, members, events)
    return result
