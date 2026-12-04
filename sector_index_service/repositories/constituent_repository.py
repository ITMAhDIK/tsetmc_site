from __future__ import annotations
import sqlite3
from ..models.constituent import Constituent, ConstituentChange

class ConstituentRepository:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def initialize(self) -> None:
        self.connection.executescript("""
        CREATE TABLE IF NOT EXISTS sector_index_constituents (
            instrument_id TEXT NOT NULL, group_code TEXT NOT NULL, effective_from TEXT NOT NULL,
            effective_to TEXT, eligible INTEGER NOT NULL, exclusion_reason TEXT,
            PRIMARY KEY(instrument_id, group_code, effective_from)
        );
        CREATE TABLE IF NOT EXISTS sector_index_constituent_changes (
            instrument_id TEXT NOT NULL, effective_date TEXT NOT NULL, action TEXT NOT NULL,
            reason TEXT NOT NULL, source TEXT,
            PRIMARY KEY(instrument_id, effective_date, action)
        );
        """)

    def replace_group(self, group_code: str, constituents: list[Constituent]) -> None:
        if any(c.group_code != group_code for c in constituents):
            raise ValueError("all constituents must belong to the requested group")
        # Upsert only supplied effective-dated rows. Never erase older membership
        # history merely because a caller is refreshing the current group snapshot.
        with self.connection:
            self.connection.executemany("""INSERT INTO sector_index_constituents
            (instrument_id, group_code, effective_from, effective_to, eligible, exclusion_reason)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(instrument_id, group_code, effective_from) DO UPDATE SET
            effective_to=excluded.effective_to, eligible=excluded.eligible,
            exclusion_reason=excluded.exclusion_reason""", [(c.instrument_id, c.group_code, c.effective_from, c.effective_to,
                int(c.eligible), c.exclusion_reason) for c in constituents])

    def list_group(self, group_code: str) -> tuple[Constituent, ...]:
        rows = self.connection.execute("SELECT * FROM sector_index_constituents WHERE group_code=? ORDER BY effective_from, instrument_id", (group_code,)).fetchall()
        return tuple(Constituent(r["instrument_id"], r["group_code"], r["effective_from"], r["effective_to"], bool(r["eligible"]), r["exclusion_reason"]) for r in rows)

    def append_change(self, change: ConstituentChange) -> None:
        with self.connection:
            self.connection.execute("INSERT INTO sector_index_constituent_changes VALUES (?, ?, ?, ?, ?)",
                (change.instrument_id, change.effective_date, change.action, change.reason, change.source))
