"""Raw TSETMC-shaped rows -> valid closes / as-of shares (invariants I1, I3, I4)."""
from __future__ import annotations

import bisect
from typing import Mapping, Optional, Sequence


def valid_close(row: Mapping[str, object]) -> Optional[float]:
    """A close counts only for a traded session: is_trading_day == 1, trades_count > 0, p_closing > 0.

    Reference rows (no trade, placeholder price) map to None.
    """
    if row.get("is_trading_day") != 1:
        return None
    if not (isinstance(row.get("trades_count"), (int, float)) and row["trades_count"] > 0):
        return None
    pc = row.get("p_closing")
    if not (isinstance(pc, (int, float)) and pc > 0):
        return None
    return float(pc)


def shares_asof(series: Sequence[tuple[str, float]], date: str) -> Optional[float]:
    """Latest share count observed on or before ``date`` (ISO strings). Never uses the future.

    ``series`` must be sorted by date ascending.
    """
    dates = [d for d, _ in series]
    i = bisect.bisect_right(dates, date)
    return None if i == 0 else float(series[i - 1][1])


def market_cap(shares: Optional[float], close: Optional[float]) -> Optional[float]:
    """shares * close, but only when both are real (I3: no cap from a reference price)."""
    if shares is None or close is None or shares <= 0 or close <= 0:
        return None
    return shares * close
