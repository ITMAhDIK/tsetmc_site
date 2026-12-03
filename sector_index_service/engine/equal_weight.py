"""Decimal-safe return aggregation and weight drift."""
from decimal import Decimal


def _d(value):
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError("non-finite return or weight")
    return result


def weighted_return(returns, weights):
    if not returns or set(returns) != set(weights):
        raise ValueError("returns and weights must have the same non-empty keys")
    normalized = {key: _d(value) for key, value in weights.items()}
    if any(value < 0 for value in normalized.values()):
        raise ValueError("weights cannot be negative")
    total = sum(normalized.values(), Decimal("0"))
    if total <= 0:
        raise ValueError("weights must have a positive sum")
    return sum((_d(returns[key]) * normalized[key] for key in sorted(returns)), Decimal("0")) / total


def equal_weight_return(returns):
    if not returns:
        raise ValueError("empty return basket")
    return sum((_d(returns[key]) for key in sorted(returns)), Decimal("0")) / Decimal(len(returns))


def normalize_weights(weights):
    values = {key: _d(value) for key, value in weights.items()}
    if not values or any(value < 0 for value in values.values()):
        raise ValueError("weights must be non-empty and non-negative")
    total = sum(values.values(), Decimal("0"))
    if total <= 0:
        raise ValueError("weights must have a positive sum")
    return {key: values[key] / total for key in sorted(values)}


def drift_weights(weights, returns):
    if set(weights) != set(returns):
        raise ValueError("weights and returns must have identical constituents")
    grown = {
        key: _d(weights[key]) * (Decimal("1") + _d(returns[key]))
        for key in weights
    }
    if any(value < 0 for value in grown.values()):
        raise ValueError("portfolio value cannot become negative")
    return normalize_weights(grown)
