"""One-session index step and chain-linking (invariant I5: previous-day weights).

``index_return_t = sum_i  w_i,t-1 * r_i,t``  and  ``contribution_i = w_i,t-1 * r_i,t``.

Missing returns (member had no valid consecutive prices) follow an explicit policy:

* ``renormalize`` (default): members without a return are left out for that
  session and the remaining previous-day weights are rescaled to sum to 1.
  ``coverage`` reports the share of previous-day weight that was usable, so the
  caller can refuse to publish a thinly covered point.
* ``zero``: the member stays in with a 0 return (a stale price). It is listed in
  ``excluded`` so the staleness is visible; this never hides the gap.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence

_SUM_TOL = 1e-9


class IndexCalculationError(ValueError):
    pass


@dataclass(frozen=True)
class MemberDay:
    member_id: str
    weight_prev: float
    ret: Optional[float]


@dataclass(frozen=True)
class IndexStep:
    index_return: Optional[float]      # None => not computable / not publishable
    coverage: float                    # share of previous-day weight with a usable return
    weights_used: Mapping[str, float]
    contributions: Mapping[str, float]
    excluded: tuple[str, ...]          # members without a return this session


def _validate(members: Sequence[MemberDay]) -> list[MemberDay]:
    if not members:
        raise IndexCalculationError("no members")
    ids = [m.member_id for m in members]
    if len(set(ids)) != len(ids):
        raise IndexCalculationError("duplicate member_id")
    for m in members:
        if not (math.isfinite(m.weight_prev) and m.weight_prev >= 0):
            raise IndexCalculationError(f"invalid weight for {m.member_id!r}: {m.weight_prev!r}")
        if m.ret is not None and not (math.isfinite(m.ret) and m.ret > -1.0):
            raise IndexCalculationError(f"invalid return for {m.member_id!r}: {m.ret!r}")
    ordered = sorted(members, key=lambda m: m.member_id)
    if abs(math.fsum(m.weight_prev for m in ordered) - 1.0) > _SUM_TOL:
        raise IndexCalculationError("previous-day weights must sum to 1")
    return ordered


def index_step(members: Sequence[MemberDay], missing_policy: str = "renormalize") -> IndexStep:
    ordered = _validate(members)
    excluded = tuple(m.member_id for m in ordered if m.ret is None)
    if missing_policy == "renormalize":
        used = [m for m in ordered if m.ret is not None]
        wsum = math.fsum(m.weight_prev for m in used)
        if not used or wsum <= 0:
            return IndexStep(None, 0.0, {}, {}, excluded)
        wu = {m.member_id: m.weight_prev / wsum for m in used}
        contrib = {m.member_id: wu[m.member_id] * m.ret for m in used}
        coverage = wsum
    elif missing_policy == "zero":
        wu = {m.member_id: m.weight_prev for m in ordered}
        contrib = {m.member_id: m.weight_prev * (m.ret or 0.0) for m in ordered}
        coverage = math.fsum(m.weight_prev for m in ordered if m.ret is not None)
    else:
        raise IndexCalculationError(f"unknown missing_policy {missing_policy!r}")
    ret = math.fsum(contrib[k] for k in sorted(contrib))
    return IndexStep(ret, coverage, wu, contrib, excluded)


def chain_level(level_prev: float, ret: Optional[float]) -> float:
    if ret is None:
        raise IndexCalculationError("cannot chain a missing return")
    if not (math.isfinite(level_prev) and level_prev > 0):
        raise IndexCalculationError("previous level must be finite and > 0")
    if not (math.isfinite(ret) and ret > -1.0):
        raise IndexCalculationError("return must be finite and > -1")
    return level_prev * (1.0 + ret)


def build_series(base_value: float, returns: Sequence[float]) -> list[float]:
    """Levels starting with ``base_value`` followed by one level per return."""
    levels = [base_value]
    for r in returns:
        levels.append(chain_level(levels[-1], r))
    return levels
