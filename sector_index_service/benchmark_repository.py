from __future__ import annotations

import math
import sqlite3
from datetime import date
from urllib.parse import urlparse
from typing import Iterable, Mapping


class MarketBenchmarkRepository:
    """Explicit importer for provenance-verified official market benchmark history."""

    BENCHMARK_ID = "market_total_return"

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.connection.row_factory = sqlite3.Row

    def initialize(self) -> None:
        self.connection.executescript("""
        CREATE TABLE IF NOT EXISTS market_index_benchmarks (
            benchmark_id TEXT PRIMARY KEY,
            label TEXT NOT NULL,
            return_type TEXT NOT NULL CHECK(return_type IN ('price','total_return')),
            methodology_id TEXT NOT NULL,
            source TEXT NOT NULL,
            source_reference TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending_methodology_alignment',
            methodology_alignment_status TEXT NOT NULL DEFAULT 'pending',
            methodology_alignment_reference TEXT,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS market_index_benchmark_daily (
            benchmark_id TEXT NOT NULL REFERENCES market_index_benchmarks(benchmark_id) ON DELETE CASCADE,
            date TEXT NOT NULL,
            close_value REAL NOT NULL CHECK(close_value > 0),
            source_reference TEXT NOT NULL,
            PRIMARY KEY(benchmark_id, date)
        );
        """)
        columns = {row["name"] for row in self.connection.execute("PRAGMA table_info(market_index_benchmarks)")}
        if "methodology_alignment_status" not in columns:
            self.connection.execute("ALTER TABLE market_index_benchmarks ADD COLUMN methodology_alignment_status TEXT NOT NULL DEFAULT 'pending'")
        if "methodology_alignment_reference" not in columns:
            self.connection.execute("ALTER TABLE market_index_benchmarks ADD COLUMN methodology_alignment_reference TEXT")
        self.connection.commit()

    def replace_official_total_return_history(
        self, rows: Iterable[Mapping[str, object]], *,
        source: str, source_reference: str, methodology_id: str,
        label: str = "Official market total-return index",
    ) -> int:
        source = str(source or "").strip().lower()
        source_reference = str(source_reference or "").strip()
        methodology_id = str(methodology_id or "").strip()
        if source != "tsetmc_official":
            raise ValueError("benchmark source must be tsetmc_official")
        if not source_reference or not methodology_id:
            raise ValueError("source_reference and methodology_id are required")
        parsed = urlparse(source_reference)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not (host == "tsetmc.com" or host.endswith(".tsetmc.com")):
            raise ValueError("official benchmark source_reference must be an HTTPS TSETMC domain URL")
        prepared = []
        seen = set()
        for row in rows:
            day = date.fromisoformat(str(row.get("date", ""))).isoformat()
            value = float(row.get("close_value"))
            if not math.isfinite(value) or value <= 0:
                raise ValueError(f"benchmark close_value must be finite and positive on {day}")
            if day in seen:
                raise ValueError(f"duplicate official benchmark date: {day}")
            seen.add(day)
            row_source = str(row.get("source_reference") or source_reference).strip()
            row_parsed = urlparse(row_source)
            row_host = (row_parsed.hostname or "").lower()
            if row_parsed.scheme != "https" or not (row_host == "tsetmc.com" or row_host.endswith(".tsetmc.com")):
                raise ValueError(f"official benchmark row source must be an HTTPS TSETMC URL on {day}")
            prepared.append((day, value, row_source))
        prepared.sort()
        if len(prepared) < 2:
            raise ValueError("at least two verified official benchmark observations are required")
        with self.connection:
            self.connection.execute("""
                INSERT INTO market_index_benchmarks
                (benchmark_id,label,return_type,methodology_id,source,source_reference,status,updated_at)
                VALUES (?,?,'total_return',?,?,?,'pending_methodology_alignment',CURRENT_TIMESTAMP)
                ON CONFLICT(benchmark_id) DO UPDATE SET label=excluded.label,
                return_type='total_return', methodology_id=excluded.methodology_id,
                source=excluded.source, source_reference=excluded.source_reference,
                status='pending_methodology_alignment',
                methodology_alignment_status='pending',
                methodology_alignment_reference=NULL,
                updated_at=CURRENT_TIMESTAMP
            """, (self.BENCHMARK_ID, label, methodology_id, source, source_reference))
            self.connection.execute(
                "DELETE FROM market_index_benchmark_daily WHERE benchmark_id=?", (self.BENCHMARK_ID,)
            )
            self.connection.executemany("""
                INSERT INTO market_index_benchmark_daily
                (benchmark_id,date,close_value,source_reference) VALUES (?,?,?,?)
            """, [(self.BENCHMARK_ID, day, value, ref) for day, value, ref in prepared])
        return len(prepared)

    def certify_methodology_alignment(self, approval_reference: str) -> None:
        """Activate the market benchmark only after an explicit official-methodology review."""
        reference = str(approval_reference or "").strip()
        parsed = urlparse(reference)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not (host == "tsetmc.com" or host.endswith(".tsetmc.com")):
            raise ValueError("methodology approval reference must be an HTTPS TSETMC domain URL")
        with self.connection:
            row = self.connection.execute(
                "SELECT 1 FROM market_index_benchmarks WHERE benchmark_id=?",
                (self.BENCHMARK_ID,),
            ).fetchone()
            if row is None:
                raise ValueError("official benchmark history must be imported before methodology certification")
            self.connection.execute(
                "UPDATE market_index_benchmarks SET status='active', "
                "methodology_alignment_status='verified', methodology_alignment_reference=?, "
                "updated_at=CURRENT_TIMESTAMP WHERE benchmark_id=?",
                (reference, self.BENCHMARK_ID),
            )
