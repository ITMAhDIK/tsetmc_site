"""Tloomberg Sector Health Score (analytical tool, not investment advice).

Each factor is converted to a mid-rank percentile across groups (robust to outliers, unit-free),
inverted when a higher raw value is worse, then combined with versioned weights. Missing factors are
NOT treated as zero: the weights of the available factors are renormalised and ``confidence`` reports the
share of total weight that was actually available. Below ``min_confidence`` no score is published.
"""
from __future__ import annotations

from typing import Mapping, Optional

from .stats import percentile_rank

WEIGHTS_VERSION = "1.0.0"
# Starting point from the product brief, not an empirical optimum.
DEFAULT_WEIGHTS = {"relative_strength": 0.20, "momentum": 0.20, "breadth": 0.25, "liquidity": 0.15, "risk": 0.20}
DEFAULT_DIRECTION = {"relative_strength": 1, "momentum": 1, "breadth": 1, "liquidity": 1, "risk": -1}


def health_scores(factors: Mapping[str, Mapping[str, Optional[float]]],
                  weights: Mapping[str, float] = DEFAULT_WEIGHTS,
                  direction: Mapping[str, int] = DEFAULT_DIRECTION,
                  min_confidence: float = 0.6) -> dict:
    """factors[group][factor] -> raw value or None. All groups must refer to the SAME date."""
    if abs(sum(weights.values()) - 1.0) > 1e-9:
        raise ValueError("weights must sum to 1")
    pct: dict = {g: {} for g in factors}
    for f in weights:
        vals = {g: factors[g].get(f) for g in factors if factors[g].get(f) is not None}
        if len(vals) < 2:          # a rank needs at least two groups
            continue
        pop = list(vals.values())
        for g, v in vals.items():
            p = percentile_rank(v, pop)
            pct[g][f] = p if direction[f] > 0 else 100.0 - p
    out = {}
    for g in sorted(factors):
        avail = {f: w for f, w in weights.items() if f in pct[g]}
        conf = sum(avail.values())
        score = None
        if avail and conf >= min_confidence:
            score = sum(pct[g][f] * w for f, w in avail.items()) / conf
        out[g] = {"score": score, "confidence": conf, "components": dict(pct[g]),
                  "weights_version": WEIGHTS_VERSION}
    return out
