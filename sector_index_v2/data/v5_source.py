"""Read-only adapter over the tsetmc_holders schema v5 SQLite (never writes).

Membership follows docs/BRSAPI_INTEGRATION.md of that project: a classification observation applies
from its observation date forward until a different group is observed; it is never projected into
the past. Rows with verified ``source_effective_date`` / ``backfilled_verified`` and an explicit
``effective_from`` use that interval instead.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from typing import Optional

from ..core.builder import BuildConfig, GroupIndexResult, MemberData, build_group_indices
from .session_filter import valid_close

_VERIFIED_BASES = {"source_effective_date", "backfilled_verified"}


def _day(ts: str) -> str:
    return str(ts)[:10]


def _minus_one_day(d: str) -> str:
    return (date.fromisoformat(d) - timedelta(days=1)).isoformat()


class V5Source:
    def __init__(self, path: str):
        self.con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.con.row_factory = sqlite3.Row

    def close(self) -> None:
        self.con.close()

    def _has(self, table: str) -> bool:
        return self.con.execute("select 1 from sqlite_master where type='table' and name=?", (table,)).fetchone() is not None

    def universe(self) -> Optional[dict]:
        """ins_code -> symbol for eligible ordinary equities; None when the table is absent."""
        if not self._has("equity_universe"):
            return None
        rows = self.con.execute("select ins_code, symbol from equity_universe where kind='ordinary_equity' and decision='eligible'")
        return {r["ins_code"]: r["symbol"] for r in rows}

    def closes(self, ins: str) -> dict:
        out = {}
        for r in self.con.execute("select date,is_trading_day,trades_count,p_closing from trading_days where ins_code=? order by date", (ins,)):
            c = valid_close(dict(r))
            if c is not None:
                out[r["date"]] = c
        return out

    def calendar(self, ins_codes) -> list:
        ph = ",".join("?" * len(ins_codes))
        rows = self.con.execute(f"select distinct date from trading_days where is_trading_day=1 and trades_count>0 and ins_code in ({ph}) order by date", list(ins_codes))
        return [r["date"] for r in rows]

    def adjusted(self, ins: str) -> dict:
        if not self._has("instrument_adjusted_prices"):
            return {}
        prov = self.con.execute("select provider from instrument_adjusted_prices where ins_code=? group by provider order by count(*) desc, provider limit 1", (ins,)).fetchone()
        if not prov:
            return {}
        return {r["date"]: float(r["close"]) for r in self.con.execute(
            "select date, close from instrument_adjusted_prices where ins_code=? and provider=? and close>0 order by date", (ins, prov["provider"]))}

    def shares(self, ins: str) -> list:
        return [(r["date"], float(r["total_shares"])) for r in self.con.execute(
            "select date,total_shares from company_share_counts where ins_code=? and data_available=1 and total_shares is not null and total_shares>0 order by date", (ins,))]

    def event_dates(self, ins: str) -> set:
        ev = set()
        if self._has("price_adjustment_observations"):
            ev |= {r["date"] for r in self.con.execute("select date from price_adjustment_observations where ins_code=?", (ins,))}
        ev |= {r["date"] for r in self.con.execute(
            "select date from company_share_counts where ins_code=? and total_shares_change is not null and total_shares_change<>0", (ins,))}
        return ev

    def membership(self, level: str = "sector") -> tuple:
        """Returns ({group_code: {ins_code: [(from, to|None)]}}, {group_code: name}). Forward-only."""
        code_col, name_col = ("sector_code", "sector_name") if level == "sector" else ("subsector_code", "subsector_name")
        rows = self.con.execute(f"select ins_code, observed_at, effective_from, effective_to, {code_col} g, {name_col} n, membership_basis from instrument_classification_history where {code_col} is not null and {code_col}<>'' order by ins_code, observed_at").fetchall()
        by_ins: dict = {}
        for r in rows:
            by_ins.setdefault(r["ins_code"], []).append(r)
        groups: dict = {}
        names: dict = {}
        for ins, obs in by_ins.items():
            segs = []   # (group, start, explicit_end)
            for r in obs:
                names.setdefault(r["g"], r["n"])
                if r["membership_basis"] in _VERIFIED_BASES and r["effective_from"]:
                    segs.append((r["g"], r["effective_from"], r["effective_to"], True))
                elif segs and segs[-1][0] == r["g"] and not segs[-1][3]:
                    continue                       # same group re-observed: segment continues
                else:
                    segs.append((r["g"], _day(r["observed_at"]), None, False))
            for i, (g, start, end, explicit) in enumerate(segs):
                if end is None and i + 1 < len(segs) and segs[i + 1][0] != g:
                    end = _minus_one_day(segs[i + 1][1])
                groups.setdefault(g, {}).setdefault(ins, []).append((start, end))
        return groups, names


def build_from_v5(path: str, level: str = "sector", cfg: BuildConfig = BuildConfig()) -> dict:
    """Build the four core series for every group that has members. Returns {group_code: GroupIndexResult}."""
    src = V5Source(path)
    try:
        uni = src.universe()
        groups, _ = src.membership(level)
        all_ins = sorted({i for g in groups.values() for i in g if uni is None or i in uni})
        if not all_ins:
            return {}
        calendar = src.calendar(all_ins)
        cache: dict = {}

        def member(ins: str, intervals) -> MemberData:
            if ins not in cache:
                cache[ins] = (src.closes(ins), src.adjusted(ins), src.shares(ins), src.event_dates(ins))
            c, a, s, e = cache[ins]
            return MemberData(ins, (uni or {}).get(ins, ins), c, a, s, e, intervals)

        out = {}
        for g in sorted(groups):
            members = [member(i, iv) for i, iv in sorted(groups[g].items()) if uni is None or i in uni]
            if members:
                out[g] = build_group_indices(g, members, calendar, cfg)
        return out
    finally:
        src.close()
