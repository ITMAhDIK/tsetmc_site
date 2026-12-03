"""Continuity-preserving divisor adjustment."""
from decimal import Decimal


def adjust_divisor(previous_divisor, current_aggregate_market_value, target_index_level):
    previous = Decimal(str(previous_divisor))
    current = Decimal(str(current_aggregate_market_value))
    target = Decimal(str(target_index_level))
    if any(not value.is_finite() or value <= 0 for value in (previous, current, target)):
        raise ValueError("divisor, aggregate market value and target index must be finite and positive")
    # D_t is selected so that current aggregate market value / D_t equals
    # the index level implied by constituent market returns alone.
    return current / target
