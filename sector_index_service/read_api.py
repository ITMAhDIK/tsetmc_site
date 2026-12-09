from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Mapping

from .repositories.api_storage import SectorIndexStorage


SERIES_TYPES = {
    "sector_cap_price", "sector_equal_price",
    "sector_cap_total_return", "sector_equal_total_return",
}


def open_readonly_index_connection(database_path: str) -> sqlite3.Connection:
    """Open the already-initialized sector-index read model without creating or migrating it.

    This is intentionally separate from SiteApi.sidecar(), which is a legacy
    write-capable helper for refresh-owned projections. HTTP GET requests must
    never invoke that helper or change journal/schema state.
    """
    raw_path = str(database_path or "").strip()
    if not raw_path:
        raise FileNotFoundError("explicit sector-index Sidecar path is required")
    path = Path(raw_path).expanduser().resolve(strict=True)
    if not path.is_file():
        raise FileNotFoundError("sector-index Sidecar path is not a regular file")
    uri = path.as_uri() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True, timeout=5.0)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        query_only = int(connection.execute("PRAGMA query_only").fetchone()[0])
        if query_only != 1:
            raise RuntimeError("SQLite query_only could not be enabled")
        tables = {
            str(row[0]) for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        required = {"sector_indices", "sector_index_daily"}
        missing = sorted(required - tables)
        if missing:
            raise RuntimeError(
                "sector-index read model is not initialized; missing tables: "
                + ", ".join(missing)
            )
        return connection
    except BaseException:
        connection.close()
        raise


class SectorIndexReadService:
    """Read-only HTTP query service for the persisted sector-index read model."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.connection.row_factory = sqlite3.Row
        # Read requests must not run schema migrations or mutate the sidecar.
        # IndexRepository.initialize() owns storage setup and legacy migration.

    @staticmethod
    def _first(value):
        if isinstance(value, (list, tuple)):
            return value[0] if value else None
        return value

    @staticmethod
    def _date(value: str | None, name: str) -> str | None:
        value = SectorIndexReadService._first(value)
        if value in (None, ""):
            return None
        try:
            return date.fromisoformat(str(value)).isoformat()
        except ValueError as exc:
            raise ValueError(f"{name} must be YYYY-MM-DD") from exc

    @staticmethod
    def _limit(value: object, default: int = 500, maximum: int = 5000) -> int:
        value = SectorIndexReadService._first(value)
        try:
            limit = int(value) if value is not None else default
        except (TypeError, ValueError):
            raise ValueError("limit must be an integer")
        if not 1 <= limit <= maximum:
            raise ValueError(f"limit must be between 1 and {maximum}")
        return limit

    @staticmethod
    def _dict(row: sqlite3.Row) -> dict[str, object]:
        item = dict(row)
        # Legacy rows marked "active" had no evidence gate; never expose them
        # as verified merely because an older writer used that default.
        if item.get("status") == "active":
            item["status"] = "provisional"
        return item

    def list_indices(self, params: Mapping[str, object]) -> dict[str, object]:
        sector_code = self._first(params.get("sector_code"))
        index_type = self._first(params.get("index_type"))
        status = self._first(params.get("status"))
        clauses, values = [], []
        for column, value in (("sector_code", sector_code), ("index_type", index_type), ("status", status)):
            if value not in (None, ""):
                clauses.append(f"{column}=?")
                values.append(str(value))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        rows = self.connection.execute(
            "SELECT i.*, d.date AS latest_date, d.close_value AS latest_value, "
            "d.daily_return AS latest_daily_return, d.cumulative_return AS latest_cumulative_return, "
            "d.constituent_count, d.market_cap, d.advancing_count, d.declining_count "
            "FROM sector_indices i LEFT JOIN sector_index_daily d "
            "ON d.index_id=i.index_id AND d.date=(SELECT MAX(x.date) FROM sector_index_daily x WHERE x.index_id=i.index_id)"
            + where + " ORDER BY i.sector_code, i.index_type", values
        ).fetchall()
        return {"items": [self._dict(row) for row in rows], "total": len(rows)}

    def detail(self, sector_code: str) -> dict[str, object]:
        rows = self.connection.execute(
            "SELECT * FROM sector_indices WHERE sector_code=? ORDER BY index_type", (sector_code,)
        ).fetchall()
        if not rows:
            raise KeyError(f"sector index not found: {sector_code}")
        result = []
        for row in rows:
            item = self._dict(row)
            status = item.get("status")
            latest = None if status in {"blocked", "unavailable", "pending_methodology_alignment"} else self.connection.execute(
                "SELECT * FROM sector_index_daily WHERE index_id=? ORDER BY date DESC LIMIT 1",
                (row["index_id"],)
            ).fetchone()
            item["latest"] = self._dict(latest) if latest else None
            result.append(item)
        return {"sector_code": sector_code, "indices": result}

    def history(self, sector_code: str, params: Mapping[str, object]) -> dict[str, object]:
        index_type = str(self._first(params.get("index_type")) or "sector_cap_price")
        if index_type not in SERIES_TYPES:
            raise ValueError("unsupported index_type")
        start, end = self._date(params.get("from"), "from"), self._date(params.get("to"), "to")
        limit = self._limit(params.get("limit"))
        index = self.connection.execute(
            "SELECT index_id, status FROM sector_indices WHERE sector_code=? AND index_type=?",
            (sector_code, index_type)
        ).fetchone()
        if index is None:
            raise KeyError(f"sector index not found: {sector_code}/{index_type}")
        status = "provisional" if index["status"] == "active" else str(index["status"])
        if status in {"blocked", "unavailable", "pending_methodology_alignment"}:
            return {"sector_code": sector_code, "index_type": index_type, "status": status,
                    "items": [], "count": 0}
        clauses, values = ["index_id=?"], [index["index_id"]]
        if start:
            clauses.append("date>=?"); values.append(start)
        if end:
            clauses.append("date<=?"); values.append(end)
        values.append(limit)
        rows = self.connection.execute(
            "SELECT * FROM sector_index_daily WHERE " + " AND ".join(clauses)
            + " ORDER BY date LIMIT ?", values
        ).fetchall()
        return {"sector_code": sector_code, "index_type": index_type, "status": status,
                "items": [self._dict(row) for row in rows], "count": len(rows)}

    def constituents(self, sector_code: str, params: Mapping[str, object]) -> dict[str, object]:
        day = self._date(params.get("date"), "date")
        index_type = str(self._first(params.get("index_type")) or "sector_cap_price")
        if index_type not in SERIES_TYPES:
            raise ValueError("unsupported index_type")
        index_id = f"sector:{sector_code}:{index_type}"
        if day is None:
            row = self.connection.execute(
                "SELECT MAX(date) AS day FROM sector_index_constituent_weights WHERE index_id=?",
                (index_id,)
            ).fetchone()
            day = row["day"] if row else None
        if day is None:
            return {"sector_code": sector_code, "date": None, "items": [], "count": 0}
        rows = self.connection.execute("""
            SELECT c.ins_code, c.group_code, c.valid_from, c.valid_to, c.eligible,
                   c.exclusion_reason, w.weight, w.weight_type, w.source_reference
            FROM sector_index_constituents c
            LEFT JOIN sector_index_constituent_weights w
              ON w.index_id=? AND w.ins_code=c.ins_code AND w.date=? AND w.weight_type='actual'
            WHERE c.index_id=? AND c.eligible=1 AND c.valid_from<=?
              AND (c.valid_to IS NULL OR c.valid_to>=?)
            ORDER BY w.weight DESC, c.ins_code
        """, (index_id, day, f"sector:{sector_code}", day, day)).fetchall()
        if not rows:
            # Backward-compatible fallback to weight index identity for deployments
            # that stored index-specific membership intervals.
            rows = self.connection.execute("""
                SELECT c.ins_code, c.group_code, c.valid_from, c.valid_to, c.eligible,
                       c.exclusion_reason, w.weight, w.weight_type, w.source_reference
                FROM sector_index_constituents c
                LEFT JOIN sector_index_constituent_weights w
                  ON w.index_id=? AND w.ins_code=c.ins_code AND w.date=? AND w.weight_type='actual'
                WHERE c.index_id=? AND c.eligible=1 AND c.valid_from<=?
                  AND (c.valid_to IS NULL OR c.valid_to>=?)
                ORDER BY w.weight DESC, c.ins_code
            """, (index_id, day, index_id, day, day)).fetchall()
        return {"sector_code": sector_code, "index_type": index_type, "date": day,
                "items": [self._dict(row) for row in rows], "count": len(rows)}

    def compare(self, params: Mapping[str, object]) -> dict[str, object]:
        raw_codes = self._first(params.get("sector_codes")) or self._first(params.get("sectors")) or ""
        codes = sorted({part.strip() for part in str(raw_codes).split(",") if part.strip()})
        if not 2 <= len(codes) <= 20:
            raise ValueError("sector_codes must contain between 2 and 20 distinct comma-separated codes")
        index_type = str(self._first(params.get("index_type")) or "sector_cap_price")
        if index_type not in SERIES_TYPES:
            raise ValueError("unsupported index_type")
        base_date = self._date(params.get("base_date"), "base_date")
        if not base_date:
            raise ValueError("base_date is required for aligned percentage comparison")
        end = self._date(params.get("to"), "to")
        limit = self._limit(params.get("limit"), default=1000, maximum=5000)
        series = []
        date_sets = []
        for code in codes:
            index = self.connection.execute(
                "SELECT index_id, base_value, status FROM sector_indices WHERE sector_code=? AND index_type=?",
                (code, index_type)
            ).fetchone()
            if index is None:
                raise KeyError(f"sector index not found: {code}/{index_type}")
            status = "provisional" if index["status"] == "active" else str(index["status"])
            if status in {"blocked", "unavailable", "pending_methodology_alignment"}:
                raise ValueError(f"sector {code}/{index_type} is {status}; comparison is unavailable")
            base = self.connection.execute(
                "SELECT close_value FROM sector_index_daily WHERE index_id=? AND date=?",
                (index["index_id"], base_date)
            ).fetchone()
            if base is None:
                raise ValueError(f"sector {code} has no observation on common base_date {base_date}")
            clauses = ["index_id=?", "date>=?"]; values = [index["index_id"], base_date]
            if end:
                clauses.append("date<=?"); values.append(end)
            values.append(limit)
            points = self.connection.execute(
                "SELECT date, close_value FROM sector_index_daily WHERE " + " AND ".join(clauses)
                + " ORDER BY date LIMIT ?", values
            ).fetchall()
            mapping = {row["date"]: (float(row["close_value"]) / float(base["close_value"]) - 1.0) * 100.0
                       for row in points}
            series.append({"sector_code": code, "status": status, "base_date": base_date,
                           "base_close": float(base["close_value"]),
                           "points": [{"date": d, "return_pct": mapping[d]} for d in sorted(mapping)]})
            date_sets.append(set(mapping))
        common_dates = sorted(set.intersection(*date_sets)) if date_sets else []
        return {"index_type": index_type, "base_date": base_date,
                "sector_codes": codes, "common_dates": common_dates,
                "series": series}

    def rankings(self, params: Mapping[str, object]) -> dict[str, object]:
        index_type = str(self._first(params.get("index_type")) or "sector_cap_price")
        if index_type not in SERIES_TYPES:
            raise ValueError("unsupported index_type")
        as_of = self._date(params.get("date"), "date")
        windows = (5, 20, 60)
        rows = self.connection.execute(
            "SELECT sector_code, index_id, status FROM sector_indices "
            "WHERE index_type=? AND status IN ('active','verified','provisional') ORDER BY sector_code",
            (index_type,)
        ).fetchall()
        rankings = {}
        for window in windows:
            values = []
            for item in rows:
                latest = self.connection.execute(
                    "SELECT date, close_value FROM sector_index_daily WHERE index_id=? "
                    + ("AND date<=? " if as_of else "")
                    + "ORDER BY date DESC LIMIT 1", (item["index_id"], as_of) if as_of else (item["index_id"],)
                ).fetchone()
                if latest is None:
                    continue
                previous = self.connection.execute(
                    "SELECT close_value, date FROM sector_index_daily WHERE index_id=? AND date<? "
                    "ORDER BY date DESC LIMIT 1", (item["index_id"], latest["date"])
                ).fetchall()
                # Window is trading observations, not calendar days.
                base = self.connection.execute(
                    "SELECT close_value, date FROM sector_index_daily WHERE index_id=? AND date<=? "
                    "ORDER BY date DESC LIMIT 1 OFFSET ?", (item["index_id"], latest["date"], window)
                ).fetchone()
                if base is None:
                    continue
                change = (float(latest["close_value"]) / float(base["close_value"]) - 1.0) * 100.0
                values.append({"sector_code": item["sector_code"],
                               "status": "provisional" if item["status"] == "active" else item["status"],
                               "from_date": base["date"], "to_date": latest["date"],
                               "return_pct": change})
            rankings[f"{window}d"] = sorted(values, key=lambda x: (-x["return_pct"], x["sector_code"]))
        return {"index_type": index_type, "as_of": as_of, "rankings": rankings}
