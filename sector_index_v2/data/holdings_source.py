"""Read-only adapter over the tsetmc_holders SQLite (schema v5/v6): a scoped snapshot or a group sample.

Rules taken from that project's docs/SECTOR_INDEX_EXPORT_INTEGRATION.md:

* Shares: only ``basis = 'dated_instrument_history'`` with ``data_available = 1`` is an observed count.
  ``bracketed_equal_samples`` and unavailable rows are never used; the current share count is never a fallback.
* Membership: ``first_observed`` / ``brsapi_observed_snapshot`` rows are forward-only observations. Only
  ``source_effective_date`` / ``backfilled_verified`` rows with an explicit ``effective_from`` are verified intervals.
* Type-3 adjusted candles: since v6 each download replaces the active history atomically and has batch lineage.
  Semantics stay ``vendor_type3_components_unverified``; the lineage is carried through so it is never hidden.
* Official benchmarks are price-index levels whose code mapping is not independently reconciled.
"""
from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from typing import Mapping, Optional

from ..core.builder import BuildConfig, GroupIndexResult, MemberData, build_group_indices
from .session_filter import valid_close

_VERIFIED_BASES = {"source_effective_date", "backfilled_verified"}
OBSERVED_SHARES_BASIS = "dated_instrument_history"


@dataclass(frozen=True)
class AdjustedLineage:
    provider: str
    batch_id: Optional[str]
    retrieved_at: Optional[str]
    content_sha256: Optional[str]
    history_revision_detected: bool
    semantics_status: Optional[str]
    snapshot_status: Optional[str]
    legacy_unbatched: bool          # candles exist but no active download batch is recorded (pre-v6 / mixed risk)


def _day(ts: str) -> str:
    return str(ts)[:10]


def _minus_one_day(d: str) -> str:
    return (date.fromisoformat(d) - timedelta(days=1)).isoformat()


