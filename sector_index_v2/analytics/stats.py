"""Small, explicit statistics helpers (no hidden defaults)."""
from __future__ import annotations

import math
from typing import Optional, Sequence


def clean(values) -> list[float]:
    """Drop None / non-finite values (callers report how many were dropped)."""
    return [float(v) for v in values if v is not None and math.isfinite(v)]


def mean(xs: Sequence[float]) -> float:
    if not xs:
        raise ValueError("empty")
    return math.fsum(xs) / len(xs)


def sample_std(xs: Sequence[float]) -> Optional[float]:
    """Sample standard deviation (n-1). None when n < 2."""
    if len(xs) < 2:
        return None
    m = mean(xs)
    return math.sqrt(math.fsum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def quantile(xs: Sequence[float], q: float) -> float:
    """Linear interpolation between order statistics (type 7: h = (n-1) q)."""
    if not xs:
        raise ValueError("empty")
    if not 0 <= q <= 1:
        raise ValueError("q must be in [0, 1]")
    s = sorted(xs)
    h = (len(s) - 1) * q
    lo = math.floor(h)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (h - lo) * (s[hi] - s[lo])


def median(xs: Sequence[float]) -> float:
    return quantile(xs, 0.5)


def percentile_rank(value: float, population: Sequence[float]) -> float:
    """Mid-rank percentile in [0, 100]: (count_below + 0.5 * count_equal) / n * 100."""
    if not population:
        raise ValueError("empty population")
    below = sum(1 for p in population if p < value)
    equal = sum(1 for p in population if p == value)
    return (below + 0.5 * equal) / len(population) * 100.0
