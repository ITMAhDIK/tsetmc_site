#!/usr/bin/env python3
"""Read-only readiness audit for the Sector Index Engine.

The auditor discovers schemas at runtime. It never creates tables, attaches a
writable database, or updates source files. It intentionally reports unknown
fields as unknown rather than guessing column names.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any


TABLE_CANDIDATES = (
    "companies", "equity_universe", "trading_days", "company_daily",
    "corporate_actions", "shareholder_holdings",
)
DATE_CANDIDATES = ("date", "trade_date", "d_even", "deven", "effective_date")
INS_CANDIDATES = ("ins_code", "inscode", "instrument_code")
MARKET_CANDIDATES = ("market", "market_code", "market_type", "flow", "board")
PRICE_CANDIDATES = ("p_closing", "closing_price", "close", "pc")
SHARES_CANDIDATES = ("total_company_shares", "total_shares", "issued_shares", "z_titad", "ztitad")


def _pick(columns: set[str], candidates: tuple[str, ...]) -> str | None:
    by_lower = {name.lower(): name for name in columns}
    return next((by_lower[name] for name in candidates if name in by_lower), None)


def _table_info(conn: sqlite3.Connection, table: str) -> list[str]:
    # Table names come only from sqlite_master and are quoted defensively.
    escaped = table.replace('"', '""')
    return [str(row[1]) for row in conn.execute(f'PRAGMA table_info("{escaped}")')]


def _count(conn: sqlite3.Connection, table: str) -> int:
    escaped = table.replace('"', '""')
    return int(conn.execute(f'SELECT COUNT(*) FROM "{escaped}"').fetchone()[0])


def _date_coverage(conn: sqlite3.Connection, table: str, date_col: str) -> dict[str, Any]:
    escaped_table, escaped_col = table.replace('"', '""'), date_col.replace('"', '""')
    row = conn.execute(
        f'SELECT MIN("{escaped_col}"), MAX("{escaped_col}"), COUNT("{escaped_col}") '
        f'FROM "{escaped_table}"'
    ).fetchone()
    return {"earliest": row[0], "latest": row[1], "non_null_rows": int(row[2])}


def audit(source_db: str, registry_path: str | None = None) -> dict[str, Any]:
    path = Path(source_db).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"source database does not exist: {path}")
    uri = path.as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    try:
        table_names = {
            str(row[0]) for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        tables: dict[str, Any] = {}
        for name in TABLE_CANDIDATES:
            if name not in table_names:
                tables[name] = {"exists": False}
                continue
            columns = set(_table_info(conn, name))
            record: dict[str, Any] = {
                "exists": True,
                "row_count": _count(conn, name),
                "columns": sorted(columns),
            }
            ins_col = _pick(columns, INS_CANDIDATES)
            date_col = _pick(columns, DATE_CANDIDATES)
            market_col = _pick(columns, MARKET_CANDIDATES)
            if ins_col:
                record["distinct_instruments"] = int(conn.execute(
                    f'SELECT COUNT(DISTINCT "{ins_col}") FROM "{name}" '
                    f'WHERE "{ins_col}" IS NOT NULL'
                ).fetchone()[0])
            if date_col:
                record["date_coverage"] = _date_coverage(conn, name, date_col)
            if market_col:
                escaped = market_col.replace('"', '""')
                record["market_values"] = {
                    str(row[0]) if row[0] is not None else "<NULL>": int(row[1])
                    for row in conn.execute(
                        f'SELECT "{escaped}", COUNT(*) FROM "{name}" GROUP BY "{escaped}"'
                    )
                }
            price_col = _pick(columns, PRICE_CANDIDATES)
            if price_col:
                escaped = price_col.replace('"', '""')
                record["non_null_price_rows"] = int(conn.execute(
                    f'SELECT COUNT(*) FROM "{name}" WHERE "{escaped}" IS NOT NULL'
                ).fetchone()[0])
            shares_col = _pick(columns, SHARES_CANDIDATES)
            if shares_col:
                escaped = shares_col.replace('"', '""')
                record["non_null_issued_share_rows"] = int(conn.execute(
                    f'SELECT COUNT(*) FROM "{name}" WHERE "{escaped}" IS NOT NULL'
                ).fetchone()[0])
            tables[name] = record

        extra_event_tables = sorted(
            name for name in table_names
            if any(token in name.lower() for token in ("dividend", "dps", "corporate", "status", "delist", "instrument_history"))
        )
        for name in extra_event_tables:
            if name not in tables:
                tables[name] = {
                    "exists": True,
                    "row_count": _count(conn, name),
                    "columns": sorted(_table_info(conn, name)),
                    "discovery": "name-based candidate; semantics require validation",
                }

        registry: dict[str, Any] = {"provided": False}
        if registry_path:
            rp = Path(registry_path).expanduser().resolve()
            if rp.is_file():
                document = json.loads(rp.read_text(encoding="utf-8"))
                items = document.get("instruments", {})
                if not isinstance(items, dict):
                    raise ValueError("registry.instruments must be an object")
                registry_codes = {str(k) for k in items}
                registry_groups = Counter(
                    str(v.get("cSecVal")) for v in items.values()
                    if isinstance(v, dict) and v.get("cSecVal") not in (None, "")
                )
                registry = {
                    "provided": True,
                    "path": str(rp),
                    "generated_at": document.get("generated_at"),
                    "source": document.get("source"),
                    "instrument_count": len(registry_codes),
                    "distinct_group_codes": len(registry_groups),
                    "group_member_counts": dict(sorted(registry_groups.items())),
                    "missing_fields": {
                        key: sum(
                            1 for value in items.values()
                            if not isinstance(value, dict) or value.get(key) in (None, "")
                        )
                        for key in ("ins_code", "symbol", "cSecVal", "lSecVal")
                    },
                }
                # Reconcile against each source universe only when the exact
                # identifier column is discoverable. No market eligibility is inferred.
                for table in ("companies", "equity_universe"):
                    info = tables.get(table, {})
                    if not info.get("exists"):
                        continue
                    col = _pick(set(info["columns"]), INS_CANDIDATES)
                    if not col:
                        continue
                    escaped = col.replace('"', '""')
                    source_codes = {
                        str(row[0]) for row in conn.execute(
                            f'SELECT DISTINCT "{escaped}" FROM "{table}" '
                            f'WHERE "{escaped}" IS NOT NULL'
                        )
                    }
                    registry[f"reconciliation_vs_{table}"] = {
                        "source_distinct_instruments": len(source_codes),
                        "registry_only": len(registry_codes - source_codes),
                        "source_only_not_in_registry": len(source_codes - registry_codes),
                        "intersection": len(source_codes & registry_codes),
                    }
            else:
                registry = {"provided": True, "path": str(rp), "error": "registry file not found"}

        return {
            "audit_version": 1,
            "source_db": str(path),
            "connection_mode": "sqlite mode=ro; PRAGMA query_only=ON",
            "source_tables": sorted(table_names),
            "tables": tables,
            "registry": registry,
            "limitations": [
                "Counts describe the supplied database snapshot only.",
                "Presence of a column does not prove semantic correctness or complete historical coverage.",
                "No market eligibility is inferred from a company row or registry membership.",
                "Corporate-action and dividend semantics require event-level validation.",
                "Historical group membership cannot be inferred from a current registry snapshot.",
            ],
        }
    finally:
        conn.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-db", required=True)
    parser.add_argument("--registry", default="data/instrument_sectors.json")
    parser.add_argument("--output")
    args = parser.parse_args()
    result = audit(args.source_db, args.registry)
    rendered = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        Path(args.output).write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
