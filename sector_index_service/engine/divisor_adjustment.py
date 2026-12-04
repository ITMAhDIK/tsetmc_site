from __future__ import annotations

def index_level(aggregate_market_value: float, divisor: float) -> float:
    if aggregate_market_value < 0 or divisor <= 0:
        raise ValueError("aggregate_market_value must be non-negative and divisor positive")
    return aggregate_market_value / divisor

def adjust_divisor(previous_level: float, new_aggregate_market_value: float) -> float:
    """Set divisor after a non-market event so the index level is continuous."""
    if previous_level <= 0 or new_aggregate_market_value <= 0:
        raise ValueError("previous_level and new_aggregate_market_value must be positive")
    return new_aggregate_market_value / previous_level

def preserve_level_divisor(previous_level: float, new_aggregate_market_value: float, current_divisor: float) -> float:
    if current_divisor <= 0:
        raise ValueError("current_divisor must be positive")
    return adjust_divisor(previous_level, new_aggregate_market_value)
