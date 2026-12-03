from __future__ import annotations

import ast
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[2]


def _read(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def test_phase0_baseline_records_scope_and_forward_compatible_data_layers():
    doc = _read("docs/architecture/INVESTOR_NETWORK_PHASE_0_BASELINE.md")
    required = (
        "56d2332ac379e7a1e02ed1730da0cb1378f8ded2",
        "714ec3668e0fc2154af25c58705176c9d4df79e7",
        "not a verified friendship graph",
        "three-level capital classification is **not yet implemented**",
        "Source observations / provenance",
        "Identity evidence",
        "Feature snapshots",
        "Model registry and runs",
        "Classification outputs",
        "Graph snapshots",
        "Evidence ledger",
        "No merge, rebase, deployment",
    )
    for phrase in required:
        assert phrase in doc


def test_relationship_market_inputs_are_read_only_and_graph_is_separate():
    repository = _read("investor_relationship_service/repository.py")

    assert ' + "?mode=ro"' in repository
    assert "PRAGMA query_only=ON" in repository
    assert "ATTACH DATABASE ? AS source" in repository
    assert "CREATE TABLE relationship_edges" in repository
    assert "CREATE TABLE relationship_evidence" in repository
    assert "os.replace(temp_path, output)" in repository

    # The market input connection is opened read-only; the only database
    # creation path in this repository module is the dedicated graph output.
    assert "sqlite3.connect(temp_path)" in repository
    assert "sqlite3.connect(_readonly_uri(sidecar_path)" in repository


def test_relationship_api_is_read_only_and_rejects_date_scoped_global_ids():
    source = _read("investor_relationship_service/api.py")
    tree = ast.parse(source)

    route_methods: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if (
                isinstance(decorator, ast.Call)
                and isinstance(decorator.func, ast.Attribute)
                and isinstance(decorator.func.value, ast.Name)
                and decorator.func.value.id == "app"
            ):
                route_methods.add(decorator.func.attr.lower())

    assert route_methods == {"get"}
    assert 'STABLE_SCHEMES = {"share_id", "holder_id"}' in source
    assert "mode=ro" in source
    assert "PRAGMA query_only=ON" in source
    assert "ondate_share_id" not in source.split("STABLE_SCHEMES", 1)[1].split("\n", 1)[0]


def test_compose_keeps_graph_writer_and_reader_on_separate_permissions():
    compose = _read("docker-compose.market.production.yml")

    worker_start = compose.index("  investor-relationships-worker:")
    api_start = compose.index("  investor-relationships-api:", worker_start)
    edge_start = compose.index("  market-edge:", api_start)
    worker = compose[worker_start:api_start]
    api = compose[api_start:edge_start]

    assert "investor_relationship_data:/var/lib/tloomberg/relationships" in worker
    assert "investor_relationship_data:/var/lib/tloomberg/relationships:ro" in api
    assert ":/data/source/market.sqlite:ro" in worker
    assert "market_sidecar:/var/lib/tloomberg" in worker
    assert "read_only: true" in api
