from __future__ import annotations
import json
import sqlite3
from ..models.index import IndexDefinition, IndexPoint, IndexSeries, WeightingMethod, ReturnMethod

class IndexRepository:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.connection.row_factory = sqlite3.Row

    def initialize(self) -> None:
        self.connection.executescript("""
        CREATE TABLE IF NOT EXISTS sector_index_definitions (
            code TEXT PRIMARY KEY, group_code TEXT NOT NULL, weighting TEXT NOT NULL,
            return_method TEXT NOT NULL, base_value REAL NOT NULL,
            rebalance_frequency TEXT NOT NULL, shares_basis TEXT NOT NULL,
            currency TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS sector_index_points (
            index_code TEXT NOT NULL REFERENCES sector_index_definitions(code) ON DELETE CASCADE,
            date TEXT NOT NULL, value REAL NOT NULL, daily_return REAL,
            divisor REAL, constituent_count INTEGER NOT NULL, metadata_json TEXT NOT NULL,
            PRIMARY KEY(index_code, date)
        );
        CREATE INDEX IF NOT EXISTS idx_sector_index_points_date ON sector_index_points(date);
        """)

    def _write_series(self, series: IndexSeries) -> None:
        d = series.definition
        self.connection.execute("""INSERT INTO sector_index_definitions
            (code, group_code, weighting, return_method, base_value, rebalance_frequency, shares_basis, currency)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(code) DO UPDATE SET group_code=excluded.group_code, weighting=excluded.weighting,
            return_method=excluded.return_method, base_value=excluded.base_value,
            rebalance_frequency=excluded.rebalance_frequency, shares_basis=excluded.shares_basis,
            currency=excluded.currency, updated_at=CURRENT_TIMESTAMP""",
            (d.code, d.group_code, d.weighting.value, d.return_method.value, d.base_value,
             d.rebalance_frequency, d.shares_basis, d.currency))
        self.connection.executemany("""INSERT INTO sector_index_points
            (index_code, date, value, daily_return, divisor, constituent_count, metadata_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(index_code, date) DO UPDATE SET value=excluded.value,
            daily_return=excluded.daily_return, divisor=excluded.divisor,
            constituent_count=excluded.constituent_count, metadata_json=excluded.metadata_json""",
            [(d.code, p.date, p.value, p.daily_return, p.divisor, p.constituent_count,
              json.dumps(dict(p.metadata), ensure_ascii=False, sort_keys=True)) for p in series.points])

    def save_series(self, series: IndexSeries) -> None:
        with self.connection:
            self._write_series(series)

    def replace_series(self, series: IndexSeries) -> None:
        """Atomically replace a complete backfill result."""
        with self.connection:
            self.connection.execute("DELETE FROM sector_index_points WHERE index_code=?", (series.definition.code,))
            self._write_series(series)

    def load_series(self, code: str) -> IndexSeries | None:
        row = self.connection.execute("SELECT * FROM sector_index_definitions WHERE code=?", (code,)).fetchone()
        if row is None:
            return None
        definition = IndexDefinition(row["code"], row["group_code"], WeightingMethod(row["weighting"]),
            ReturnMethod(row["return_method"]), row["base_value"], row["rebalance_frequency"],
            row["shares_basis"], row["currency"])
        points = self.connection.execute("SELECT * FROM sector_index_points WHERE index_code=? ORDER BY date", (code,)).fetchall()
        return IndexSeries(definition, tuple(IndexPoint(p["date"], p["value"], p["daily_return"],
            p["divisor"], p["constituent_count"], json.loads(p["metadata_json"])) for p in points))
