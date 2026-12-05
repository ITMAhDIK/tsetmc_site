from __future__ import annotations

import json
import sqlite3

from ..models.index import IndexDefinition, IndexPoint, IndexSeries, WeightingMethod, ReturnMethod
from .api_storage import SectorIndexStorage


class IndexRepository:
    """Persist index series using a group-qualified storage identity."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.connection.row_factory = sqlite3.Row

    @staticmethod
    def storage_code(definition: IndexDefinition) -> str:
        return f"sector:{definition.group_code}:{definition.code}"

    def initialize(self) -> None:
        if self.connection.in_transaction:
            raise RuntimeError("index repository initialization requires no active transaction")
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
        # Migrate Phase 1's old group-agnostic keys (e.g. sector_cap_price)
        # to a stable per-group identity without losing stored point history.
        if self.connection.in_transaction:
            raise RuntimeError("index repository initialization requires no active transaction")
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            legacy_rows = self.connection.execute("""
                SELECT * FROM sector_index_definitions
            """).fetchall()
            for row in legacy_rows:
                old_code = str(row["code"])
                group_prefix = f"sector:{row['group_code']}:"
                # A canonical group-qualified key is already migrated. Do not
                # prepend the group again when a worker reconnects and calls
                # initialize(); doing so would orphan the published history.
                if old_code.startswith(group_prefix):
                    continue
                canonical = f"{group_prefix}{old_code}"
                exists = self.connection.execute(
                    "SELECT 1 FROM sector_index_definitions WHERE code=?", (canonical,)
                ).fetchone()
                if exists:
                    raise RuntimeError(
                        f"cannot migrate {old_code}: canonical index key {canonical} already exists"
                    )
                self.connection.execute("""
                    INSERT INTO sector_index_definitions
                    (code, group_code, weighting, return_method, base_value,
                     rebalance_frequency, shares_basis, currency, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (canonical, row["group_code"], row["weighting"], row["return_method"],
                      row["base_value"], row["rebalance_frequency"], row["shares_basis"],
                      row["currency"], row["updated_at"]))
                self.connection.execute("""
                    INSERT INTO sector_index_points
                    (index_code, date, value, daily_return, divisor, constituent_count, metadata_json)
                    SELECT ?, date, value, daily_return, divisor, constituent_count, metadata_json
                    FROM sector_index_points WHERE index_code=?
                """, (canonical, old_code))
                self.connection.execute(
                    "DELETE FROM sector_index_points WHERE index_code=?", (old_code,)
                )
                self.connection.execute(
                    "DELETE FROM sector_index_definitions WHERE code=?", (old_code,)
                )
            self.connection.commit()
        except BaseException:
            self.connection.rollback()
            raise
        storage = SectorIndexStorage(self.connection)
        storage.initialize()
        storage.sync_existing_engine_tables()
        from ..benchmark_repository import MarketBenchmarkRepository
        MarketBenchmarkRepository(self.connection).initialize()

    def _write_series(self, series: IndexSeries) -> None:
        d = series.definition
        storage_code = self.storage_code(d)
        self.connection.execute("""INSERT INTO sector_index_definitions
            (code, group_code, weighting, return_method, base_value, rebalance_frequency, shares_basis, currency)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(code) DO UPDATE SET group_code=excluded.group_code, weighting=excluded.weighting,
            return_method=excluded.return_method, base_value=excluded.base_value,
            rebalance_frequency=excluded.rebalance_frequency, shares_basis=excluded.shares_basis,
            currency=excluded.currency, updated_at=CURRENT_TIMESTAMP""",
            (storage_code, d.group_code, d.weighting.value, d.return_method.value, d.base_value,
             d.rebalance_frequency, d.shares_basis, d.currency))
        self.connection.executemany("""INSERT INTO sector_index_points
            (index_code, date, value, daily_return, divisor, constituent_count, metadata_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(index_code, date) DO UPDATE SET value=excluded.value,
            daily_return=excluded.daily_return, divisor=excluded.divisor,
            constituent_count=excluded.constituent_count, metadata_json=excluded.metadata_json""",
            [(storage_code, p.date, p.value, p.daily_return, p.divisor, p.constituent_count,
              json.dumps(dict(p.metadata), ensure_ascii=False, sort_keys=True)) for p in series.points])
        SectorIndexStorage(self.connection).write_series(series)

    def save_series(self, series: IndexSeries) -> None:
        with self.connection:
            self._write_series(series)

    def replace_series(self, series: IndexSeries) -> None:
        """Atomically replace a complete backfill result for one group/index pair."""
        storage_code = self.storage_code(series.definition)
        with self.connection:
            self.connection.execute("DELETE FROM sector_index_points WHERE index_code=?", (storage_code,))
            self.connection.execute("DELETE FROM sector_index_daily WHERE index_id=?", (storage_code,))
            self._write_series(series)

    def load_series(self, code: str, group_code: str | None = None) -> IndexSeries | None:
        if group_code is not None:
            storage_code = f"sector:{group_code}:{code}"
        elif code.startswith("sector:"):
            storage_code = code
        else:
            matches = [str(row["code"]) for row in self.connection.execute(
                "SELECT code FROM sector_index_definitions"
            ) if str(row["code"]).endswith(f":{code}")]
            legacy = self.connection.execute(
                "SELECT 1 FROM sector_index_definitions WHERE code=?", (code,)
            ).fetchone()
            if legacy:
                matches.append(code)
            matches = sorted(set(matches))
            if not matches:
                return None
            if len(matches) > 1:
                raise ValueError(
                    f"index code {code} exists for multiple groups; pass group_code or a canonical storage code"
                )
            storage_code = matches[0]
        row = self.connection.execute(
            "SELECT * FROM sector_index_definitions WHERE code=?", (storage_code,)
        ).fetchone()
        if row is None:
            return None
        series_code = str(row["code"]).rsplit(":", 1)[-1]
        definition = IndexDefinition(series_code, row["group_code"], WeightingMethod(row["weighting"]),
            ReturnMethod(row["return_method"]), row["base_value"], row["rebalance_frequency"],
            row["shares_basis"], row["currency"])
        points = self.connection.execute(
            "SELECT * FROM sector_index_points WHERE index_code=? ORDER BY date", (storage_code,)
        ).fetchall()
        return IndexSeries(definition, tuple(IndexPoint(p["date"], p["value"], p["daily_return"],
            p["divisor"], p["constituent_count"], json.loads(p["metadata_json"])) for p in points))
