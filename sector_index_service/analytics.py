from __future__ import annotations

import json
import math
import sqlite3
import statistics
from typing import Mapping

from .read_api import SERIES_TYPES


WINDOWS = (5, 20, 60, 120, 240)
MIN_VOLATILITY_OBSERVATIONS = 20


class SectorIndexAnalyticsService:
    """Advanced, read-only analytics over persisted engine metadata and daily index values.

    Missing or incompatible benchmark data is represented as unavailable; it is
    never replaced with a cross-sectional proxy.
    """

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.connection.row_factory = sqlite3.Row

    @staticmethod
    def _first(value):
        return value[0] if isinstance(value, (list, tuple)) and value else value

    @staticmethod
    def _window(params: Mapping[str, object], default: int = 20) -> int:
        raw = SectorIndexAnalyticsService._first(params.get("window", default))
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ValueError("window must be one of 5, 20, 60, 120, or 240 trading observations")
        if value not in WINDOWS:
            raise ValueError("window must be one of 5, 20, 60, 120, or 240 trading observations")
        return value

    @staticmethod
    def _series_type(params: Mapping[str, object]) -> str:
        value = str(SectorIndexAnalyticsService._first(params.get("index_type")) or "sector_cap_price")
        if value not in SERIES_TYPES:
            raise ValueError("unsupported index_type")
        return value

    def _series(self, index_id: str):
        # Full history is required for a true all-history maximum drawdown.
        return self.connection.execute(
            "SELECT date, close_value, daily_return FROM sector_index_daily "
            "WHERE index_id=? ORDER BY date", (index_id,)
        ).fetchall()

    def _metadata(self, index_id: str, day: str):
        row = self.connection.execute(
            "SELECT metadata_json FROM sector_index_points WHERE index_code=? AND date=?",
            (index_id, day),
        ).fetchone()
        if row is None:
            return None
        try:
            value = json.loads(row["metadata_json"])
        except (TypeError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None

    @staticmethod
    def _breadth(metadata: dict | None):
        if not metadata or not isinstance(metadata.get("constituent_returns"), dict):
            return {"status": "unavailable", "reason": "constituent-level daily returns are not persisted"}
        returns = metadata["constituent_returns"]
        valid = []
        for symbol, raw in returns.items():
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            if math.isfinite(value):
                valid.append((str(symbol), value))
        if not valid:
            return {"status": "unavailable", "reason": "no valid constituent returns"}
        advances = sum(value > 0 for _, value in valid)
        declines = sum(value < 0 for _, value in valid)
        unchanged = sum(value == 0 for _, value in valid)
        return {
            "status": "available", "observed_count": len(valid),
            "advancing_count": advances, "declining_count": declines,
            "unchanged_count": unchanged,
            "advancing_pct": advances / len(valid) * 100.0,
            "declining_pct": declines / len(valid) * 100.0,
            "advance_decline_ratio": advances / declines if declines else None,
            "coverage_count": len(valid),
            "constituent_count": len(metadata.get("active_constituents") or []),
            "coverage_pct": (len(valid) / len(metadata.get("active_constituents") or []) * 100.0)
                if metadata.get("active_constituents") else None,
        }

    @staticmethod
    def _concentration(metadata: dict | None):
        if not metadata:
            return {"status": "unavailable", "reason": "daily engine metadata is missing"}
        returns = metadata.get("constituent_returns")
        weights = metadata.get("applied_weights") or metadata.get("weights")
        if not isinstance(returns, dict) or not isinstance(weights, dict):
            return {"status": "unavailable", "reason": "constituent returns or applied weights are missing"}
        contributions = []
        for symbol, raw_return in returns.items():
            if symbol not in weights:
                continue
            try:
                ret, weight = float(raw_return), float(weights[symbol])
            except (TypeError, ValueError):
                continue
            if math.isfinite(ret) and math.isfinite(weight) and weight >= 0:
                contribution = ret * weight
                if contribution > 0:
                    contributions.append((str(symbol), contribution))
        if not contributions:
            return {"status": "unavailable", "reason": "no positive constituent contributions on this date"}
        total = sum(value for _, value in contributions)
        if total <= 0:
            return {"status": "unavailable", "reason": "positive contribution total is not positive"}
        shares = [value / total for _, value in contributions]
        ordered = sorted(contributions, key=lambda item: (-item[1], item[0]))
        return {
            "status": "available",
            "positive_contributor_count": len(contributions),
            "positive_contribution_total": total,
            "top_1_share_pct": ordered[0][1] / total * 100.0,
            "top_5_share_pct": sum(value for _, value in ordered[:5]) / total * 100.0,
            "positive_contribution_hhi": sum(share * share for share in shares),
            "top_contributors": [
                {"instrument_id": symbol, "contribution_share_pct": value / total * 100.0}
                for symbol, value in ordered[:5]
            ],
            "coverage_count": len(contributions),
        }

    @staticmethod
    def _volatility(rows, window: int):
        returns = [float(row["daily_return"]) for row in rows if row["daily_return"] is not None
                   and math.isfinite(float(row["daily_return"]))]
        # Five-session analytics requests still require a statistically usable
        # minimum sample; use the most recent 20 returns and report that fact.
        calculation_window = max(window, MIN_VOLATILITY_OBSERVATIONS)
        returns = returns[-calculation_window:]
        if len(returns) < calculation_window:
            return {"status": "unavailable", "reason": "insufficient daily observations",
                    "observations": len(returns), "required": calculation_window,
                    "requested_window": window, "calculation_window": calculation_window}
        daily = statistics.stdev(returns)
        return {
            "status": "available", "observations": len(returns),
            "requested_window": window, "calculation_window": calculation_window,
            "daily_volatility": daily,
            "annualized_volatility": daily * math.sqrt(252),
            "annualization_factor": 252,
        }

    @staticmethod
    def _drawdown(rows):
        if not rows:
            return {"status": "unavailable", "reason": "index history is empty"}
        peak = None
        current = None
        maximum = 0.0
        current_peak_date = None
        maximum_peak_date = None
        maximum_trough_date = None
        for row in rows:
            value = float(row["close_value"])
            if peak is None or value > peak:
                peak, current_peak_date = value, row["date"]
            drawdown = value / peak - 1.0
            if drawdown < maximum:
                maximum = drawdown
                maximum_peak_date = current_peak_date
                maximum_trough_date = row["date"]
            current = drawdown
        return {
            "status": "available", "current_drawdown_pct": current * 100.0,
            "maximum_drawdown_pct": maximum * 100.0,
            "current_peak_date": current_peak_date,
            "maximum_drawdown_peak_date": maximum_peak_date,
            "maximum_drawdown_trough_date": maximum_trough_date,
        }

    def _benchmark_relative_strength(self, sector_code: str, index_type: str, window: int, as_of: str | None = None):
        definition = self.connection.execute(
            "SELECT return_type, status FROM sector_indices WHERE sector_code=? AND index_type=?",
            (sector_code, index_type),
        ).fetchone()
        if definition is None:
            return {"status": "unavailable", "reason": "sector index definition is missing"}
        sector_status = "provisional" if definition["status"] == "active" else str(definition["status"])
        if sector_status != "verified":
            return {"status": "unavailable", "reason": f"sector series readiness is {sector_status}; only verified sector histories can be compared"}
        if definition["return_type"] != "total_return":
            return {"status": "unavailable", "reason": "price-return sector series is not convention-compatible with the market total-return benchmark"}
        tables = {row["name"] for row in self.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"market_index_benchmarks", "market_index_benchmark_daily"}.issubset(tables):
            return {"status": "unavailable", "reason": "official benchmark storage has not been migrated"}
        benchmark = self.connection.execute(
            "SELECT * FROM market_index_benchmarks WHERE benchmark_id='market_total_return' AND status='active' AND methodology_alignment_status='verified'"
        ).fetchone()
        if benchmark is None:
            return {"status": "unavailable", "reason": "verified official market total-return benchmark has not been imported"}
        if benchmark["return_type"] != definition["return_type"]:
            return {"status": "unavailable", "reason": "benchmark and sector return conventions do not match"}
        index_id = f"sector:{sector_code}:{index_type}"
        sector_rows = self.connection.execute(
            "SELECT date, close_value FROM sector_index_daily WHERE index_id=? ORDER BY date",
            (index_id,),
        ).fetchall()
        benchmark_rows = self.connection.execute(
            "SELECT date, close_value FROM market_index_benchmark_daily WHERE benchmark_id=? ORDER BY date",
            (benchmark["benchmark_id"],),
        ).fetchall()
        sector = {r["date"]: float(r["close_value"]) for r in sector_rows}
        market = {r["date"]: float(r["close_value"]) for r in benchmark_rows}
        common = sorted(set(sector) & set(market))
        if len(common) <= window:
            return {"status": "unavailable", "reason": "insufficient exact common-date sector and benchmark history",
                    "common_observations": len(common), "required": window + 1}
        end_position = len(common) - 1
        if as_of is not None:
            eligible_positions = [i for i, day in enumerate(common) if day <= as_of]
            if not eligible_positions:
                return {"status": "unavailable", "reason": "no common benchmark date on or before requested as_of"}
            end_position = eligible_positions[-1]
        if end_position < window:
            return {"status": "unavailable", "reason": "insufficient exact common-date sector and benchmark history",
                    "common_observations": end_position + 1, "required": window + 1}
        base_day, end_day = common[end_position-window], common[end_position]
        sector_return = sector[end_day] / sector[base_day] - 1.0
        market_return = market[end_day] / market[base_day] - 1.0
        relative = (1.0 + sector_return) / (1.0 + market_return) - 1.0
        return {
            "status": "available", "benchmark_id": benchmark["benchmark_id"],
            "benchmark_source": benchmark["source"],
            "benchmark_methodology_id": benchmark["methodology_id"],
            "base_date": base_day, "as_of": end_day, "window": window,
            "sector_return_pct": sector_return * 100.0,
            "market_return_pct": market_return * 100.0,
            "relative_strength_pct": relative * 100.0,
        }

    def dashboard(self, params: Mapping[str, object]) -> dict[str, object]:
        index_type = self._series_type(params)
        window = self._window(params)
        definitions = self.connection.execute(
            "SELECT sector_code, index_id, status FROM sector_indices "
            "WHERE index_type=? AND status IN ('active','verified','provisional') ORDER BY sector_code",
            (index_type,),
        ).fetchall()
        items = []
        for definition in definitions:
            index_id, code = definition["index_id"], definition["sector_code"]
            rows = self._series(index_id)
            if not rows:
                continue
            latest = rows[-1]
            metadata = self._metadata(index_id, latest["date"])
            breadth = self._breadth(metadata)
            concentration = self._concentration(metadata)
            volatility = self._volatility(rows, window)
            drawdown = self._drawdown(rows)
            relative = self._benchmark_relative_strength(code, index_type, window)
            readiness_status = "provisional" if definition["status"] == "active" else str(definition["status"])
            items.append({
                "sector_code": code, "index_type": index_type, "readiness_status": readiness_status,
                "as_of": latest["date"], "close_value": float(latest["close_value"]),
                "momentum": {}, "breadth": breadth, "advance_decline": breadth,
                "concentration": concentration, "volatility": volatility,
                "drawdown": drawdown, "relative_strength": relative,
            })
        for item in items:
            rows = self._series(f"sector:{item['sector_code']}:{index_type}")
            for period in (5, 20, 60):
                if len(rows) > period:
                    item["momentum"][f"{period}d"] = (
                        float(rows[-1]["close_value"]) / float(rows[-1-period]["close_value"]) - 1.0
                    ) * 100.0
                else:
                    item["momentum"][f"{period}d"] = None
        momentum_rankings = {}
        for period in (5, 20, 60):
            eligible = [item for item in items if item["momentum"][f"{period}d"] is not None]
            momentum_rankings[f"{period}d"] = [
                {"rank": rank, "sector_code": item["sector_code"],
                 "return_pct": item["momentum"][f"{period}d"]}
                for rank, item in enumerate(sorted(eligible, key=lambda x: (-x["momentum"][f"{period}d"], x["sector_code"])), 1)
            ]
        volatility_rankings = [
            {"rank": rank, "sector_code": item["sector_code"],
             "annualized_volatility_pct": item["volatility"].get("annualized_volatility", None) * 100.0}
            for rank, item in enumerate(sorted(
                [x for x in items if x["volatility"]["status"] == "available"],
                key=lambda x: (-x["volatility"]["annualized_volatility"], x["sector_code"])
            ), 1)
        ]
        # RRG quadrants are assigned only from market-relative strength, never
        # from a cross-sectional substitute. Insufficient benchmark data stays unclassified.
        rotation = []
        for item in items:
            rs = item["relative_strength"].get("relative_strength_pct") if item["relative_strength"]["status"] == "available" else None
            history_days = sorted(set(
                row["date"] for row in self.connection.execute(
                    "SELECT date FROM sector_index_daily WHERE index_id=? ORDER BY date",
                    (f"sector:{item['sector_code']}:{index_type}",)
                ).fetchall()
            ))
            prior_as_of = history_days[-6] if len(history_days) >= 6 else None
            previous = self._benchmark_relative_strength(
                item["sector_code"], index_type, window, as_of=prior_as_of
            ) if prior_as_of else {"status": "unavailable"}
            momentum = None
            if rs is not None and previous.get("status") == "available":
                momentum = rs - previous["relative_strength_pct"]
            quadrant = None if rs is None or momentum is None else (
                "Leading" if rs >= 0 and momentum >= 0 else
                "Weakening" if rs >= 0 and momentum < 0 else
                "Improving" if rs < 0 and momentum >= 0 else "Lagging"
            )
            rotation.append({"sector_code": item["sector_code"], "relative_strength_pct": rs,
                             "relative_momentum_pct": momentum, "quadrant": quadrant,
                             "status": "available" if quadrant else "unavailable"})
        return {
            "index_type": index_type, "window": window,
            "methodology": {
                "momentum": "close[t] / close[t-window] - 1; trading observations",
                "volatility": "sample standard deviation of daily simple returns times sqrt(252)",
                "drawdown": "close / running historical peak - 1",
                "concentration": "positive weighted constituent contributions; HHI of normalized positive contributions",
                "breadth": "advancing/declining/unchanged counts among constituents with valid daily returns",
                "relative_strength": "sector total-return growth divided by official market total-return growth minus one; exact common dates",
            },
            "items": items, "momentum_rankings": momentum_rankings,
            "volatility_rankings": volatility_rankings, "rotation": rotation,
        }
