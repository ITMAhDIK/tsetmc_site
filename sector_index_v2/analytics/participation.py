"""Cross-sectional participation, dispersion, trend and volume breadth. Missing data is excluded and counted."""
from __future__ import annotations

import math
from typing import Mapping, Optional, Sequence

from .stats import clean, mean, median, quantile, sample_std


def median_return(returns: Mapping[str, Optional[float]]) -> Optional[float]:
    v = clean(returns.values())
    return median(v) if v else None


def chain_median_index(daily_medians: Sequence[Optional[float]], base: float = 100.0) -> list[Optional[float]]:
    """Chain-linked analytic series of daily median returns (an analytic measure, not an official index).
    A session with no median leaves the level unchanged and is reported as None at that position."""
    level, out = base, []
    for r in daily_medians:
        if r is None:
            out.append(None)
        else:
            level *= 1.0 + r
            out.append(level)
    return out


def dispersion(returns: Mapping[str, Optional[float]]) -> dict:
    """Cross-sectional std (sample), IQR (type-7 quantiles) and unscaled MAD around the median."""
    v = clean(returns.values())
    if not v:
        return {"n": 0, "std": None, "iqr": None, "mad": None}
    med = median(v)
    return {"n": len(v), "std": sample_std(v),
            "iqr": quantile(v, 0.75) - quantile(v, 0.25),
            "mad": median([abs(x - med) for x in v])}


def trend_participation(closes: Mapping[str, Sequence[Optional[float]]], t: int, n: int) -> dict:
    """Share of members with close_t > SMA_n(t). A member needs n consecutive valid closes ending at t."""
    above = valid = nh = 0
    for k in sorted(closes):
        s = closes[k]
        w = s[t - n + 1: t + 1] if (t - n + 1 >= 0 and t < len(s)) else None
        if not w or len(w) < n or any(x is None or not math.isfinite(x) for x in w):
            nh += 1
            continue
        valid += 1
        if w[-1] > mean(w):
            above += 1
    return {"above": above, "valid": valid, "not_enough_history": nh,
            "pct_above": (above / valid * 100.0) if valid else None}


def up_down_volume(returns: Mapping[str, Optional[float]], volumes: Mapping[str, Optional[float]]) -> dict:
    up = down = flat = 0.0
    excluded = 0
    for k in sorted(returns):
        r, v = returns[k], volumes.get(k)
        if r is None or v is None or v < 0:
            excluded += 1
            continue
        if r > 0:
            up += v
        elif r < 0:
            down += v
        else:
            flat += v
    total = up + down + flat
    return {"up_volume": up, "down_volume": down, "flat_volume": flat, "excluded": excluded,
            "up_ratio": up / total if total else None, "down_ratio": down / total if total else None}
