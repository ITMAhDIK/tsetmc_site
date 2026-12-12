"""Wire the formulas to a group's index series (the builder output).

Everything is computed at ONE common date ``t`` (the last calendar session) so groups are comparable.
Relative strength uses the market's OWN official benchmark (TSE members vs the TSE series, IFB / IFB Base members vs
the IFB series). A group that mixes markets has no RS until it is split by market or an approved composite
benchmark exists; the reason is reported, never papered over. Parameters marked PROVISIONAL are open owner decisions
and are echoed in the output. Nothing is annualised unless ``periods_per_year`` is given or derivable from a calendar
spanning at least one year.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Mapping, Optional, Sequence

from ..data.session_filter import market_cap, shares_asof
from . import health as H
from . import liquidity as Lq
from . import performance as P
from . import relative as R
from .breadth import breadth
from .concentration import effective_number, hhi, normalized_hhi, top_n_weight

PRICE_CODES = ("sector_cap_price", "sector_equal_price")
ALL_CODES = PRICE_CODES + ("sector_cap_total_return", "sector_equal_total_return")
MIXED_REASON = "mixed_market_group_requires_split_or_approved_composite"


@dataclass(frozen=True)
class AnalyticsConfig:
    momentum_windows: tuple = (5, 20, 60, 120, 250)
    rs_horizons: tuple = (21, 63, 126, 252)    # same as the data project's existing RS defaults
    rs_ratio_window: int = 20          # PROVISIONAL (rotation)
    rs_momentum_window: int = 5        # PROVISIONAL (rotation)
    health_window: int = 63            # PROVISIONAL: horizon of the RS / momentum / risk factors
    liquidity_window: int = 5          # PROVISIONAL
    liquidity_history: int = 20        # PROVISIONAL
    periods_per_year: Optional[float] = None   # None -> derived from the calendar when it spans >= 1 year
    health_min_confidence: float = 0.6         # PROVISIONAL


def derive_periods_per_year(calendar: Sequence[str]) -> Optional[int]:
    """Sessions in the trailing 365 calendar days, only when the calendar covers at least that long."""
    if len(calendar) < 2:
        return None
    last = date.fromisoformat(calendar[-1])
    start = last - timedelta(days=365)
    if date.fromisoformat(calendar[0]) > start:
        return None
    return sum(1 for d in calendar if date.fromisoformat(d) > start)


def _aligned(points, calendar):
    by = {p.date: p for p in points if p.level is not None}
    return ([by[d].level if d in by else None for d in calendar],
            [by[d].ret if d in by else None for d in calendar])


def _suffix_without_gaps(levels, t):
    i = t
    while i >= 0 and levels[i] is not None:
        i -= 1
    return levels[i + 1: t + 1]


def _benchmark_for(res, benchmarks: Mapping[str, Mapping[str, float]]):
    """(levels | None, market | None, status). One market -> its own series; mixed/unknown -> blocked with a reason."""
    markets = tuple(getattr(res, "markets", ()) or ())
    if len(markets) > 1:
        return None, None, MIXED_REASON
    if not markets:
        return None, None, "market_unknown"
    lv = benchmarks.get(markets[0])
    return (lv, markets[0], "OK") if lv else (None, markets[0], "benchmark_missing")


def analyze_group(res, calendar: Sequence[str], bench: Optional[Mapping[str, float]], cfg: AnalyticsConfig = AnalyticsConfig(),
                  periods_per_year: Optional[float] = None, rs_status: str = "OK", market: Optional[str] = None) -> dict:
    t = len(calendar) - 1
    ppy = periods_per_year
    out: dict = {"date": calendar[t], "series": {}, "benchmark_market": market, "rs_status": rs_status}
    prof = getattr(getattr(res, "config", None), "profile_id", None)
    out["methodology_profile"] = {"id": prof, "status": getattr(getattr(res, "config", None), "profile_status", None)}
    for code in ALL_CODES:
        if code not in res.series:
            continue
        levels, rets = _aligned(res.series[code], calendar)
        sm = {"level": levels[t],
              "momentum": {n: P.momentum(levels, t, n) for n in cfg.momentum_windows},
              "acceleration_20": P.momentum_acceleration(levels, t, 20),
              "drawdown": P.drawdown_stats(_suffix_without_gaps(levels, t)) if levels[t] is not None else None,
              "chain_gaps": res.chain_gaps.get(code, 0)}
        sm["volatility"] = {n: P.volatility(rets, t, n, ppy) for n in (20, 60, 120, 250)} if ppy else None
        out["series"][code] = sm

    # relative strength and rotation: PRICE series against the market's official index only
    b_levels = [bench.get(d) for d in calendar] if bench else [None] * len(calendar)
    rot, rs = {}, {}
    if bench and any(v is not None for v in b_levels):
        for code in PRICE_CODES:
            if code not in res.series:
                continue
            g_levels, _ = _aligned(res.series[code], calendar)
            rs[code] = {n: R.rs_horizon(g_levels, b_levels, t, n) for n in cfg.rs_horizons}
            line = R.rs_line(g_levels, b_levels)
            path = R.rotation_path(line, cfg.rs_ratio_window, cfg.rs_momentum_window)
            rot[code] = {"rs_line_last": line[t], "latest": path[t], "transitions": R.transitions(path), "path": path}
    out["relative_strength"], out["rotation"] = rs, rot
    out["benchmark_basis"] = "official_index_return_treatment_unverified"

    md = [m for m in res.member_days if m.index_code == "sector_cap_price"]
    by_date: dict = {}
    for m in md:
        by_date.setdefault(m.date, []).append(m)
    ad_line, cum = [], 0
    for d in sorted(by_date):
        cum += breadth({m.ins_code: m.ret for m in by_date[d]}).advance_decline
        ad_line.append((d, cum))
    out["advance_decline_line"] = ad_line
    last_rows = by_date.get(calendar[t], [])
    out["breadth"] = breadth({m.ins_code: m.ret for m in last_rows}).__dict__ if last_rows else None
    if last_rows:
        w = {m.ins_code: m.weight_prev for m in last_rows}
        out["concentration"] = {"hhi": hhi(w), "effective_stocks": effective_number(w), "normalized_hhi": normalized_hhi(w),
                                **{f"top_{n}": top_n_weight(w, n) for n in (1, 3, 5, 10)}}
        ranked = sorted((m for m in last_rows if m.contribution is not None), key=lambda m: m.contribution)
        out["contribution"] = {"top_positive": [(m.ins_code, m.weight_prev, m.ret, m.contribution) for m in reversed(ranked[-3:])],
                               "top_negative": [(m.ins_code, m.weight_prev, m.ret, m.contribution) for m in ranked[:3]]}
    else:
        out["concentration"] = out["contribution"] = None

    def in_group(m, d):
        return any(f <= d and (to is None or d <= to) for f, to in m.intervals)
    series_total = []
    for d in calendar:
        vals = [m.values.get(d) for m in res.members if in_group(m, d)]
        series_total.append(sum(v for v in vals if v is not None) if any(v is not None for v in vals) else None)
    d = calendar[t]
    vals = {m.ins_code: m.values.get(d) for m in res.members if in_group(m, d)}
    mcs = {m.ins_code: market_cap(shares_asof(list(m.shares), d), m.closes.get(d)) for m in res.members if in_group(m, d)}
    out["liquidity"] = {**Lq.liquidity_summary(vals, mcs),
                        "momentum": Lq.liquidity_momentum(series_total, t, cfg.liquidity_window, cfg.liquidity_history)}
    out["quality"] = res.quality
    return out


def analyze_all(results: Mapping[str, object], calendar: Sequence[str],
                benchmarks: Mapping[str, Mapping[str, float]], cfg: AnalyticsConfig = AnalyticsConfig()) -> dict:
    """``benchmarks`` maps market ('TSE'/'IFB') -> official index levels {date: close}."""
    ppy = cfg.periods_per_year if cfg.periods_per_year else derive_periods_per_year(calendar)
    t = len(calendar) - 1
    w = cfg.health_window
    groups, factors = {}, {}
    for g, r in results.items():
        bench, market, status = _benchmark_for(r, benchmarks)
        a = analyze_group(r, calendar, bench, cfg, ppy, status, market)
        groups[g] = a
        s = a["series"].get("sector_cap_price", {})
        lv = _aligned(r.series["sector_cap_price"], calendar) if "sector_cap_price" in r.series else (None, None)
        gm = P.momentum(lv[0], t, w) if lv[0] and s.get("level") is not None else None
        b_levels = [bench.get(d) for d in calendar] if bench else None
        factors[g] = {
            "relative_strength": R.rs_horizon(lv[0], b_levels, t, w) if lv[0] and b_levels else None,
            "momentum": gm,
            "breadth": (a["breadth"] or {}).get("breadth_pct"),
            "liquidity": a["liquidity"].get("turnover"),
            "risk": P.volatility(lv[1], t, w, ppy) if ppy and lv[1] and s.get("level") is not None else None,
        }
    return {"date": calendar[t], "periods_per_year": ppy,
            "periods_per_year_source": "config" if cfg.periods_per_year else ("derived_from_calendar" if ppy else "unavailable"),
            "provisional_parameters": {k: getattr(cfg, k) for k in ("rs_ratio_window", "rs_momentum_window", "health_window",
                                                                   "liquidity_window", "liquidity_history", "health_min_confidence")},
            "groups": groups, "health": H.health_scores(factors, min_confidence=cfg.health_min_confidence),
            "health_factors": factors}
