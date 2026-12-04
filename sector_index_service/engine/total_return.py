from __future__ import annotations

def price_return(previous_close: float, current_close: float) -> float:
    if previous_close <= 0 or current_close <= 0:
        raise ValueError("closing prices must be positive")
    return current_close / previous_close - 1.0

def total_return(previous_close: float, current_close: float, cash_per_share: float = 0.0, share_multiplier: float = 1.0) -> float:
    if previous_close <= 0 or current_close <= 0 or share_multiplier <= 0:
        raise ValueError("prices and share_multiplier must be positive")
    if cash_per_share < 0:
        raise ValueError("cash_per_share cannot be negative")
    comparable_previous = previous_close / share_multiplier
    return (current_close + cash_per_share) / comparable_previous - 1.0
