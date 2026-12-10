"""Advances / declines / unchanged over members that have a valid return."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional


@dataclass(frozen=True)
class Breadth:
    advances: int
    declines: int
    unchanged: int
    valid: int
    excluded: int
    breadth_pct: Optional[float]      # advances / valid * 100
    advance_decline: int              # advances - declines


def breadth(returns: Mapping[str, Optional[float]], unchanged_eps: float = 0.0) -> Breadth:
    """Members whose return is None are *excluded* and reported, never counted as unchanged."""
    adv = dec = unc = 0
    for k in sorted(returns):
        r = returns[k]
        if r is None:
            continue
        if r > unchanged_eps:
            adv += 1
        elif r < -unchanged_eps:
            dec += 1
        else:
            unc += 1
    valid = adv + dec + unc
    excluded = len(returns) - valid
    pct = (adv / valid * 100.0) if valid else None
    return Breadth(adv, dec, unc, valid, excluded, pct, adv - dec)
