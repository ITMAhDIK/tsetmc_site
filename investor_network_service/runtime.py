"""Runtime configuration and service readiness checks."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from .repository import NetworkRepositoryError,active_run,readonly_connection

@dataclass(frozen=True)
class Settings:
    database_path:str
    trusted_hosts:tuple[str,...]
    allowed_origins:tuple[str,...]
    @classmethod
    def from_env(cls):
        return cls(
            database_path=os.getenv("INVESTOR_NETWORK_DB_PATH","/var/lib/tloomberg/investor-network/investor_network.sqlite"),
            trusted_hosts=tuple(x.strip() for x in os.getenv("INVESTOR_NETWORK_TRUSTED_HOSTS","").split(",") if x.strip()),
            allowed_origins=tuple(x.strip().rstrip("/") for x in os.getenv("INVESTOR_NETWORK_ALLOWED_ORIGINS","").split(",") if x.strip()))

def health_payload():
    return {"status":"ok","service":"investor-network"}

def readiness_payload(database_path:str):
    if not Path(database_path).is_file():
        raise NetworkRepositoryError("Investor Network database is not built")
    conn=readonly_connection(database_path)
    try:
        run=active_run(conn)
        try:
            metadata=json.loads(run["metadata_json"])
        except (TypeError,json.JSONDecodeError) as exc:
            raise NetworkRepositoryError("active Investor Network run metadata is invalid") from exc
        return {"status":"ready","service":"investor-network","active_run_id":run["run_id"],
            "created_at":run["created_at"],"node_count":int(run["node_count"]),
            "edge_count":int(run["edge_count"]),
            "data_quality_status":metadata.get("data_quality_status","unknown"),
            "data_quality_warnings":metadata.get("data_quality_warnings",[])}
    finally:
        conn.close()
