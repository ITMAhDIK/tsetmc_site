"""Service-owned append-only SQLite snapshots and read-only query repository."""
from __future__ import annotations
import json
import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

class NetworkRepositoryError(RuntimeError):
    pass

def readonly_connection(path: str | Path) -> sqlite3.Connection:
    target=Path(path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(target)
    conn=sqlite3.connect(target.as_uri()+"?mode=ro",uri=True,timeout=10)
    conn.row_factory=sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    return conn

def _schema_path() -> Path:
    return Path(__file__).with_name("schema")/"network.sql"

def persist_snapshot(output_path: str | Path, *, run: dict[str,Any],
                     nodes: list[dict[str,Any]], edges: list[dict[str,Any]],
                     communities: list[dict[str,Any]]) -> dict[str,Any]:
    output=Path(output_path).expanduser().resolve()
    protected={Path(p).resolve() for p in run.get("protected_input_paths",[]) if p}
    if output in protected:
        raise NetworkRepositoryError("service output must not overwrite an input database")
    output.parent.mkdir(parents=True,exist_ok=True)
    fd,temp_name=tempfile.mkstemp(prefix=output.name+".",suffix=".building",dir=output.parent)
    os.close(fd)
    temp=Path(temp_name)
    try:
        if output.is_file():
            source=sqlite3.connect(output)
            target=sqlite3.connect(temp)
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()
        conn=sqlite3.connect(temp,timeout=60)
        try:
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("PRAGMA synchronous=FULL")
            conn.executescript(_schema_path().read_text(encoding="utf-8"))
            with conn:
                if conn.execute("SELECT 1 FROM network_runs WHERE run_id=?",(run["run_id"],)).fetchone():
                    raise NetworkRepositoryError("network run_id already exists; runs are immutable")
                conn.execute("""INSERT INTO network_runs VALUES(
                    ?,1,?,'completed',?,?,?,?,?,?,?,?,?,?)""",(
                    run["run_id"],run["service_version"],run["created_at"],
                    run["source_graph_type"],run["source_graph_version"],run["feature_run_id"],
                    run.get("classification_run_id"),run["phase5_validation_id"],
                    run["source_fingerprint"],len(nodes),len(edges),
                    json.dumps(run["metadata"],ensure_ascii=False,sort_keys=True,allow_nan=False)))
                for node in nodes:
                    conn.execute("""INSERT INTO network_nodes(
                        run_id,graph_type,investor_key,id_scheme,shareholder_id,display_name,
                        shareholder_type,capital_tier_code,capital_tier_label_fa,
                        capital_reference_value_rial,capital_percentile_rank,
                        capital_classification_reason,observed_company_count,observed_date_count,
                        identity_confidence_mean,community_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(
                        run["run_id"],node["graph_type"],node["investor_key"],node["id_scheme"],
                        node["shareholder_id"],node.get("display_name"),node.get("shareholder_type"),
                        node.get("capital_tier_code","unknown"),node.get("capital_tier_label_fa","نامشخص"),
                        node.get("capital_reference_value_rial"),node.get("capital_percentile_rank"),
                        node.get("capital_classification_reason"),int(node.get("observed_company_count",0)),
                        int(node.get("observed_date_count",0)),float(node.get("identity_confidence_mean",0)),
                        node.get("community_id")))
                for edge in edges:
                    conn.execute("""INSERT INTO network_edges(
                        run_id,graph_type,investor_a,investor_b,score,score_semantics,confidence,
                        identity_confidence,common_company_count,shared_observation_dates,
                        overlap_start_date,overlap_end_date,evidence_json)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",(
                        run["run_id"],edge["graph_type"],edge["investor_a"],edge["investor_b"],
                        edge["score"],edge["score_semantics"],edge["confidence"],edge["identity_confidence"],
                        edge.get("common_company_count",0),edge.get("shared_observation_dates",0),
                        edge.get("overlap_start_date"),edge.get("overlap_end_date"),
                        json.dumps(edge.get("evidence",[]),ensure_ascii=False,sort_keys=True,allow_nan=False)))
                for item in communities:
                    conn.execute("INSERT INTO network_communities VALUES(?,?,?,?,?,?)",(
                        run["run_id"],item["graph_type"],item["community_id"],item["member_count"],
                        item["edge_count"],json.dumps(item["members"],ensure_ascii=False)))
                conn.execute("""INSERT INTO service_metadata(key,value) VALUES('schema_version','1')
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value""")
                conn.execute("""INSERT INTO service_metadata(key,value) VALUES('active_run_id',?)
                    ON CONFLICT(key) DO UPDATE SET value=excluded.value""",(run["run_id"],))
            integrity=conn.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity!="ok":
                raise NetworkRepositoryError(f"network store integrity_check failed: {integrity}")
        finally:
            conn.close()
        os.replace(temp,output)
        return {"status":"completed","run_id":run["run_id"],"output_database":str(output),
                "nodes":len(nodes),"edges":len(edges),"communities":len(communities)}
    except Exception:
        temp.unlink(missing_ok=True)
        raise

def active_run(conn: sqlite3.Connection) -> sqlite3.Row:
    tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    required={"service_metadata","network_runs","network_nodes","network_edges","network_communities"}
    if not required.issubset(tables):
        raise NetworkRepositoryError("Investor Network database schema is incomplete")
    schema=conn.execute("SELECT value FROM service_metadata WHERE key='schema_version'").fetchone()
    if schema is None or str(schema["value"]) != "1":
        raise NetworkRepositoryError("unsupported Investor Network database schema version")
    meta=conn.execute("SELECT value FROM service_metadata WHERE key='active_run_id'").fetchone()
    if meta is None:
        raise NetworkRepositoryError("Investor Network has no published run")
    run=conn.execute("SELECT * FROM network_runs WHERE run_id=? AND status='completed'",(meta["value"],)).fetchone()
    if run is None:
        raise NetworkRepositoryError("active Investor Network run is missing or incomplete")
    if int(run["schema_version"]) != 1 or str(run["service_version"]) != "1.0.0":
        raise NetworkRepositoryError("active Investor Network run uses an unsupported schema or service version")
    return run