class HoldingsSource:
    def __init__(self, path: str):
        self.con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        self.con.row_factory = sqlite3.Row
        self.schema_version = self.con.execute("pragma user_version").fetchone()[0]
        self._colcache: dict = {}

    def close(self) -> None:
        self.con.close()

    def _has(self, table: str) -> bool:
        return self.con.execute("select 1 from sqlite_master where type='table' and name=?", (table,)).fetchone() is not None

    def _cols(self, table: str) -> set:
        if table not in self._colcache:
            self._colcache[table] = {r[1] for r in self.con.execute(f'pragma table_info("{table}")')}
        return self._colcache[table]

    # ---------------------------------------------------------------- universe, prices, shares
    def universe(self) -> Optional[dict]:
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

    def traded_values(self, ins: str) -> dict:
        return {r["date"]: float(r["value"]) for r in self.con.execute(
            "select date,value from trading_days where ins_code=? and is_trading_day=1 and trades_count>0 and value is not null and value>=0 order by date", (ins,))}

    def calendar(self, ins_codes) -> list:
        ph = ",".join("?" * len(ins_codes))
        rows = self.con.execute(f"select distinct date from trading_days where is_trading_day=1 and trades_count>0 and ins_code in ({ph}) order by date", list(ins_codes))
        return [r["date"] for r in rows]

    def calendar_with_jalali(self, ins_codes) -> tuple:
        """(dates, {date: jalali_date}) from the source's own jalali_date column. A date whose instruments
        disagree about its Jalali date fails closed (the rebalance calendar would be ambiguous)."""
        ph = ",".join("?" * len(ins_codes))
        rows = self.con.execute(
            f"select date, min(jalali_date) a, max(jalali_date) b from trading_days where is_trading_day=1 and trades_count>0 "
            f"and ins_code in ({ph}) group by date order by date", list(ins_codes)).fetchall()
        bad = [r["date"] for r in rows if r["a"] != r["b"]]
        if bad:
            raise ValueError(f"conflicting jalali_date for sessions: {bad[:5]}")
        return [r["date"] for r in rows], {r["date"]: r["a"] for r in rows}

    def markets(self) -> dict:
        """ins_code -> benchmark market bucket (TSE | IFB). IFB_BASE belongs to the IFB benchmark."""
        if not self._has("equity_universe"):
            return {}
        bucket = {"TSE": "TSE", "IFB": "IFB", "IFB_BASE": "IFB"}
        return {r["ins_code"]: bucket.get(r["market"]) for r in self.con.execute("select ins_code, market from equity_universe")}

    def benchmarks_by_market(self) -> dict:
        """{market: (levels, catalogue row)} for the broad-market official series. Never combines markets.
        If several broad-market rows exist for a market the lowest index_code is used and ``candidates`` says so."""
        if not self._has("market_indices"):
            return {}
        out: dict = {}
        for mk in ("TSE", "IFB"):
            rows = self.con.execute("select index_code from market_indices where market=? and index_kind='broad_market' "
                                    "order by index_code", (mk,)).fetchall()
            if not rows:
                continue
            levels, cat = self.benchmark(rows[0]["index_code"])
            if cat is not None:
                cat["candidates"] = len(rows)
            out[mk] = (levels, cat)
        return out

    def shares(self, ins: str) -> list:
        return [(r["date"], float(r["total_shares"])) for r in self.con.execute(
            "select date,total_shares from company_share_counts where ins_code=? and basis=? and data_available=1 "
            "and total_shares is not null and total_shares>0 order by date", (ins, OBSERVED_SHARES_BASIS))]

    def event_dates(self, ins: str) -> set:
        ev = set()
        if self._has("price_adjustment_observations"):
            ev |= {r["date"] for r in self.con.execute("select date from price_adjustment_observations where ins_code=?", (ins,))}
        ev |= {r["date"] for r in self.con.execute(
            "select date from company_share_counts where ins_code=? and total_shares_change is not null and total_shares_change<>0", (ins,))}
        return ev

    # ---------------------------------------------------------------- type-3 adjusted candles
    def adjusted(self, ins: str) -> tuple:
        """Returns ({date: adjusted close}, AdjustedLineage | None). Never mixes providers."""
        if not self._has("instrument_adjusted_prices"):
            return {}, None
        provider, batch, legacy = None, None, False
        if self._has("instrument_adjusted_price_batch_state"):
            rows = self.con.execute(
                "select s.provider, b.* from instrument_adjusted_price_batch_state s "
                "join instrument_adjusted_price_batches b on b.batch_id=s.active_batch_id where s.ins_code=? "
                "order by b.row_count desc, s.provider", (ins,)).fetchall()
            if rows:
                provider, batch = rows[0]["provider"], rows[0]
        if provider is None:
            prov = self.con.execute("select provider from instrument_adjusted_prices where ins_code=? group by provider "
                                    "order by count(*) desc, provider limit 1", (ins,)).fetchone()
            if not prov:
                return {}, None
            provider, legacy = prov["provider"], True
        series = {r["date"]: float(r["close"]) for r in self.con.execute(
            "select date, close from instrument_adjusted_prices where ins_code=? and provider=? and close>0 order by date", (ins, provider))}
        lin = AdjustedLineage(
            provider, batch["batch_id"] if batch else None, batch["retrieved_at"] if batch else None,
            batch["content_sha256"] if batch else None, bool(batch["history_revision_detected"]) if batch else False,
            batch["semantics_status"] if batch else None, batch["snapshot_status"] if batch else None, legacy)
        return series, lin

    # ---------------------------------------------------------------- benchmarks and persisted analytics
    def benchmark(self, index_code: str) -> tuple:
        """({date: official index close}, catalogue row | None). Price-index basis; code identity unreconciled."""
        if not self._has("market_index_daily"):
            return {}, None
        prov = self.con.execute("select provider from market_index_daily where index_code=? group by provider "
                                "order by count(*) desc, provider limit 1", (index_code,)).fetchone()
        if not prov:
            return {}, None
        levels = {r["date"]: float(r["index_close"]) for r in self.con.execute(
            "select date,index_close from market_index_daily where index_code=? and provider=? and index_close>0 order by date",
            (index_code, prov["provider"]))}
        cat = self.con.execute("select * from market_indices where index_code=?", (index_code,)).fetchone() if self._has("market_indices") else None
        return levels, (dict(cat) if cat else None)

    def persisted_group_returns(self, level: str, group_code: str) -> dict:
        """Their 1-session group returns {date: {group_total_return, cap_weighted_return, variants}} for reconciliation."""
        if not self._has("group_rotation_daily"):
            return {}
        out: dict = {}
        for r in self.con.execute(
                "select date, group_total_return gt, cap_weighted_return cw from group_rotation_daily "
                "where group_level=? and group_code=? and horizon_sessions=1 order by date", (level, group_code)):
            v = (r["gt"], r["cw"])
            e = out.setdefault(r["date"], {"vals": set(), "group_total_return": r["gt"], "cap_weighted_return": r["cw"]})
            e["vals"].add(v)
        return {d: {"group_total_return": e["group_total_return"], "cap_weighted_return": e["cap_weighted_return"],
                    "variants": len(e["vals"])} for d, e in out.items()}

    # ---------------------------------------------------------------- membership
    def classification_providers(self) -> list:
        if "provider" not in self._cols("instrument_classification_history"):
            return []
        return [r[0] for r in self.con.execute("select distinct provider from instrument_classification_history order by 1")]

    def membership(self, level: str = "sector", provider: Optional[str] = "tsetmc") -> tuple:
        """({group: {ins: [(from, to|None)]}}, {group: name}). Forward-only unless a verified interval is stored."""
        code_col, name_col = ("sector_code", "sector_name") if level == "sector" else ("subsector_code", "subsector_name")
        cols = self._cols("instrument_classification_history")
        od = "observed_date" if "observed_date" in cols else "NULL"
        where = f"{code_col} is not null and {code_col}<>''"
        params: list = []
        if provider and "provider" in cols:
            where += " and provider=?"
            params.append(provider)
        rows = self.con.execute(
            f"select ins_code, observed_at, {od} observed_date, effective_from, effective_to, {code_col} g, {name_col} n, "
            f"membership_basis from instrument_classification_history where {where} order by ins_code, observed_at", params).fetchall()
        by_ins: dict = {}
        for r in rows:
            by_ins.setdefault(r["ins_code"], []).append(r)
        groups: dict = {}
        names: dict = {}
        for ins, obs in by_ins.items():
            segs = []   # (group, start, explicit_end, verified)
            for r in obs:
                names.setdefault(r["g"], r["n"])
                if r["membership_basis"] in _VERIFIED_BASES and r["effective_from"]:
                    segs.append((r["g"], r["effective_from"], r["effective_to"], True))
                elif segs and segs[-1][0] == r["g"] and not segs[-1][3]:
                    continue
                else:
                    segs.append((r["g"], r["observed_date"] or _day(r["observed_at"]), None, False))
            for i, (g, start, end, _v) in enumerate(segs):
                if end is None and i + 1 < len(segs) and segs[i + 1][0] != g:
                    end = _minus_one_day(segs[i + 1][1])
                groups.setdefault(g, {}).setdefault(ins, []).append((start, end))
        return groups, names


