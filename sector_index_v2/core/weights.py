"""Weighting schemes. All functions are pure and order-independent.

Sums use math.fsum and members are processed in sorted-id order so that the
output is bit-identical for any input ordering (invariant I9).
"""
from __future__ import annotations

import math
from typing import Mapping

_TOL = 1e-12


class WeightError(ValueError):
    pass


def _check_positive(caps: Mapping[str, float]) -> None:
    if not caps:
        raise WeightError("no members")
    for k, v in caps.items():
        if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
            raise WeightError(f"non-positive or non-finite cap for {k!r}: {v!r}")


def cap_weights(caps: Mapping[str, float]) -> dict[str, float]:
    """w_i = cap_i / sum(cap). Every cap must be finite and > 0."""
    _check_positive(caps)
    total = math.fsum(caps[k] for k in sorted(caps))
    return {k: caps[k] / total for k in sorted(caps)}


def equal_weights(member_ids) -> dict[str, float]:
    ids = sorted(set(member_ids))
    if not ids:
        raise WeightError("no members")
    return {k: 1.0 / len(ids) for k in ids}


def capped_weights(caps: Mapping[str, float], max_weight: float) -> dict[str, float]:
    """Cap-proportional weights with a per-member ceiling, excess redistributed.

    Members whose proportional share would exceed ``max_weight`` are fixed at
    the ceiling; the remaining weight is shared among the others in proportion
    to their caps. Repeated until nobody breaches (members that were below the
    ceiling can cross it after redistribution). Infeasible when
    ``n * max_weight < 1``.
    """
    _check_positive(caps)
    n = len(caps)
    if not (math.isfinite(max_weight) and 0 < max_weight <= 1):
        raise WeightError("max_weight must be in (0, 1]")
    if n * max_weight < 1 - _TOL:
        raise WeightError(f"infeasible: {n} members * cap {max_weight} < 1")
    ids = sorted(caps)
    fixed: set[str] = set()
    while True:
        free = [k for k in ids if k not in fixed]
        remaining = 1.0 - max_weight * len(fixed)
        if not free:  # only reachable when n * max_weight == 1
            return {k: max_weight for k in ids}
        free_sum = math.fsum(caps[k] for k in free)
        cand = {k: remaining * caps[k] / free_sum for k in free}
        over = [k for k in free if cand[k] > max_weight + _TOL]
        if not over:
            break
        fixed.update(over)
    out = {k: max_weight for k in fixed}
    out.update(cand)
    return {k: out[k] for k in ids}
