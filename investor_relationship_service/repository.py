"""Read-only market adapters and atomic graph projection writer."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .engine import SCHEMA_VERSION, build_events, compute_relationships


class RelationshipDataUnavailable(RuntimeError):
    """Raised when the source/Sidecar contract is not ready."""


def _readonly_uri(path: str | os.PathLike[str]) -> str:
    return Path(path).resolve().as_uri() + "?mode=ro"


def _table_names(conn: sqlite3.Connection, schema: str = "main") -> set[str]:
    return {
        str(row[0]) for row in conn.execute(
            f"SELECT name FROM {schema}.sqlite_master WHERE type='table'"
        ).fetchall()
    }


def _load_sector_registry(site_dir: str) -> dict[str, dict[str, Any]]:
    path = Path(site_dir) / "data" / "instrument_sectors.json"
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    instruments = payload.get("instruments", {})
    if not isinstance(instruments, dict):
        return {}
    registry: dict[str, dict[str, Any]] = {}
    for key, value in instruments.items():
        if not isinstance(value, dict):
            continue
        ins_code = str(value.get("ins_code") or key).strip()
        if ins_code:
            registry[ins_code] = {
                "cSecVal": str(value.get("cSecVal") or "").strip() or None,
                "lSecVal": str(value.get("lSecVal") or "").strip() or None,
            }
    return registry


def _open_market_stores(source_db_path: str, sidecar_path: str) -> sqlite3.Connection:
    if not Path(source_db_path).is_file():
        raise RelationshipDataUnavailable("market source database is not mounted")
    if not Path(sidecar_path).is_file():
        raise RelationshipDataUnavailable("completed market Sidecar is not mounted")
    conn = sqlite3.connect(_readonly_uri(sidecar_path), uri=True, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("ATTACH DATABASE ? AS source", (_readonly_uri(source_db_path),))
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=15000")
        if {"site_holder_history", "site_meta"} - _table_names(conn):
            raise RelationshipDataUnavailable("holder history projection is incomplete")
        if {"shareholder_id_xref", "shareholders"} - _table_names(conn, "source"):
            raise RelationshipDataUnavailable("source identity schema is incomplete")
        marker = conn.execute("SELECT value FROM site_meta WHERE key='last_refresh'").fetchone()
        if not marker or not marker["value"]:
            raise RelationshipDataUnavailable("market Sidecar has no completed refresh marker")
        return conn
    except Exception:
        conn.close()
        raise


def _iter_candidate_rows(conn: sqlite3.Connection, batch_size: int = 20_000) -> Iterator[dict[str, Any]]:
    sql = """
        SELECT
            h.id, h.id_scheme, h.shareholder_id, h.ins_code, h.symbol,
            h.identity_status, h.date, h.previous_date, h.shares_change,
            h.gap_trading_days, h.change_type, h.change_calculation_status,
            h.corporate_action, h.corporate_action_ratio, h.anomaly_flags,
            h.data_available,
            x.canonical_scheme, x.canonical_id, x.status AS canonical_status,
            n.name AS canonical_name, n.shareholder_type AS shareholder_type
        FROM site_holder_history AS h
        LEFT JOIN source.shareholder_id_xref AS x
          ON x.ins_code=h.ins_code
         AND x.source_scheme=h.id_scheme
         AND x.source_id=h.shareholder_id
        LEFT JOIN source.shareholders AS n
          ON n.id_scheme=CASE
                WHEN x.status IN ('verified_same_source_row','inferred_exact_match')
                THEN x.canonical_scheme ELSE h.id_scheme END
         AND n.shareholder_id=CASE
                WHEN x.status IN ('verified_same_source_row','inferred_exact_match')
                THEN x.canonical_id ELSE h.shareholder_id END
        WHERE h.data_available=1
          AND h.change_type IN ('increase','decrease','new','unknown')
        ORDER BY h.date, h.ins_code, h.id_scheme, h.shareholder_id, h.id
    """
    cursor = conn.execute(sql)
    while True:
        rows = cursor.fetchmany(batch_size)
        if not rows:
            break
        for row in rows:
            yield dict(row)


def _metadata_value(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM site_meta WHERE key=?", (key,)).fetchone()
    return str(row["value"]) if row and row["value"] is not None else None


def _create_projection_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        PRAGMA journal_mode=DELETE;
        PRAGMA synchronous=FULL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE investor_nodes (
            investor_key TEXT PRIMARY KEY, id_scheme TEXT NOT NULL,
            shareholder_id INTEGER NOT NULL, display_name TEXT,
            shareholder_type TEXT, event_count INTEGER NOT NULL DEFAULT 0,
            relationship_count INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE relationship_edges (
            investor_a TEXT NOT NULL, investor_b TEXT NOT NULL,
            raw_score REAL NOT NULL, positive_raw_score REAL NOT NULL,
            opposition_raw_score REAL NOT NULL, normalized_score REAL NOT NULL,
            confidence_score REAL NOT NULL, identity_confidence REAL NOT NULL,
            same_instrument_count INTEGER NOT NULL, same_sector_count INTEGER NOT NULL,
            buy_buy_count INTEGER NOT NULL, sell_sell_count INTEGER NOT NULL,
            opposed_count INTEGER NOT NULL, first_evidence_date TEXT,
            last_evidence_date TEXT, PRIMARY KEY (investor_a, investor_b),
            CHECK (investor_a < investor_b)
        );
        CREATE INDEX idx_relationship_edges_a ON relationship_edges(investor_a, normalized_score DESC);
        CREATE INDEX idx_relationship_edges_b ON relationship_edges(investor_b, normalized_score DESC);
        CREATE INDEX idx_relationship_edges_score ON relationship_edges(normalized_score DESC);
        CREATE TABLE relationship_evidence (
            id INTEGER PRIMARY KEY, investor_a TEXT NOT NULL, investor_b TEXT NOT NULL,
            evidence_type TEXT NOT NULL, ins_code TEXT, symbol_a TEXT NOT NULL,
            symbol_b TEXT NOT NULL, sector_code TEXT, sector_name TEXT,
            direction_a TEXT NOT NULL, direction_b TEXT NOT NULL,
            start_date_a TEXT NOT NULL, end_date_a TEXT NOT NULL,
            start_date_b TEXT NOT NULL, end_date_b TEXT NOT NULL,
            distance_days INTEGER NOT NULL, temporal_weight REAL NOT NULL,
            recency_weight REAL NOT NULL, identity_confidence REAL NOT NULL,
            source_confidence REAL NOT NULL, contribution REAL NOT NULL,
            observation_count_a INTEGER NOT NULL, observation_count_b INTEGER NOT NULL
        );
        CREATE INDEX idx_relationship_evidence_pair
            ON relationship_evidence(investor_a, investor_b, contribution DESC);
    """)


