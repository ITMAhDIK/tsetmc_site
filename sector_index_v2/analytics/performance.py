"""Return, momentum, risk and drawdown formulas on index level / return series.

Series may contain None (unpublished sessions). Nothing is interpolated: a window that touches a
None yields None. ``periods_per_year`` is always an explicit argument.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

from .stats import mean, sample_std


def _window(xs: Sequence[Optional[float]], t: int, n: int):
    if n < 1 or t - n + 1 < 0 or t >= len(xs):
        return None
    w = xs[t - n + 1: t + 1]
    return None if any(v is None or not math.isfinite(v) for v in w) else list(w)


def momentum(levels: Sequence[Optional[float]], t: int, n: int) -> Optional[float]:
    """levels[t] / levels[t-n] - 1 over n sessions."""
    if t - n < 0 or t >= len(levels):
        return None
    a, b = levels[t - n], levels[t]
    if a is None or b is None or not (a > 0 and b > 0):
        return None
    return b / a - 1.0


def momentum_acceleration(levels, t: int, n: int) -> Optional[float]:
    """momentum(t, n) - momentum(t - n, n): change of the n-session return versus the previous n sessions."""
    cur, prev = momentum(levels, t, n), momentum(levels, t - n, n)
    return None if cur is None or prev is None else cur - prev


def annualize(total_return: float, n_sessions: int, periods_per_year: float) -> float:
    if n_sessions < 1 or periods_per_year <= 0 or total_return <= -1:
        raise ValueError("invalid annualisation input")
    return (1.0 + total_return) ** (periods_per_year / n_sessions) - 1.0


def volatility(returns: Sequence[Optional[float]], t: int, n: int, periods_per_year: float) -> Optional[float]:
    """Sample std of the n returns ending at t, times sqrt(periods_per_year)."""
    w = _window(returns, t, n)
    sd = sample_std(w) if w else None
    return None if sd is None else sd * math.sqrt(periods_per_year)


def downside_deviation(returns, t: int, n: int, periods_per_year: float, mar: float = 0.0) -> Optional[float]:
    """sqrt( sum(min(0, r - mar)^2) / n ) * sqrt(periods_per_year) (target semi-deviation, denominator n)."""
    w = _window(returns, t, n)
    if not w:
        return None
    return math.sqrt(math.fsum(min(0.0, r - mar) ** 2 for r in w) / n) * math.sqrt(periods_per_year)


def drawdown_stats(levels: Sequence[Optional[float]]) -> Optional[dict]:
    """Drawdown_t = L_t / running_max_t - 1 over a series with no gaps; None if any level is missing."""
    if not levels or any(v is None or not v > 0 for v in levels):
        return None
    peak, peak_i = levels[0], 0
    max_dd, mdd_peak_i, mdd_trough_i = 0.0, 0, 0
    for i, v in enumerate(levels):
        if v > peak:
            peak, peak_i = v, i
        dd = v / peak - 1.0
        if dd < max_dd:
            max_dd, mdd_peak_i, mdd_trough_i = dd, peak_i, i
    target = levels[mdd_peak_i]
    rec = next((i for i in range(mdd_trough_i, len(levels)) if levels[i] >= target), None)
    last = len(levels) - 1
    return {
        "current_drawdown": levels[last] / peak - 1.0,
        "max_drawdown": max_dd,
        "last_peak_index": peak_i,
        "sessions_since_peak": last - peak_i,
        "max_dd_peak_index": mdd_peak_i,
        "max_dd_trough_index": mdd_trough_i,
        "recovery_sessions": None if rec is None else rec - mdd_trough_i,   # None = not yet recovered
    }


def return_over_volatility(levels, returns, t: int, n: int, periods_per_year: float) -> Optional[float]:
    """Annualised n-session return divided by annualised n-session volatility (consistent units)."""
    r, vol = momentum(levels, t, n), volatility(returns, t, n, periods_per_year)
    if r is None or not vol or vol <= 0:
        return None
    return annualize(r, n, periods_per_year) / vol


def sharpe(levels, returns, t, n, periods_per_year, risk_free_annual: Optional[float]) -> Optional[float]:
    """(annualised return - risk_free) / annualised volatility. The risk-free rate must be supplied; never assumed."""
    if risk_free_annual is None:
        raise ValueError("risk_free_annual is required (no default is assumed)")
    r, vol = momentum(levels, t, n), volatility(returns, t, n, periods_per_year)
    if r is None or not vol or vol <= 0:
        return None
    return (annualize(r, n, periods_per_year) - risk_free_annual) / vol


def sortino(levels, returns, t, n, periods_per_year, mar_annual: Optional[float]) -> Optional[float]:
    """(annualised return - MAR) / annualised downside deviation, with the per-session MAR = 0 inside the deviation."""
    if mar_annual is None:
        raise ValueError("mar_annual is required (no default is assumed)")
    r, dd = momentum(levels, t, n), downside_deviation(returns, t, n, periods_per_year)
    if r is None or not dd or dd <= 0:
        return None
    return (annualize(r, n, periods_per_year) - mar_annual) / dd


def calmar(levels, t: int, n: int, periods_per_year: float) -> Optional[float]:
    """Annualised n-session return / |max drawdown within the same window|."""
    if t - n < 0:
        return None
    w = levels[t - n: t + 1]
    st, r = drawdown_stats(w), momentum(levels, t, n)
    if st is None or r is None or st["max_drawdown"] == 0:
        return None
    return annualize(r, n, periods_per_year) / abs(st["max_drawdown"])
