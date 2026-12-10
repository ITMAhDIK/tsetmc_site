"""Divisor formulation: level = total_market_cap / divisor.

A non-price change in capitalisation (share-count change, membership change)
re-scales the divisor so the level does not jump. With cap weights this is
mathematically equivalent to chain-linking previous-day-weighted returns, which
the test-suite uses as an independent cross-check of both formulations.
"""
from __future__ import annotations

import math


def _pos(x: float, name: str) -> float:
    if not (math.isfinite(x) and x > 0):
        raise ValueError(f"{name} must be finite and > 0, got {x!r}")
    return x


def initial_divisor(total_mcap: float, base_level: float) -> float:
    return _pos(total_mcap, "total_mcap") / _pos(base_level, "base_level")


def level(total_mcap: float, divisor: float) -> float:
    return _pos(total_mcap, "total_mcap") / _pos(divisor, "divisor")


def adjust_divisor(divisor: float, mcap_before: float, mcap_after: float) -> float:
    """New divisor so that ``mcap_after / D_new == mcap_before / D_old``.

    Both capitalisations must be measured at the same prices (the event-session
    closes): ``mcap_before`` with the old share counts / membership and
    ``mcap_after`` with the new ones.
    """
    return _pos(divisor, "divisor") * _pos(mcap_after, "mcap_after") / _pos(mcap_before, "mcap_before")
