"""Decimal-safe market capitalization helpers."""
from decimal import Decimal


def instrument_market_cap(observation):
    price = Decimal(str(observation.close))
    shares = Decimal(str(observation.shares_outstanding))
    if not price.is_finite() or not shares.is_finite() or price <= 0 or shares <= 0:
        raise ValueError("price and shares must be finite and positive")
    return price * shares


def aggregate_market_cap(observations):
    rows = list(observations)
    if not rows:
        raise ValueError("empty market-cap basket")
    return sum((instrument_market_cap(row) for row in rows), Decimal("0"))
