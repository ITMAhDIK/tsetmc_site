"""Concentration measures on a weight vector that sums to 1."""
from __future__ import annotations

import math
from typing import Mapping


def hhi(weights: Mapping[str, float]) -> float:
    return math.fsum(w * w for w in (weights[k] for k in sorted(weights)))


def effective_number(weights: Mapping[str, float]) -> float:
    h = hhi(weights)
    if h <= 0:
        raise ValueError("empty or zero weights")
    return 1.0 / h


def normalized_hhi(weights: Mapping[str, float]) -> float | None:
    """(HHI - 1/n) / (1 - 1/n); undefined (None) for a single member."""
    n = len(weights)
    if n < 2:
        return None
    return (hhi(weights) - 1.0 / n) / (1.0 - 1.0 / n)


def top_n_weight(weights: Mapping[str, float], n: int) -> float:
    if n < 1:
        raise ValueError("n must be >= 1")
    return math.fsum(sorted(weights.values(), reverse=True)[:n])
