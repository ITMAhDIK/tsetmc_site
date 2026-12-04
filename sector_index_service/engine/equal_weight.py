from __future__ import annotations
from collections import defaultdict
from datetime import date

def equal_weights(instrument_ids: list[str] | tuple[str, ...]) -> dict[str, float]:
    members = sorted(set(instrument_ids))
    if not members:
        return {}
    weight = 1.0 / len(members)
    return {symbol: weight for symbol in members}

def rebalance_key(iso_date: str, frequency: str = "monthly") -> str:
    d = date.fromisoformat(iso_date)
    if frequency == "monthly":
        return f"{d.year:04d}-{d.month:02d}"
    if frequency == "quarterly":
        return f"{d.year:04d}-Q{(d.month - 1) // 3 + 1}"
    raise ValueError("frequency must be monthly or quarterly")

def weighted_return(returns: dict[str, float], weights: dict[str, float]) -> float:
    active = {k: w for k, w in weights.items() if k in returns}
    total = sum(active.values())
    if total <= 0:
        raise ValueError("no weighted constituents have valid returns")
    # Do not silently dilute the index when a constituent has a missing return.
    normalized = {k: w / total for k, w in active.items()}
    return sum(normalized[k] * returns[k] for k in normalized)
