"""Trading activity measures. Numerator and denominator always use the SAME member set."""
from __future__ import annotations

from typing import Mapping, Optional, Sequence

from .stats import mean, median


def liquidity_summary(values: Mapping[str, Optional[float]], mcaps: Mapping[str, Optional[float]]) -> dict:
    """Total / median traded value, active symbols (value > 0) and turnover = total value / total market cap,
    where turnover is computed only over members that have BOTH a value and a positive market cap."""
    present = {k: v for k, v in values.items() if v is not None and v >= 0}
    both = [k for k in present if mcaps.get(k) is not None and mcaps[k] > 0]
    num = sum(present[k] for k in both)
    den = sum(mcaps[k] for k in both)
    return {
        "members_with_value": len(present),
        "total_value": sum(present.values()) if present else None,
        "median_value": median(list(present.values())) if present else None,
        "active_symbols": sum(1 for v in present.values() if v > 0),
        "turnover": (num / den) if den > 0 else None,
        "turnover_members": len(both),
    }


def liquidity_momentum(total_values: Sequence[Optional[float]], t: int, n: int, hist: int) -> Optional[float]:
    """mean(V[t-n+1..t]) / mean(V[t-n-hist+1..t-n]) - 1 ; None if either window is incomplete or the base is 0."""
    lo_r, lo_h = t - n + 1, t - n - hist + 1
    if n < 1 or hist < 1 or lo_h < 0 or t >= len(total_values):
        return None
    rec, old = total_values[lo_r: t + 1], total_values[lo_h: t - n + 1]
    if any(v is None for v in rec) or any(v is None for v in old):
        return None
    base = mean(old)
    return None if base <= 0 else mean(rec) / base - 1.0
