"""Read-only Phase 2 Feature Store contract validation."""
from __future__ import annotations
import sqlite3
from pathlib import Path
from typing import Any

class FeatureStoreContractError(RuntimeError):
    pass

def readonly_connection(path: str | Path) -> sqlite3.Connection:
    target = Path(path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(target)
    conn = sqlite3.connect(target.as_uri() + "?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn

def validate_feature_run(path: str | Path, *, expected_run_id: str,
                         expected_source_fingerprint: str) -> dict[str, Any]:
    conn = readonly_connection(path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"feature_runs", "position_observations"}.issubset(tables):
            raise FeatureStoreContractError("Phase 2 Feature Store schema is incomplete")
        columns = {r[1] for r in conn.execute('PRAGMA table_info("feature_runs")')}
        required = {"run_id","feature_set_id","feature_set_version","status","source_fingerprint","completed_at"}
        if not required.issubset(columns):
            raise FeatureStoreContractError("Phase 2 feature_runs contract is incomplete")
        run = conn.execute("SELECT * FROM feature_runs WHERE run_id=?", (expected_run_id,)).fetchone()
        if run is None or run["status"] != "completed":
            raise FeatureStoreContractError("Phase 2 run is missing or not completed")
        if run["feature_set_id"] != "investor_profile" or run["feature_set_version"] != "1.0.0":
            raise FeatureStoreContractError("unsupported Phase 2 feature-set version")
        if str(run["source_fingerprint"]) != str(expected_source_fingerprint):
            raise FeatureStoreContractError("Phase 2 source fingerprint differs from Phase 4 graph")
        return {"feature_run_id":str(run["run_id"]),"feature_set_id":str(run["feature_set_id"]),
                "feature_set_version":str(run["feature_set_version"]),
                "source_fingerprint":str(run["source_fingerprint"]),"status":str(run["status"])}
    finally:
        conn.close()
