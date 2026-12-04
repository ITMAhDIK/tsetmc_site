"""Bounded read-only queries for the Sector Index API."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from ..observability import DB_QUERIES
from ..read_cache import cached_read


class SectorIndexReadRepository:
    """Read adapter for the service-owned index database; never initializes or writes."""

    def __init__(self, path: str):
        self.path = str(path)

    @contextmanager
    def connect(self):
        target = Path(self.path)
        if not target.is_file():
            raise FileNotFoundError("sector index database is not present")
        uri = target.resolve().as_uri() + "?mode=ro&immutable=1"
        connection = sqlite3.connect(uri, uri=True, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only=ON")
        connection.set_trace_callback(lambda _sql: DB_QUERIES.inc())
        connection.execute("PRAGMA busy_timeout=5000")
        try:
            yield connection
        finally:
            connection.close()

    def readiness(self) -> dict:
        with self.connect() as conn:
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            required = {
                "index_definitions",
                "index_daily_values",
                "sector_index_constituents",
                "instrument_metadata",
                "constituent_weight_history",
                "index_data_quality",
                "index_publication_state",
                "sector_metadata",
            }
            if required - tables:
                raise RuntimeError("required sector-index tables are unavailable")
            return {"database": "read_only", "schema": "available"}

    def definitions(
        self, *, group_code=None, variant=None, quality_status=None, limit=500, offset=0
    ):
        clauses = ["d.active=1"]
        args = []
        if group_code:
            clauses.append("d.group_code=?")
            args.append(group_code)
        if variant:
            clauses.append("d.variant=?")
            args.append(variant)
        if quality_status:
            clauses.append(
                "EXISTS (SELECT 1 FROM index_data_quality q "
                "WHERE q.index_id=d.index_id AND q.date=(SELECT MAX(q2.date) "
                "FROM index_data_quality q2 WHERE q2.index_id=d.index_id) "
                "AND q.quality_status=?)"
            )
            args.append(quality_status)
        args.extend([limit, offset])
        sql = "SELECT d.* FROM index_definitions d WHERE " + " AND ".join(clauses)
        sql += " ORDER BY d.group_code,d.variant LIMIT ? OFFSET ?"
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(sql, args)]

    def filtered_definitions(
        self, *, variant=None, return_type=None, quality_status=None,
        sort_by="sector_code", sort_order="asc", limit=100, offset=0,
    ):
        """Filter, count and paginate definitions in SQLite before loading summaries."""
        clauses = ["d.active=1"]
        args = []
        if variant:
            clauses.append("d.variant=?")
            args.append(variant)
        if return_type == "price":
            clauses.append("d.variant IN ('sector_cap_price','sector_equal_price')")
        elif return_type == "total_return":
            clauses.append("d.variant IN ('sector_cap_total_return','sector_equal_total_return')")
        if quality_status == "not_calculated":
            clauses.append("NOT EXISTS (SELECT 1 FROM index_daily_values q WHERE q.index_id=d.index_id)")
        elif quality_status:
            clauses.append(
                "EXISTS (SELECT 1 FROM index_data_quality q WHERE q.index_id=d.index_id "
                "AND q.date=(SELECT MAX(q2.date) FROM index_data_quality q2 "
                "WHERE q2.index_id=d.index_id) AND q.quality_status=?)"
            )
            args.append(quality_status)
        order_columns = {
            "sector_code": "d.group_code",
            "latest_value": "latest.value",
            "daily_return": "latest.daily_return",
        }
        if sort_by not in order_columns or sort_order not in {"asc", "desc"}:
            raise ValueError("unsupported definition ordering")
        where = " AND ".join(clauses)
        latest_join = (
            " LEFT JOIN index_daily_values latest ON latest.index_id=d.index_id "
            "AND latest.date=(SELECT MAX(last_value.date) FROM index_daily_values last_value "
            "WHERE last_value.index_id=d.index_id)"
        )
        order = f"{order_columns[sort_by]} {sort_order.upper()}, d.group_code ASC, d.variant ASC"
        with self.connect() as conn:
            total = int(conn.execute(
                "SELECT COUNT(*) FROM index_definitions d WHERE " + where, args
            ).fetchone()[0])
            rows = [dict(row) for row in conn.execute(
                "SELECT d.* FROM index_definitions d" + latest_join +
                " WHERE " + where + " ORDER BY " + order + " LIMIT ? OFFSET ?",
                [*args, limit, offset],
            )]
        return rows, total

    def count_definitions(self, *, variant=None):
        clauses = ["active=1"]
        args = []
        if variant:
            clauses.append("variant=?")
            args.append(variant)
        sql = "SELECT COUNT(*) FROM index_definitions WHERE " + " AND ".join(clauses)
        with self.connect() as conn:
            return int(conn.execute(sql, args).fetchone()[0])

    def definitions_for_groups(self, group_codes, variant=None):
        codes = list(dict.fromkeys(group_codes))
        if not codes:
            return []
        marks = ",".join("?" for _ in codes)
        clauses = [f"group_code IN ({marks})", "active=1"]
        args = list(codes)
        if variant:
            clauses.append("variant=?")
            args.append(variant)
        sql = (
            "SELECT * FROM index_definitions WHERE "
            + " AND ".join(clauses)
            + " ORDER BY group_code,variant"
        )
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(sql, args)]

    def latest_rows(self, index_ids):
        ids = list(dict.fromkeys(index_ids))
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        sql = (
            "SELECT v.* FROM index_daily_values v JOIN ("
            "SELECT index_id,MAX(date) AS latest_date FROM index_daily_values "
            f"WHERE index_id IN ({marks}) GROUP BY index_id"
            ") latest ON latest.index_id=v.index_id AND latest.latest_date=v.date"
        )
        with self.connect() as conn:
            return {row["index_id"]: dict(row) for row in conn.execute(sql, ids)}

    def performance_rows(self, index_ids):
        """Return only the nearest valid observation for each supported period.

        The API needs at most seven prior points per index. Loading a full 370-day
        window for every list request caused avoidable Python allocations and JSON
        work under concurrency.
        """
        ids = list(dict.fromkeys(index_ids))
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        sql = (
            "WITH latest AS ("
            "SELECT index_id,MAX(date) AS latest_date FROM index_daily_values "
            f"WHERE index_id IN ({marks}) GROUP BY index_id"
            "), periods(period,modifier) AS (VALUES "
            "('daily','-1 day'),('weekly','-7 day'),('monthly','-30 day'),"
            "('quarterly','-90 day'),('six_month','-182 day'),('yearly','-365 day'),"
            "('ytd','start of year')) "
            "SELECT DISTINCT v.index_id,v.date,v.value,v.quality_status "
            "FROM latest l CROSS JOIN periods p "
            "JOIN index_daily_values v ON v.index_id=l.index_id AND v.date=("
            "SELECT MAX(prior.date) FROM index_daily_values prior "
            "WHERE prior.index_id=l.index_id AND prior.quality_status='valid' "
            "AND prior.date<=date(l.latest_date,p.modifier)) "
            "ORDER BY v.index_id,v.date"
        )
        with self.connect() as conn:
            result = {}
            for row in conn.execute(sql, ids):
                result.setdefault(row["index_id"], []).append(dict(row))
            return result

    def observation_at_or_before(self, index_id, day):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM index_daily_values WHERE index_id=? AND date<=? "
                "ORDER BY date DESC LIMIT 1",
                (index_id, day),
            ).fetchone()
            return dict(row) if row else None

    def history(
        self, index_id, *, start_date=None, end_date=None, cursor=None, limit=5000
    ):
        clauses = ["index_id=?"]
        args = [index_id]
        if start_date:
            clauses.append("date>=?")
            args.append(start_date)
        if end_date:
            clauses.append("date<=?")
            args.append(end_date)
        if cursor:
            clauses.append("date>?")
            args.append(cursor)
        args.append(limit + 1)
        sql = (
            "SELECT index_id,date,value,daily_return,divisor,aggregate_market_value,"
            "constituent_count,quality_status,cumulative_return,input_fingerprint,algorithm_version "
            "FROM index_daily_values WHERE "
            + " AND ".join(clauses)
            + " ORDER BY date LIMIT ?"
        )
        with self.connect() as conn:
            rows = [dict(row) for row in conn.execute(sql, args)]
        has_more = len(rows) > limit
        return rows[:limit], has_more

    def values_between(self, index_ids, *, start_date, end_date, max_rows=100000):
        ids = list(dict.fromkeys(index_ids))
        if not ids:
            return []
        marks = ",".join("?" for _ in ids)
        sql = (
            "SELECT index_id,date,value,daily_return,constituent_count,quality_status,"
            "cumulative_return FROM index_daily_values "
            f"WHERE index_id IN ({marks}) AND date>=? AND date<=? "
            "ORDER BY date,index_id LIMIT ?"
        )
        with self.connect() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    sql, [*ids, start_date, end_date, max_rows + 1]
                )
            ]

    def latest_quality_rows(self, index_ids):
        ids = list(dict.fromkeys(index_ids))
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        sql = (
            "SELECT q.* FROM index_data_quality q JOIN ("
            "SELECT index_id,MAX(date) AS latest_date FROM index_data_quality "
            f"WHERE index_id IN ({marks}) GROUP BY index_id) x "
            "ON x.index_id=q.index_id AND x.latest_date=q.date"
        )
        with self.connect() as conn:
            return {row["index_id"]: dict(row) for row in conn.execute(sql, ids)}

    def sector_metadata(self, group_codes):
        codes = list(dict.fromkeys(str(code) for code in group_codes if code))
        if not codes:
            return {}
        marks = ",".join("?" for _ in codes)
        with self.connect() as conn:
            return {
                row["group_code"]: dict(row)
                for row in conn.execute(
                    f"SELECT group_code,sector_name,source,source_as_of,updated_at "
                    f"FROM sector_metadata WHERE group_code IN ({marks})",
                    codes,
                )
            }

    def publication_state(self):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT generation,published_at FROM index_publication_state WHERE singleton_id=1"
            ).fetchone()
            return dict(row) if row else {"generation": 0, "published_at": None}

    def constituents(
        self, index_id, day, *, include_unverified=False, limit=500, offset=0
    ):
        clauses = [
            "c.index_id=?",
            "c.valid_from<=?",
            "(c.valid_to IS NULL OR c.valid_to>?)",
        ]
        args = [day, day, day, index_id, day, day]
        if not include_unverified:
            clauses.append(
                "membership_confidence IN ('verified','source_confirmed')"
            )
        args.extend([limit + 1, offset])
        sql = (
            "SELECT c.index_id,c.sector_code,c.ins_code,c.valid_from,c.valid_to,c.initial_weight,"
            "c.adjustment_factor,c.membership_source,c.membership_confidence,"
            "m.symbol,m.instrument_name,m.market,w.weight AS weight,"
            "q.coverage_ratio,q.quality_status AS index_quality_status "
            "FROM sector_index_constituents c "
            "LEFT JOIN instrument_metadata m ON m.ins_code=c.ins_code "
            "LEFT JOIN constituent_weight_history w ON w.index_id=c.index_id AND w.ins_code=c.ins_code "
            "AND w.valid_from<=? AND (w.valid_to IS NULL OR w.valid_to>?) "
            "LEFT JOIN index_data_quality q ON q.index_id=c.index_id AND q.date=? WHERE "
            + " AND ".join(clauses)
            + " ORDER BY c.ins_code LIMIT ? OFFSET ?"
        )
        with self.connect() as conn:
            rows = [dict(row) for row in conn.execute(sql, args)]
        return rows[:limit], len(rows) > limit


for _method_name in ("definitions", "filtered_definitions", "count_definitions", "definitions_for_groups", "latest_rows", "performance_rows", "history", "values_between", "constituents", "latest_quality_rows", "publication_state", "sector_metadata"):
    setattr(SectorIndexReadRepository, _method_name, cached_read(getattr(SectorIndexReadRepository, _method_name)))
