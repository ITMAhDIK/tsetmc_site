from __future__ import annotations

import sqlite3
from typing import Iterable

from ..models.index import IndexSeries


class SectorIndexStorage:
    """Versioned API read model, kept in the same SQLite transaction as engine writes."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.connection.row_factory = sqlite3.Row

    def initialize(self) -> None:
        self.connection.executescript("""
        CREATE TABLE IF NOT EXISTS sector_indices (
            index_id TEXT PRIMARY KEY,
            sector_code TEXT NOT NULL,
            index_type TEXT NOT NULL,
            return_type TEXT NOT NULL,
            base_value REAL NOT NULL CHECK(base_value > 0),
            base_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'provisional',
            weighting_method TEXT NOT NULL,
            rebalance_frequency TEXT NOT NULL,
            shares_basis TEXT NOT NULL,
            currency TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_sector_indices_sector
            ON sector_indices(sector_code, status, index_type, return_type);
        CREATE TABLE IF NOT EXISTS sector_index_daily (
            index_id TEXT NOT NULL REFERENCES sector_indices(index_id) ON DELETE CASCADE,
            date TEXT NOT NULL,
            close_value REAL NOT NULL CHECK(close_value > 0),
            daily_return REAL,
            cumulative_return REAL NOT NULL,
            market_cap REAL,
            constituent_count INTEGER NOT NULL,
            advancing_count INTEGER,
            declining_count INTEGER,
            PRIMARY KEY(index_id, date)
        );
        CREATE INDEX IF NOT EXISTS idx_sector_index_daily_date
            ON sector_index_daily(index_id, date);
        CREATE TABLE IF NOT EXISTS sector_index_storage_migrations (
            migration_key TEXT PRIMARY KEY,
            completed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        self.connection.commit()

    @staticmethod
    def index_id(series: IndexSeries) -> str:
        return f"sector:{series.definition.group_code}:{series.definition.code}"

    def write_series(self, series: IndexSeries, replace: bool = False) -> None:
        if not series.points:
            raise ValueError("cannot publish an empty sector index series")
        definition = series.definition
        index_id = self.index_id(series)
        first_date = series.points[0].date
        requested_status = str(
            dict(series.points[0].metadata or {}).get("readiness_status") or "provisional"
        ).strip().lower()
        if requested_status not in {
            "verified", "provisional", "blocked", "unavailable",
            "pending_methodology_alignment",
        }:
            requested_status = "provisional"
        self.connection.execute("""
            INSERT INTO sector_indices
            (index_id, sector_code, index_type, return_type, base_value, base_date,
             status, weighting_method, rebalance_frequency, shares_basis, currency, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(index_id) DO UPDATE SET
                sector_code=excluded.sector_code, index_type=excluded.index_type,
                return_type=excluded.return_type, base_value=excluded.base_value,
                base_date=excluded.base_date, status=excluded.status,
                weighting_method=excluded.weighting_method,
                rebalance_frequency=excluded.rebalance_frequency,
                shares_basis=excluded.shares_basis, currency=excluded.currency,
                updated_at=CURRENT_TIMESTAMP
        """, (index_id, definition.group_code, definition.code,
              definition.return_method.value, definition.base_value, first_date,
              requested_status, definition.weighting.value, definition.rebalance_frequency,
              definition.shares_basis, definition.currency))
        if replace:
            self.connection.execute("DELETE FROM sector_index_daily WHERE index_id=?", (index_id,))
        rows = []
        for point in series.points:
            metadata = dict(point.metadata or {})
            rows.append((
                index_id, point.date, float(point.value), point.daily_return,
                float(point.value) / float(definition.base_value) - 1.0,
                metadata.get("market_cap"), int(point.constituent_count),
                metadata.get("advancing_count"), metadata.get("declining_count"),
            ))
        self.connection.executemany("""
            INSERT INTO sector_index_daily
            (index_id, date, close_value, daily_return, cumulative_return, market_cap,
             constituent_count, advancing_count, declining_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(index_id, date) DO UPDATE SET
                close_value=excluded.close_value, daily_return=excluded.daily_return,
                cumulative_return=excluded.cumulative_return, market_cap=excluded.market_cap,
                constituent_count=excluded.constituent_count,
                advancing_count=excluded.advancing_count,
                declining_count=excluded.declining_count
        """, rows)

    def sync_existing_engine_tables(self) -> int:
        """One-time, idempotent migration from Phase 1/3 canonical engine tables."""
        migrated = self.connection.execute(
            "SELECT 1 FROM sector_index_storage_migrations WHERE migration_key='phase1_to_phase5_read_model'"
        ).fetchone()
        if migrated:
            return 0
        tables = {r["name"] for r in self.connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if not {"sector_index_definitions", "sector_index_points"}.issubset(tables):
            return 0
        definitions = self.connection.execute(
            "SELECT * FROM sector_index_definitions ORDER BY code"
        ).fetchall()
        synced = 0
        for row in definitions:
            code = str(row["code"])
            if not code.startswith("sector:"):
                continue
            parts = code.split(":", 2)
            if len(parts) != 3:
                continue
            _, sector_code, index_type = parts
            points = self.connection.execute("""
                SELECT date, value, daily_return, constituent_count, metadata_json
                FROM sector_index_points WHERE index_code=? ORDER BY date
            """, (code,)).fetchall()
            if not points:
                continue
            from ..models.index import (
                IndexDefinition, IndexPoint, IndexSeries, ReturnMethod, WeightingMethod,
            )
            series = IndexSeries(
                IndexDefinition(index_type, sector_code, WeightingMethod(row["weighting"]),
                    ReturnMethod(row["return_method"]), row["base_value"],
                    row["rebalance_frequency"], row["shares_basis"], row["currency"]),
                tuple(IndexPoint(p["date"], p["value"], p["daily_return"], None,
                    p["constituent_count"], __import__("json").loads(p["metadata_json"]))
                    for p in points),
            )
            self.write_series(series)
            synced += 1
        self.connection.execute(
            "INSERT OR REPLACE INTO sector_index_storage_migrations(migration_key) "
            "VALUES ('phase1_to_phase5_read_model')"
        )
        self.connection.commit()
        return synced
