"""Series comparison used for reconciliation and for the (still blocked) official-benchmark gate.

``compare_series`` works on date -> value maps and only uses the dates present in BOTH. It reports facts,
it does not decide acceptance: no pass/fail threshold is defined here (none has been justified yet).
"""
from __future__ import annotations

import math
from typing import Mapping, Optional

_CODES = ("sector_cap_price", "sector_equal_price", "sector_cap_total_return", "sector_equal_total_return")


def compare_series(a: Mapping[str, Optional[float]], b: Mapping[str, Optional[float]], top: int = 5) -> dict:
    common = sorted(d for d in a if d in b and a[d] is not None and b[d] is not None)
    n = len(common)
    if n == 0:
        return {"n_common": 0}
    x, y = [a[d] for d in common], [b[d] for d in common]
    diff = [p - q for p, q in zip(x, y)]
    mean_x, mean_y = math.fsum(x) / n, math.fsum(y) / n
    sxx = math.fsum((p - mean_x) ** 2 for p in x)
    syy = math.fsum((q - mean_y) ** 2 for q in y)
    sxy = math.fsum((p - mean_x) * (q - mean_y) for p, q in zip(x, y))
    corr = sxy / math.sqrt(sxx * syy) if n >= 2 and sxx > 0 and syy > 0 else None
    cum_a = math.prod(1 + p for p in x) - 1
    cum_b = math.prod(1 + q for q in y) - 1
    worst = sorted(range(n), key=lambda i: -abs(diff[i]))[:top]
    return {
        "n_common": n, "first_date": common[0], "last_date": common[-1],
        "correlation": corr,
        "mean_daily_difference": math.fsum(diff) / n,          # tracking difference per session (a - b)
        "mae": math.fsum(abs(d) for d in diff) / n,
        "rmse": math.sqrt(math.fsum(d * d for d in diff) / n),
        "max_abs_deviation": abs(diff[worst[0]]), "max_abs_deviation_date": common[worst[0]],
        "cumulative_return_a": cum_a, "cumulative_return_b": cum_b, "cumulative_difference": cum_a - cum_b,
        "largest_deviation_dates": [(common[i], diff[i]) for i in worst],
    }


def series_returns(res, code: str) -> dict:
    return {p.date: p.ret for p in res.series.get(code, []) if p.status == "OK" and p.ret is not None}


# Documented in tsetmc_holders docs/CLAUDE_SECTOR_INDEX_HANDOFF.md (services/instrument_analytics.py::build_group_rotation)
DOCUMENTED_PAIRS = {
    ("sector_equal_total_return", "group_total_return"):
        "their field = simple mean of members' Type-3 total returns (daily-reset equal weight); like-for-like only with equal_rebalance='daily'",
    ("sector_cap_total_return", "cap_weighted_return"):
        "their field = sum(ret*cap)/sum(cap); the provenance and date of their cap input are unverified (ours: previous-day price x as-of shares)",
}


def reconcile_group(res, persisted: Mapping[str, Mapping]) -> dict:
    """Compare each of our four daily-return series with both persisted group-return fields of the data project.

    Pairs documented by the data project are flagged ``documented_pair`` with their stated meaning; the others are
    informational. The persisted values are an independent implementation, not an official benchmark.
    """
    theirs = {f: {d: v.get(f) for d, v in persisted.items()} for f in ("group_total_return", "cap_weighted_return")}
    out = {"persisted_dates": len(persisted),
           "persisted_conflicting_variants": sum(1 for v in persisted.values() if v.get("variants", 1) > 1)}
    daily = getattr(getattr(res, "config", None), "equal_rebalance", None) == "daily"
    for code in _CODES:
        if code in res.series:
            mine = series_returns(res, code)
            for field, series in theirs.items():
                r = compare_series(mine, series)
                note = DOCUMENTED_PAIRS.get((code, field))
                r["documented_pair"] = note is not None
                if note:
                    r["documented_meaning"] = note
                if (code, field) == ("sector_equal_total_return", "group_total_return"):
                    r["like_for_like"] = daily
                out[f"{code}__vs__{field}"] = r
    return out
