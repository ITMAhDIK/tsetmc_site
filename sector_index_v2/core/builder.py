"""Group index builder: the four core series from member panels (F5).

Series produced per group (all chain-linked from ``base_value``, previous-day weights):

* ``sector_cap_price``          cap weights, raw closes
* ``sector_equal_price``        equal weights with periodic rebalance + drift, raw closes
* ``sector_cap_total_return``   cap weights, vendor-adjusted closes (proxy; DPS is NOT added again)
* ``sector_equal_total_return`` equal weights, vendor-adjusted closes

Policies (all explicit and reported, never silent):

* A member without a traded close today has no return today (excluded, weights renormalised).
* A return may span at most ``max_gap_sessions`` non-trading sessions; the price used for the
  weight of such a member is stale and its age is reported.
* Raw-price returns are NOT computed across a corporate-action date (price-adjustment record or
  share-count change): the member is excluded for that interval (``corporate_action_unresolved``).
* New members get no fabricated return: with cap weights they need a previous-day market cap;
  with equal weights they join only at the next rebalance.
* A day whose usable weight is below ``min_coverage`` is not published (level None) and the chain
  continues from the last published level; the lost move is counted, not invented.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Optional, Sequence

from .. import METHODOLOGY_VERSION
from ..data.session_filter import market_cap, shares_asof
from .engine import MemberDay, chain_level, index_step
from .weights import WeightError, cap_weights, capped_weights

INDEX_CODES = {
    ("cap", "raw"): "sector_cap_price",
    ("equal", "raw"): "sector_equal_price",
    ("cap", "adjusted"): "sector_cap_total_return",
    ("equal", "adjusted"): "sector_equal_total_return",
}


CAPPED_CODE = {("capped", "raw"): "sector_capped_price"}


def index_codes(cfg: "BuildConfig") -> dict:
    return {**INDEX_CODES, **(CAPPED_CODE if cfg.max_weight is not None else {})}


@dataclass(frozen=True)
class BuildConfig:
    base_value: float = 1000.0
    max_gap_sessions: int = 5          # PROVISIONAL default; owner decision pending (MASTER_PLAN §6)
    min_coverage: float = 0.8          # PROVISIONAL default; owner decision pending
    equal_rebalance: str = "monthly"   # daily | monthly | quarterly (Gregorian keys in v1.0.0)
    max_weight: Optional[float] = None  # when set, also build sector_capped_price (cap weights with a ceiling)
    methodology_version: str = METHODOLOGY_VERSION


@dataclass
class MemberData:
    ins_code: str
    symbol: str
    closes: Mapping[str, float]                 # date -> valid traded close (raw)
    adj_closes: Mapping[str, float]             # date -> vendor-adjusted close
    shares: Sequence[tuple[str, float]]         # sorted (date, issued shares)
    events: set                                 # dates with a corporate-action record
    intervals: Sequence[tuple[str, Optional[str]]]  # inclusive (from, to|None) group membership
    values: Mapping[str, float] = field(default_factory=dict)       # date -> traded value (liquidity)
    adj_lineage: Optional[Mapping] = None                           # type-3 download lineage (quality evidence)


@dataclass(frozen=True)
class IndexPoint:
    date: str
    level: Optional[float]
    ret: Optional[float]
    coverage: Optional[float]
    n_scope: int
    n_used: int
    status: str            # BASE | OK | LOW_COVERAGE | NO_RETURN


@dataclass(frozen=True)
class MemberDayRecord:
    index_code: str
    date: str
    ins_code: str
    weight_prev: float
    ret: Optional[float]
    contribution: Optional[float]
    reason: Optional[str]
    price_age: int


@dataclass
class GroupIndexResult:
    group_code: str
    series: dict = field(default_factory=dict)       # index_code -> list[IndexPoint]
    member_days: list = field(default_factory=list)  # list[MemberDayRecord]
    chain_gaps: dict = field(default_factory=dict)   # index_code -> unpublished sessions
    quality: dict = field(default_factory=dict)      # evidence about the inputs behind the total-return series
    members: list = field(default_factory=list)      # the MemberData used (read-only reference for analytics)


def _in_group(intervals, d: str) -> bool:
    return any(f <= d and (t is None or d <= t) for f, t in intervals)


def _last_valid(series: Mapping[str, float], dates: Sequence[str], k: int, max_gap: int):
    """Latest (index, value) at or before position k with k - index <= max_gap, else None."""
    for j in range(k, max(-1, k - max_gap - 1), -1):
        v = series.get(dates[j])
        if v is not None:
            return j, v
    return None


def _rebalance_key(d: str, mode: str) -> str:
    if mode == "daily":
        return d
    if mode == "monthly":
        return d[:7]
    if mode == "quarterly":
        return f"{d[:4]}Q{(int(d[5:7]) - 1) // 3}"
    raise ValueError(f"unknown equal_rebalance {mode!r}")


def _member_return(m: MemberData, dates, k: int, basis: str, cfg: BuildConfig, raw_prev):
    today = dates[k]
    if basis == "raw":
        cur = m.closes.get(today)
        if cur is None:
            return None, "no_valid_price_today"
        if raw_prev is None:
            return None, "no_recent_valid_price"
        j, p0 = raw_prev
        if any(dates[j] < e <= today for e in m.events):
            return None, "corporate_action_unresolved"
        return cur / p0 - 1.0, None
    cur = m.adj_closes.get(today)
    if cur is None:
        return None, "no_adjusted_price_today"
    prev = _last_valid(m.adj_closes, dates, k - 1, cfg.max_gap_sessions)
    if prev is None:
        return None, "no_recent_adjusted_price"
    return cur / prev[1] - 1.0, None


def build_group_indices(group_code: str, members: Sequence[MemberData],
                        calendar: Sequence[str], cfg: BuildConfig = BuildConfig()) -> GroupIndexResult:
    dates = list(calendar)
    if dates != sorted(set(dates)):
        raise ValueError("calendar must be strictly increasing and unique")
    codes = index_codes(cfg)
    res = GroupIndexResult(group_code, {c: [] for c in codes.values()},
                           [], {c: 0 for c in codes.values()}, members=list(members))
    level: dict = {c: None for c in codes.values()}
    holdings: dict = {("equal", "raw"): {}, ("equal", "adjusted"): {}}

    for k in range(1, len(dates)):
        prev, today = dates[k - 1], dates[k]
        scope = [m for m in members if _in_group(m.intervals, prev)]
        raw_prev = {m.ins_code: _last_valid(m.closes, dates, k - 1, cfg.max_gap_sessions) for m in scope}
        eligible = sorted(i for i, lv in raw_prev.items() if lv is not None)
        rebalance = (k == 1 or _rebalance_key(prev, cfg.equal_rebalance)
                     != _rebalance_key(dates[k - 2], cfg.equal_rebalance))

        for (weighting, basis), code in codes.items():
            rets, reasons = {}, {}
            for m in scope:
                rets[m.ins_code], reasons[m.ins_code] = _member_return(m, dates, k, basis, cfg, raw_prev[m.ins_code])
            if weighting in ("cap", "capped"):
                caps = {}
                for m in scope:
                    lv = raw_prev[m.ins_code]
                    mc = market_cap(shares_asof(list(m.shares), prev), lv[1]) if lv else None
                    if mc:
                        caps[m.ins_code] = mc
                if caps and weighting == "capped":
                    try:
                        weights = capped_weights(caps, cfg.max_weight)
                    except WeightError:     # fewer members than 1 / max_weight: a ceiling cannot be honoured
                        res.chain_gaps[code] += 1
                        res.series[code].append(IndexPoint(today, None, None, None, len(caps), 0, "CAP_INFEASIBLE"))
                        continue
                else:
                    weights = cap_weights(caps) if caps else {}
            else:
                h = holdings[(weighting, basis)]
                if rebalance or not h:
                    h = {i: 1.0 for i in eligible}
                else:
                    h = {i: v for i, v in h.items() if i in set(eligible)} or {i: 1.0 for i in eligible}
                tot = sum(h.values())
                weights = {i: v / tot for i, v in sorted(h.items())} if h else {}
                holdings[(weighting, basis)] = h

            if not weights:
                continue
            if level[code] is None:
                level[code] = cfg.base_value
                res.series[code].append(IndexPoint(prev, cfg.base_value, None, None, len(weights), 0, "BASE"))

            step = index_step([MemberDay(i, w, rets.get(i)) for i, w in weights.items()])
            if step.index_return is None:
                status, lvl = "NO_RETURN", None
            elif step.coverage < cfg.min_coverage:
                status, lvl = "LOW_COVERAGE", None
            else:
                level[code] = chain_level(level[code], step.index_return)
                status, lvl = "OK", level[code]
            if lvl is None:
                res.chain_gaps[code] += 1
            res.series[code].append(IndexPoint(today, lvl, step.index_return, step.coverage,
                                               len(weights), len(step.weights_used), status))
            by_id = {m.ins_code: raw_prev[m.ins_code] for m in scope}
            for i, w in weights.items():
                age = (k - 1 - by_id[i][0]) if by_id.get(i) else -1
                res.member_days.append(MemberDayRecord(code, today, i, w, rets.get(i),
                                                       step.contributions.get(i), reasons.get(i), age))
            if weighting == "equal":   # drift: holdings follow actual member moves
                for i in list(holdings[(weighting, basis)]):
                    if rets.get(i) is not None:
                        holdings[(weighting, basis)][i] *= 1.0 + rets[i]
    lin = [m.adj_lineage for m in members if m.adj_lineage]
    res.quality = {
        "members": len(members),
        "adjusted_missing": sum(1 for m in members if not m.adj_closes),
        "adjusted_legacy_unbatched": sum(1 for x in lin if x.get("legacy_unbatched")),
        "adjusted_history_revisions": sum(1 for x in lin if x.get("history_revision_detected")),
        "adjusted_semantics": sorted({x["semantics_status"] for x in lin if x.get("semantics_status")}),
    }
    return res