def _relationship_counts(edges: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for edge in edges:
        counts[edge["investor_a"]] = counts.get(edge["investor_a"], 0) + 1
        counts[edge["investor_b"]] = counts.get(edge["investor_b"], 0) + 1
    return counts


def rebuild_relationship_database(
    *,
    source_db_path: str,
    sidecar_path: str,
    output_db_path: str,
    site_dir: str,
    proximity_days: int = 30,
    proximity_tau_days: float = 15.0,
    recency_half_life_days: float = 90.0,
    score_scale: float = 3.0,
    episode_gap_days: int = 5,
    max_instrument_candidates_per_event: int = 1000,
    max_sector_candidates_per_event: int = 20,
) -> dict[str, Any]:
    """Build a graph snapshot and atomically replace the previous projection."""
    market = _open_market_stores(source_db_path, sidecar_path)
    try:
        market.execute("BEGIN")
        refresh_marker = _metadata_value(market, "last_refresh")
        sidecar_version = _metadata_value(market, "sidecar_version") or "unknown"
        sectors = _load_sector_registry(site_dir)
        rows = list(_iter_candidate_rows(market))
        events, nodes, input_counts = build_events(
            rows, sectors, as_of_date=date.today(), episode_gap_days=episode_gap_days,
        )
        edges = compute_relationships(
            events, as_of_date=date.today(), proximity_days=proximity_days,
            proximity_tau_days=proximity_tau_days,
            recency_half_life_days=recency_half_life_days, score_scale=score_scale,
            max_instrument_candidates_per_event=max_instrument_candidates_per_event,
            max_sector_candidates_per_event=max_sector_candidates_per_event,
        )
        source_stat = os.stat(source_db_path)
        result = {
            "schema_version": SCHEMA_VERSION,
            "built_at": datetime.now(timezone.utc).isoformat(),
            "source_refresh_marker": refresh_marker or "",
            "source_fingerprint": f"{source_stat.st_size}:{int(source_stat.st_mtime)}",
            "sidecar_version": sidecar_version,
            "sector_registry_instruments": len(sectors),
            "max_instrument_candidates_per_event": max_instrument_candidates_per_event,
            "max_sector_candidates_per_event": max_sector_candidates_per_event,
            "events": len(events), "investors": len(nodes), "relationships": len(edges),
            **input_counts,
        }
    finally:
        market.close()

    output = Path(output_db_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=output.name + ".", suffix=".building", dir=str(output.parent))
    os.close(fd)
    temp_path = Path(temp_name)
    try:
        conn = sqlite3.connect(temp_path)
        try:
            _create_projection_schema(conn)
            with conn:
                conn.executemany(
                    "INSERT INTO metadata(key,value) VALUES(?,?)",
                    [(key, json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value)
                     for key, value in result.items()],
                )
                conn.executemany(
                    """INSERT INTO investor_nodes
                       (investor_key,id_scheme,shareholder_id,display_name,shareholder_type,event_count,relationship_count)
                       VALUES(?,?,?,?,?,?,0)""",
                    [(n["investor_key"], n["id_scheme"], n["shareholder_id"],
                      n.get("display_name"), n.get("shareholder_type"), n["event_count"])
                     for n in nodes.values()],
                )
                conn.executemany(
                    """INSERT INTO relationship_edges
                       (investor_a,investor_b,raw_score,positive_raw_score,opposition_raw_score,
                        normalized_score,confidence_score,identity_confidence,same_instrument_count,
                        same_sector_count,buy_buy_count,sell_sell_count,opposed_count,
                        first_evidence_date,last_evidence_date)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    [(e["investor_a"],e["investor_b"],e["raw_score"],e["positive_raw_score"],
                      e["opposition_raw_score"],e["normalized_score"],e["confidence_score"],
                      e["identity_confidence"],e["same_instrument_count"],e["same_sector_count"],
                      e["buy_buy_count"],e["sell_sell_count"],e["opposed_count"],
                      e["first_evidence_date"],e["last_evidence_date"]) for e in edges],
                )
                evidence_rows = []
                for edge in edges:
                    for item in edge["evidence"]:
                        evidence_rows.append((
                            edge["investor_a"],edge["investor_b"],item["evidence_type"],item["ins_code"],
                            item["symbol_a"],item["symbol_b"],item["sector_code"],item["sector_name"],
                            item["direction_a"],item["direction_b"],item["start_date_a"],item["end_date_a"],
                            item["start_date_b"],item["end_date_b"],item["distance_days"],item["temporal_weight"],
                            item["recency_weight"],item["identity_confidence"],item["source_confidence"],
                            item["contribution"],item["observation_count_a"],item["observation_count_b"],
                        ))
                conn.executemany(
                    """INSERT INTO relationship_evidence
                       (investor_a,investor_b,evidence_type,ins_code,symbol_a,symbol_b,sector_code,
                        sector_name,direction_a,direction_b,start_date_a,end_date_a,start_date_b,
                        end_date_b,distance_days,temporal_weight,recency_weight,identity_confidence,
                        source_confidence,contribution,observation_count_a,observation_count_b)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    evidence_rows,
                )
                for investor_key, count in _relationship_counts(edges).items():
                    conn.execute(
                        "UPDATE investor_nodes SET relationship_count=? WHERE investor_key=?",
                        (count, investor_key),
                    )
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise RuntimeError(f"relationship projection integrity check failed: {integrity}")
        finally:
            conn.close()
        os.replace(temp_path, output)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return result
