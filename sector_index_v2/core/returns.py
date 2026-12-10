"""Daily simple returns from session closes (invariants I1, I2).

A close of ``None`` means "no valid traded price that session". Returns are
defined only between two *consecutive* valid sessions. The first valid close of
an instrument is an entry and produces no return; a gap produces no return on
either side of it. No return is ever fabricated across a missing session.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence


def _valid_price(x: Optional[float]) -> bool:
    return x is not None and math.isfinite(x) and x > 0


def simple_return(prev: Optional[float], cur: Optional[float]) -> Optional[float]:
    """cur/prev - 1, or None unless both prices are valid (finite and > 0)."""
    if not (_valid_price(prev) and _valid_price(cur)):
        return None
    return cur / prev - 1.0


def daily_returns(closes: Sequence[Optional[float]]) -> list[Optional[float]]:
    """Return list aligned with ``closes``; index 0 is always None."""
    out: list[Optional[float]] = [None] * len(closes)
    for i in range(1, len(closes)):
        out[i] = simple_return(closes[i - 1], closes[i])
    return out
