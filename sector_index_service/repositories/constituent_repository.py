from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta

from ..models.constituent import Constituent, ConstituentChange
from ..models.constituent_history import IndexConstituent, IndexEvent


class ConstituentRepository:
    """Persist effective-dated membership, daily weights and auditable index events."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self.connection.row_factory = sqlite3.Row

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
        columns = {row["name"] for row in self.connection.execute("PRAGMA table_info(sector_index_constituents)")}
        if "ins_code" not in columns:
            legacy_exists = self.connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sector_index_constituents_legacy'"
            ).fetchone()
            if legacy_exists:
                raise RuntimeError("legacy constituent table already exists; refusing ambiguous schema migration")
            self.connection.execute(
                "ALTER TABLE sector_index_constituents RENAME TO sector_index_constituents_legacy"
            )
            self.connection.executescript("""
                CREATE TABLE sector_index_constituents (
                    index_id TEXT NOT NULL, ins_code TEXT NOT NULL, group_code TEXT NOT NULL,
                    valid_from TEXT NOT NULL, valid_to TEXT, initial_weight REAL,
                    adjustment_factor REAL NOT NULL DEFAULT 1.0, eligible INTEGER NOT NULL DEFAULT 1,
                    exclusion_reason TEXT, source_reference TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(index_id, ins_code, valid_from),
                    CHECK(valid_to IS NULL OR valid_to >= valid_from),
                    CHECK(initial_weight IS NULL OR (initial_weight >= 0 AND initial_weight <= 1)),
                    CHECK(adjustment_factor > 0),
                    CHECK(eligible = 1 OR exclusion_reason IS NOT NULL)
                )
            """)
            legacy_columns = {row["name"] for row in self.connection.execute("PRAGMA table_info(sector_index_constituents_legacy)")}
            index_expr = "COALESCE(NULLIF(index_id, ''), 'sector:' || group_code)" if "index_id" in legacy_columns else "'sector:' || group_code"
            weight_expr = "initial_weight" if "initial_weight" in legacy_columns else "NULL"
            factor_expr = "COALESCE(adjustment_factor, 1.0)" if "adjustment_factor" in legacy_columns else "1.0"
            self.connection.execute(f"""
                INSERT OR IGNORE INTO sector_index_constituents
                (index_id, ins_code, group_code, valid_from, valid_to, initial_weight,
                 adjustment_factor, eligible, exclusion_reason, source_reference)
                SELECT {index_expr}, instrument_id, group_code, effective_from, effective_to,
                       {weight_expr}, {factor_expr}, eligible, exclusion_reason, 'phase1_legacy'
                FROM sector_index_constituents_legacy
            """)
        self.connection.executescript("""
            CREATE INDEX IF NOT EXISTS idx_sector_constituent_asof
                ON sector_index_constituents(index_id, valid_from, valid_to);
            CREATE TABLE IF NOT EXISTS sector_index_constituent_weights (
                index_id TEXT NOT NULL, ins_code TEXT NOT NULL, date TEXT NOT NULL,
                weight REAL NOT NULL, weight_type TEXT NOT NULL DEFAULT 'actual',
                source_reference TEXT, PRIMARY KEY(index_id, ins_code, date, weight_type),
                CHECK(weight >= 0 AND weight <= 1)
            );
            CREATE INDEX IF NOT EXISTS idx_sector_constituent_weights_date
                ON sector_index_constituent_weights(index_id, date);
            CREATE TABLE IF NOT EXISTS sector_index_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT, index_id TEXT NOT NULL,
                ins_code TEXT NOT NULL, event_type TEXT NOT NULL, effective_date TEXT NOT NULL,
                adjustment_factor REAL NOT NULL DEFAULT 1.0, source_reference TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(index_id, ins_code, event_type, effective_date, source_reference),
                CHECK(adjustment_factor > 0)
            );
            CREATE INDEX IF NOT EXISTS idx_sector_index_events_date
                ON sector_index_events(index_id, effective_date, ins_code);
        """)
        self.connection.commit()

    @staticmethod
    def _overlap(a_from: str, a_to: str | None, b_from: str, b_to: str | None) -> bool:
        return (a_to is None or b_from <= a_to) and (b_to is None or a_from <= b_to)

    def add_membership(self, item: IndexConstituent, source_reference: str | None = None) -> None:
        with self.connection:
            rows = self.connection.execute(
                "SELECT valid_from, valid_to FROM sector_index_constituents WHERE index_id=? AND ins_code=?",
                (item.index_id, item.ins_code)).fetchall()
            for row in rows:
                if self._overlap(item.valid_from, item.valid_to, row["valid_from"], row["valid_to"]):
                    raise ValueError(f"overlapping membership interval for {item.index_id}/{item.ins_code}")
            self.connection.execute("""
                INSERT INTO sector_index_constituents
                (index_id, ins_code, group_code, valid_from, valid_to, initial_weight,
                 adjustment_factor, eligible, exclusion_reason, source_reference)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (item.index_id, item.ins_code, item.group_code, item.valid_from, item.valid_to,
                  item.initial_weight, item.adjustment_factor, int(item.eligible), item.exclusion_reason, source_reference))
            self.connection.execute("""
                INSERT INTO sector_index_events
                (index_id, ins_code, event_type, effective_date, source_reference, metadata_json)
                VALUES (?, ?, 'membership_added', ?, ?, ?)
            """, (item.index_id, item.ins_code, item.valid_from, source_reference,
                  json.dumps({"group_code": item.group_code}, sort_keys=True)))
            if item.valid_to is not None:
                removed_date = (date.fromisoformat(item.valid_to) + timedelta(days=1)).isoformat()
                self.connection.execute("""
                    INSERT INTO sector_index_events
                    (index_id, ins_code, event_type, effective_date, source_reference, metadata_json)
                    VALUES (?, ?, 'membership_removed', ?, ?, ?)
                """, (item.index_id, item.ins_code, removed_date, source_reference,
                      json.dumps({"group_code": item.group_code}, sort_keys=True)))

    def close_membership(self, index_id: str, ins_code: str, valid_to: str,
                         source_reference: str | None = None) -> None:
        date.fromisoformat(valid_to)
        with self.connection:
            rows = self.connection.execute("""
                SELECT valid_from FROM sector_index_constituents
                WHERE index_id=? AND ins_code=? AND valid_to IS NULL ORDER BY valid_from DESC
            """, (index_id, ins_code)).fetchall()
            if len(rows) != 1:
                raise ValueError(f"expected exactly one open membership for {index_id}/{ins_code}")
            if valid_to < rows[0]["valid_from"]:
                raise ValueError("valid_to cannot precede valid_from")
            self.connection.execute("""
                UPDATE sector_index_constituents SET valid_to=?
                WHERE index_id=? AND ins_code=? AND valid_from=?
            """, (valid_to, index_id, ins_code, rows[0]["valid_from"]))
            removed_date = (date.fromisoformat(valid_to) + timedelta(days=1)).isoformat()
            self.connection.execute("""
                INSERT INTO sector_index_events
                (index_id, ins_code, event_type, effective_date, source_reference, metadata_json)
                VALUES (?, ?, 'membership_removed', ?, ?, '{}')
            """, (index_id, ins_code, removed_date, source_reference))

    def transfer_membership(self, ins_code: str, from_group: str, to_group: str,
                            effective_date: str, source_reference: str,
                            initial_weight: float | None = None) -> None:
        """Move an instrument between groups without rewriting its prior interval."""
        if not ins_code or not from_group or not to_group or from_group == to_group:
            raise ValueError("instrument and two distinct group codes are required")
        if not (source_reference or "").strip():
            raise ValueError("group transfer requires a source_reference")
        start = date.fromisoformat(effective_date)
        old_end = (start - timedelta(days=1)).isoformat()
        old_index, new_index = f"sector:{from_group}", f"sector:{to_group}"
        with self.connection:
            old_rows = self.connection.execute("""
                SELECT valid_from FROM sector_index_constituents
                WHERE index_id=? AND ins_code=? AND valid_to IS NULL
                ORDER BY valid_from DESC
            """, (old_index, ins_code)).fetchall()
            if len(old_rows) != 1:
                raise ValueError(f"expected exactly one open membership for {old_index}/{ins_code}")
            if old_end < old_rows[0]["valid_from"]:
                raise ValueError("group transfer date must follow the old membership start")
            overlap = self.connection.execute("""
                SELECT 1 FROM sector_index_constituents
                WHERE index_id=? AND ins_code=? AND valid_from<=?
                  AND (valid_to IS NULL OR valid_to>=?)
            """, (new_index, ins_code, "9999-12-31", effective_date)).fetchone()
            if overlap:
                raise ValueError(f"overlapping target-group membership for {new_index}/{ins_code}")
            self.connection.execute("""
                UPDATE sector_index_constituents SET valid_to=?
                WHERE index_id=? AND ins_code=? AND valid_from=?
            """, (old_end, old_index, ins_code, old_rows[0]["valid_from"]))
            self.connection.execute("""
                INSERT INTO sector_index_constituents
                (index_id, ins_code, group_code, valid_from, initial_weight, adjustment_factor,
                 eligible, source_reference)
                VALUES (?, ?, ?, ?, ?, 1.0, 1, ?)
            """, (new_index, ins_code, to_group, effective_date, initial_weight, source_reference))
            metadata = json.dumps({"from_group": from_group, "to_group": to_group}, sort_keys=True)
            for index_id in (old_index, new_index):
                self.connection.execute("""
                    INSERT INTO sector_index_events
                    (index_id, ins_code, event_type, effective_date, source_reference, metadata_json)
                    VALUES (?, ?, 'group_changed', ?, ?, ?)
                """, (index_id, ins_code, effective_date, source_reference, metadata))

    def constituents_on(self, index_id: str, day: str) -> tuple[IndexConstituent, ...]:
        date.fromisoformat(day)
        rows = self.connection.execute("""
            SELECT * FROM sector_index_constituents
            WHERE index_id=? AND eligible=1 AND valid_from<=?
              AND (valid_to IS NULL OR valid_to>=?) ORDER BY ins_code
        """, (index_id, day, day)).fetchall()
        return tuple(IndexConstituent(r["index_id"], r["ins_code"], r["group_code"], r["valid_from"],
            r["valid_to"], r["initial_weight"], r["adjustment_factor"], bool(r["eligible"]), r["exclusion_reason"])
            for r in rows)

    def record_weights(self, index_id: str, day: str, weights: dict[str, float],
                       weight_type: str = "actual", source_reference: str | None = None) -> None:
        date.fromisoformat(day)
        if not index_id or weight_type not in {"actual", "initial", "rebalance"}:
            raise ValueError("index_id and a supported weight_type are required")
        if any(not isinstance(w, (int, float)) or w < 0 or w > 1 for w in weights.values()):
            raise ValueError("weights must be between 0 and 1")
        if weights and abs(sum(weights.values()) - 1.0) > 1e-6:
            raise ValueError("constituent weights must sum to 1")
        active = {item.ins_code for item in self.constituents_on(index_id, day)}
        if set(weights) != active:
            raise ValueError("weight symbols must exactly match active constituents on the requested date")
        with self.connection:
            self.connection.execute("DELETE FROM sector_index_constituent_weights WHERE index_id=? AND date=? AND weight_type=?",
                                    (index_id, day, weight_type))
            self.connection.executemany("""
                INSERT INTO sector_index_constituent_weights
                (index_id, ins_code, date, weight, weight_type, source_reference) VALUES (?, ?, ?, ?, ?, ?)
            """, [(index_id, code, day, float(weight), weight_type, source_reference)
                  for code, weight in sorted(weights.items())])

    def weights_on(self, index_id: str, day: str, weight_type: str = "actual") -> dict[str, float]:
        rows = self.connection.execute("""
            SELECT ins_code, weight FROM sector_index_constituent_weights
            WHERE index_id=? AND date=? AND weight_type=? ORDER BY ins_code
        """, (index_id, day, weight_type)).fetchall()
        return {r["ins_code"]: r["weight"] for r in rows}

    def _write_series_weights(self, series, weight_type: str = "actual",
                               source_reference: str | None = None, replace: bool = False) -> None:
        """Write daily weights inside the caller's transaction."""
        membership_index_id = f"sector:{series.definition.group_code}"
        index_id = f"{membership_index_id}:{series.definition.code}"
        if weight_type not in {"actual", "initial", "rebalance"}:
            raise ValueError("unsupported weight_type")
        if replace:
            self.connection.execute(
                "DELETE FROM sector_index_constituent_weights WHERE index_id=? AND weight_type=?",
                (index_id, weight_type),
            )
        for point in series.points:
            weights = dict(point.metadata.get("weights") or {})
            if not weights:
                raise ValueError(f"index point {point.date} has no constituent weight snapshot")
            if any(not isinstance(w, (int, float)) or not float(w) >= 0 or float(w) > 1 for w in weights.values()):
                raise ValueError(f"invalid constituent weight on {point.date}")
            if abs(sum(float(w) for w in weights.values()) - 1.0) > 1e-6:
                raise ValueError(f"constituent weights do not sum to 1 on {point.date}")
            active_snapshot = set(point.metadata.get("active_constituents") or ())
            if active_snapshot and set(weights) != active_snapshot:
                raise ValueError(f"weights do not match calculated active constituents on {point.date}")
            persisted_members = {item.ins_code for item in self.constituents_on(membership_index_id, point.date)}
            if persisted_members and set(weights) != persisted_members:
                raise ValueError(f"weights do not match persisted membership on {point.date}")
            self.connection.execute("""
                DELETE FROM sector_index_constituent_weights
                WHERE index_id=? AND date=? AND weight_type=?
            """, (index_id, point.date, weight_type))
            self.connection.executemany("""
                INSERT INTO sector_index_constituent_weights
                (index_id, ins_code, date, weight, weight_type, source_reference)
                VALUES (?, ?, ?, ?, ?, ?)
            """, [(index_id, code, point.date, float(weight), weight_type, source_reference)
                  for code, weight in sorted(weights.items())])

    def record_series_weights(self, series, weight_type: str = "actual",
                              source_reference: str | None = None) -> None:
        """Persist weight snapshots without replacing earlier dates."""
        with self.connection:
            self._write_series_weights(series, weight_type, source_reference, replace=False)

    def replace_series_weights(self, series, weight_type: str = "actual",
                                source_reference: str | None = None) -> None:
        """Atomically replace all daily weights for one complete index series."""
        with self.connection:
            self._write_series_weights(series, weight_type, source_reference, replace=True)

    def append_event(self, event: IndexEvent) -> int:
        if event.event_type == "cash_dividend" and "total_return" not in event.index_id:
            raise ValueError("cash_dividend events must be attached to a total_return index")
        with self.connection:
            cur = self.connection.execute("""
                INSERT INTO sector_index_events
                (index_id, ins_code, event_type, effective_date, adjustment_factor, source_reference, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (event.index_id, event.ins_code, event.event_type, event.effective_date,
                  event.adjustment_factor, event.source_reference,
                  json.dumps(event.metadata or {}, ensure_ascii=False, sort_keys=True)))
            return int(cur.lastrowid)

    def events_on(self, index_id: str, day: str) -> tuple[IndexEvent, ...]:
        rows = self.connection.execute("""
            SELECT * FROM sector_index_events WHERE index_id=? AND effective_date=? ORDER BY event_id
        """, (index_id, day)).fetchall()
        return tuple(IndexEvent(r["ins_code"], r["event_type"], r["effective_date"], r["index_id"],
            r["adjustment_factor"], r["source_reference"], json.loads(r["metadata_json"])) for r in rows)

    def is_suspended(self, index_id: str, ins_code: str, day: str) -> bool:
        rows = self.connection.execute("""
            SELECT event_type FROM sector_index_events
            WHERE index_id=? AND ins_code=? AND effective_date<=?
              AND event_type IN ('suspension', 'resumption') ORDER BY effective_date, event_id
        """, (index_id, ins_code, day)).fetchall()
        suspended = False
        for row in rows:
            suspended = row["event_type"] == "suspension"
        return suspended

    # Phase 1 compatibility: these methods never infer historical membership from a current snapshot.
    def replace_group(self, group_code: str, constituents: list[Constituent]) -> None:
        if any(c.group_code != group_code for c in constituents):
            raise ValueError("all constituents must belong to the requested group")
        for c in constituents:
            item = IndexConstituent(f"sector:{group_code}", c.instrument_id, group_code, c.effective_from,
                c.effective_to, None, 1.0, c.eligible, c.exclusion_reason)
            with self.connection:
                self.connection.execute("""
                    INSERT INTO sector_index_constituents
                    (index_id, ins_code, group_code, valid_from, valid_to, initial_weight,
                     adjustment_factor, eligible, exclusion_reason, source_reference)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(index_id, ins_code, valid_from) DO UPDATE SET
                    valid_to=excluded.valid_to, eligible=excluded.eligible, exclusion_reason=excluded.exclusion_reason
                """, (item.index_id, item.ins_code, item.group_code, item.valid_from, item.valid_to,
                      item.initial_weight, item.adjustment_factor, int(item.eligible), item.exclusion_reason,
                      "phase1_compatibility"))

    def list_group(self, group_code: str) -> tuple[Constituent, ...]:
        rows = self.connection.execute("""
            SELECT ins_code, group_code, valid_from, valid_to, eligible, exclusion_reason
            FROM sector_index_constituents WHERE group_code=? ORDER BY valid_from, ins_code
        """, (group_code,)).fetchall()
        return tuple(Constituent(r["ins_code"], r["group_code"], r["valid_from"], r["valid_to"],
            bool(r["eligible"]), r["exclusion_reason"]) for r in rows)

    def append_change(self, change: ConstituentChange) -> None:
        with self.connection:
            self.connection.execute("INSERT INTO sector_index_constituent_changes VALUES (?, ?, ?, ?, ?)",
                (change.instrument_id, change.effective_date, change.action, change.reason, change.source))
