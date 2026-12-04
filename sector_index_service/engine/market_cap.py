from __future__ import annotations
from dataclasses import dataclass
from math import isfinite

@dataclass(frozen=True)
class MarketCap:
    instrument_id: str
    price: float
    shares: float
    value: float

def market_cap(instrument_id: str, price: float, shares: float) -> MarketCap:
    if not isfinite(float(price)) or not isfinite(float(shares)) or price <= 0 or shares <= 0:
        raise ValueError("price and shares must be finite and positive")
    return MarketCap(instrument_id, float(price), float(shares), float(price) * float(shares))

def capitalization_weights(values: dict[str, float]) -> dict[str, float]:
    clean = {k: float(v) for k, v in values.items() if float(v) > 0}
    total = sum(clean.values())
    if not clean or total <= 0:
        return {}
    return {k: v / total for k, v in clean.items()}
