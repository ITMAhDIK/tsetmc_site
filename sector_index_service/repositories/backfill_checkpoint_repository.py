from __future__ import annotations

import json
import sqlite3
from typing import Any


class BackfillCheckpointRepository:
    """Durable per-group/per-series daily calculation state and error ledger."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.connection.row_factory = sqlite3.Row

    def initialize(self) -> None:
        self.connection.executescript("""
        CREATE TABLE IF NOT EXISTS sector_index_backfill_checkpoints (
            group_code TEXT NOT NULL,
            series_code TEXT NOT NULL,
            checkpoint_date TEXT NOT NULL,
            algorithm_version TEXT NOT NULL,
            input_fingerprint TEXT NOT NULL,
            state_json TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(group_code, series_code, checkpoint_date)
        );
        CREATE INDEX IF NOT EXISTS idx_sector_backfill_checkpoint_latest
            ON sector_index_backfill_checkpoints(group_code, series_code, checkpoint_date DESC);
        CREATE TABLE IF NOT EXISTS sector_index_backfill_errors (
            error_id INTEGER PRIMARY KEY AUTOINCREMENT,
            group_code TEXT NOT NULL,
            error_date TEXT NOT NULL,
            instrument_id TEXT,
            error_code TEXT NOT NULL,
            message TEXT NOT NULL,
            input_fingerprint TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(group_code, error_date, instrument_id, error_code, input_fingerprint)
        );
        CREATE INDEX IF NOT EXISTS idx_sector_backfill_errors_group_date
            ON sector_index_backfill_errors(group_code, error_date);
        """)
        self.connection.commit()

    @staticmethod
    def _decode(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "group_code": row["group_code"],
            "series_code": row["series_code"],
            "checkpoint_date": row["checkpoint_date"],
            "algorithm_version": row["algorithm_version"],
            "input_fingerprint": row["input_fingerprint"],
            "state": json.loads(row["state_json"]),
        }

    def latest(self, group_code: str, series_code: str) -> dict[str, Any] | None:
        row = self.connection.execute("""
            SELECT * FROM sector_index_backfill_checkpoints
            WHERE group_code=? AND series_code=?
            ORDER BY checkpoint_date DESC LIMIT 1
        """, (group_code, series_code)).fetchone()
        return self._decode(row)

    def before(self, group_code: str, series_code: str, day: str) -> dict[str, Any] | None:
        row = self.connection.execute("""
            SELECT * FROM sector_index_backfill_checkpoints
            WHERE group_code=? AND series_code=? AND checkpoint_date<?
            ORDER BY checkpoint_date DESC LIMIT 1
        """, (group_code, series_code, day)).fetchone()
        return self._decode(row)

    def save_checkpoint(
        self, group_code: str, series_code: str, day: str,
        algorithm_version: str, input_fingerprint: str, state: dict[str, Any],
    ) -> None:
        self.connection.execute("""
            INSERT INTO sector_index_backfill_checkpoints
            (group_code, series_code, checkpoint_date, algorithm_version,
             input_fingerprint, state_json)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(group_code, series_code, checkpoint_date) DO UPDATE SET
                algorithm_version=excluded.algorithm_version,
                input_fingerprint=excluded.input_fingerprint,
                state_json=excluded.state_json,
                created_at=CURRENT_TIMESTAMP
        """, (
            group_code, series_code, day, algorithm_version, input_fingerprint,
            json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        ))

    def delete_checkpoints_from(self, group_code: str, day: str) -> None:
        self.connection.execute("""
            DELETE FROM sector_index_backfill_checkpoints
            WHERE group_code=? AND checkpoint_date>=?
        """, (group_code, day))

    def record_error(
        self, group_code: str, day: str, error_code: str, message: str,
        input_fingerprint: str, instrument_id: str | None = None,
    ) -> None:
        with self.connection:
            self.connection.execute("""
                INSERT INTO sector_index_backfill_errors
                (group_code, error_date, instrument_id, error_code, message, input_fingerprint)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(group_code, error_date, instrument_id, error_code, input_fingerprint)
                DO UPDATE SET message=excluded.message
            """, (group_code, day, instrument_id or "", error_code, message, input_fingerprint))

    def errors(self, group_code: str) -> tuple[dict[str, Any], ...]:
        rows = self.connection.execute("""
            SELECT error_date, instrument_id, error_code, message, input_fingerprint
            FROM sector_index_backfill_errors
            WHERE group_code=? ORDER BY error_date, error_id
        """, (group_code,)).fetchall()
        return tuple(dict(row) for row in rows)
