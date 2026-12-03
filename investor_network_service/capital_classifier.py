"""Read-only Phase 3 capital-tier adapter with strict Phase 2 lineage checks."""
from __future__ import annotations
from pathlib import Path
from typing import Any
from .feature_store import readonly_connection

class CapitalClassifierContractError(RuntimeError):
    pass

def load_capital_tiers(path: str | Path, *, run_id: str | None,
                       expected_feature_run_id: str, expected_source_fingerprint: str
                       ) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    conn = readonly_connection(path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"classification_runs","investor_capital_tiers"}.issubset(tables):
            raise CapitalClassifierContractError("Phase 3 classification schema is incomplete")
        if run_id:
            run = conn.execute("SELECT * FROM classification_runs WHERE run_id=?", (run_id,)).fetchone()
        else:
            run = conn.execute("""SELECT * FROM classification_runs
                WHERE status='completed' AND model_id='observed_equity_value_tier'
                ORDER BY completed_at DESC,rowid DESC LIMIT 1""").fetchone()
        if run is None or run["status"] != "completed":
            raise CapitalClassifierContractError("Phase 3 classification run is not completed")
        if run["model_id"] != "observed_equity_value_tier" or run["model_version"] != "1.0.0":
            raise CapitalClassifierContractError("unsupported Phase 3 model version")
        if str(run["feature_run_id"]) != expected_feature_run_id:
            raise CapitalClassifierContractError("Phase 3 run references a different Phase 2 run")
        if str(run["source_fingerprint"]) != expected_source_fingerprint:
            raise CapitalClassifierContractError("Phase 3 source fingerprint differs from graph")
        tiers = {}
        for row in conn.execute("""SELECT investor_key,tier_code,tier_label_fa,reference_value_rial,
            percentile_rank,reason FROM investor_capital_tiers WHERE run_id=?""", (run["run_id"],)):
            tiers[str(row["investor_key"])] = {
                "capital_tier_code":str(row["tier_code"]),"capital_tier_label_fa":str(row["tier_label_fa"]),
                "capital_reference_value_rial":row["reference_value_rial"],
                "capital_percentile_rank":row["percentile_rank"],
                "capital_classification_reason":row["reason"]}
        return tiers, {"capital_classification_run_id":str(run["run_id"]),
            "capital_model_id":str(run["model_id"]),"capital_model_version":str(run["model_version"]),
            "capital_feature_run_id":str(run["feature_run_id"]),
            "capital_source_fingerprint":str(run["source_fingerprint"])}
    finally:
        conn.close()
