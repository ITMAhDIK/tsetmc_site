"""Relative strength and the Tloomberg rotation quadrants.

This is NOT the JdK RS-Ratio / RS-Momentum of Relative Rotation Graphs and must not be named RRG.
Definitions used here:

  RS line        L_t = 100 * (G_t / B_t) / (G_0 / B_0)            (group over benchmark, base 100)
  RS-Ratio_t     = 100 * L_t / mean(L_{t-n+1..t})                 (strength versus its own n-session mean)
  RS-Momentum_t  = 100 * Ratio_t / Ratio_{t-m}                    (direction of that strength)
  Quadrant: Leading  Ratio > 100 and Mom > 100;   Weakening Ratio > 100 and Mom <= 100;
            Improving Ratio <= 100 and Mom > 100; Lagging   Ratio <= 100 and Mom <= 100.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

from .stats import mean


def relative_strength(group_return: float, benchmark_return: float) -> float:
    """(1 + Rg) / (1 + Rb) - 1 for compounded returns over the same horizon and sessions."""
    if group_return <= -1 or benchmark_return <= -1:
        raise ValueError("returns must be > -1")
    return (1.0 + group_return) / (1.0 + benchmark_return) - 1.0


def rs_line(group_levels: Sequence[Optional[float]], bench_levels: Sequence[Optional[float]]) -> list[Optional[float]]:
    if len(group_levels) != len(bench_levels):
        raise ValueError("series must be date-aligned (same length)")
    base = None
    out: list[Optional[float]] = []
    for g, b in zip(group_levels, bench_levels):
        if g is None or b is None or not (g > 0 and b > 0):
            out.append(None)
            continue
        ratio = g / b
        if base is None:
            base = ratio
        out.append(100.0 * ratio / base)
    return out


def rs_ratio(line: Sequence[Optional[float]], t: int, n: int) -> Optional[float]:
    if n < 1 or t - n + 1 < 0:
        return None
    w = line[t - n + 1: t + 1]
    if any(v is None for v in w):
        return None
    return 100.0 * line[t] / mean(w)


def rs_momentum(ratio: Sequence[Optional[float]], t: int, m: int) -> Optional[float]:
    if m < 1 or t - m < 0 or ratio[t] is None or ratio[t - m] is None:
        return None
    return 100.0 * ratio[t] / ratio[t - m]


def quadrant(ratio: Optional[float], mom: Optional[float]) -> Optional[str]:
    if ratio is None or mom is None:
        return None
    high, rising = ratio > 100.0, mom > 100.0
    return {(True, True): "Leading", (True, False): "Weakening",
            (False, True): "Improving", (False, False): "Lagging"}[(high, rising)]


def rotation_path(line: Sequence[Optional[float]], n: int, m: int) -> list[dict]:
    ratios = [rs_ratio(line, t, n) for t in range(len(line))]
    path = []
    for t in range(len(line)):
        mo = rs_momentum(ratios, t, m)
        path.append({"t": t, "rs_ratio": ratios[t], "rs_momentum": mo, "quadrant": quadrant(ratios[t], mo)})
    return path


def transitions(path: Sequence[dict]) -> list[tuple[int, str, str]]:
    """(t, from, to) whenever the quadrant changes between consecutive *defined* points."""
    out, last = [], None
    for p in path:
        q = p["quadrant"]
        if q is None:
            continue
        if last is not None and q != last:
            out.append((p["t"], last, q))
        last = q
    return out


def rs_horizon(group_levels: Sequence[Optional[float]], bench_levels: Sequence[Optional[float]],
               t: int, n: int) -> Optional[float]:
    """RS over n actual sessions: (G_t / G_(t-n)) / (B_t / B_(t-n)) - 1  (= prod(1+r_g)/prod(1+r_b) - 1).

    Same definition as the data project's existing RS (horizons 21/63/126/252): EVERY level of both series in the
    n+1 point window must be present and positive. There is no forward-fill, no gap bridging and no partial window.
    """
    if n < 1 or t - n < 0 or t >= len(group_levels) or t >= len(bench_levels):
        return None
    g, b = group_levels[t - n: t + 1], bench_levels[t - n: t + 1]
    if any(v is None or not v > 0 for v in g) or any(v is None or not v > 0 for v in b):
        return None
    return (g[-1] / g[0]) / (b[-1] / b[0]) - 1.0