def build_from_holdings(path: str, level: str = "sector", cfg: BuildConfig = BuildConfig(),
                        classification_provider: Optional[str] = "tsetmc", split_by_market: bool = False) -> dict:
    """Build the core series for every group that has members. Returns {group_code: GroupIndexResult}.

    With ``split_by_market`` a group that spans both markets additionally yields ``"<group>|TSE"`` and
    ``"<group>|IFB"`` so relative strength can use each market's own official benchmark.
    """
    src = HoldingsSource(path)
    try:
        uni = src.universe()
        groups, _ = src.membership(level, classification_provider)
        all_ins = sorted({i for g in groups.values() for i in g if uni is None or i in uni})
        if not all_ins:
            return {}
        calendar, jalali = src.calendar_with_jalali(all_ins)
        mk = src.markets()
        cache: dict = {}

        def member(ins: str, intervals) -> MemberData:
            if ins not in cache:
                adj, lin = src.adjusted(ins)
                cache[ins] = (src.closes(ins), adj, src.shares(ins), src.event_dates(ins), src.traded_values(ins),
                              asdict(lin) if lin else None)
            c, a, s, e, v, lin = cache[ins]
            return MemberData(ins, (uni or {}).get(ins, ins), c, a, s, e, intervals, v, lin, mk.get(ins))

        out = {}
        for g in sorted(groups):
            members = [member(i, iv) for i, iv in sorted(groups[g].items()) if uni is None or i in uni]
            if not members:
                continue
            out[g] = build_group_indices(g, members, calendar, cfg, jalali)
            buckets = sorted({m.market for m in members if m.market})
            if split_by_market and len(buckets) > 1:
                for b in buckets:
                    out[f"{g}|{b}"] = build_group_indices(f"{g}|{b}", [m for m in members if m.market == b], calendar, cfg, jalali)
        return out
    finally:
        src.close()
