"""Phase 8 isolated Shadow Build and read-only API/performance audit.

The manifest points at immutable Phase 2-5 artifacts. All network snapshots and
reports are written beneath --output-dir; source inputs are opened by the
existing read-only adapters and fingerprinted before/after the build.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

try:
    import resource
except ImportError:  # Windows
    resource = None

from fastapi.testclient import TestClient

from investor_network_service import api
from investor_network_service.graph_builder import build_network_snapshot
from investor_network_service.repository import readonly_connection


class ShadowBuildError(RuntimeError):
    pass


def sha256_file(path: str | Path) -> str:
    target = Path(path).resolve()
    digest = hashlib.sha256()
    with target.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def input_fingerprints(model: dict[str, Any]) -> dict[str, str]:
    required = ("phase4_graph_path", "feature_store_path", "phase5_report_path")
    optional = ("classification_store_path", "event_affinity_db_path", "dataset_benchmark_path")
    sqlite_inputs = {"phase4_graph_path", "feature_store_path", "classification_store_path", "event_affinity_db_path"}
    result: dict[str, str] = {}
    for key in (*required, *optional):
        raw = model.get(key)
        if not raw:
            if key in required:
                raise ShadowBuildError(f"required input is missing from manifest: {key}")
            continue
        path = Path(raw).expanduser().resolve()
        if not path.is_file():
            raise ShadowBuildError(f"required input is missing: {key}")
        result[str(path)] = sha256_file(path)
        # SQLite may keep committed data in WAL and may create transient SHM/journal
        # companions. Record their presence as well as their digest so a read-only
        # shadow run cannot silently alter or checkpoint any protected source DB.
        if key in sqlite_inputs:
            companions = {suffix: Path(f"{path}{suffix}") for suffix in ("-wal", "-shm", "-journal")}
            if companions["-wal"].is_file() and not companions["-shm"].is_file():
                raise ShadowBuildError(
                    f"SQLite input has a WAL file but no SHM companion; refusing a read that could create one: {key}"
                )
            for suffix, companion in companions.items():
                result[str(companion)] = sha256_file(companion) if companion.is_file() else "<missing>"
    return result


def validate_output_targets(models: list[dict[str, Any]], output_dir: Path) -> list[Path]:
    output_dir = output_dir.expanduser().resolve()
    targets: list[Path] = []
    protected: set[str] = set()
    for model in models:
        protected.update(input_fingerprints(model))
    for model in models:
        target = (output_dir / f"shadow-{model['model_id']}.sqlite").resolve()
        targets.append(target)
        if str(target) in protected:
            raise ShadowBuildError("shadow output must not overlap a protected input or SQLite companion")
        if target.exists():
            raise ShadowBuildError(f"shadow output already exists; choose a fresh output directory: {target}")
    if len({str(path) for path in targets}) != len(targets):
        raise ShadowBuildError("shadow output paths must be unique")
    return targets


def percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    import math
    index = min(len(ordered) - 1, max(0, math.ceil(len(ordered) * quantile) - 1))
    return round(ordered[index], 3)


def _api_probe(database_path: Path, sample_investor: str | None, repeats: int) -> dict[str, Any]:
    original_settings = api.settings
    api.settings = replace(original_settings, database_path=str(database_path))
    timings: dict[str, list[float]] = {
        "readyz": [], "graph": [], "tiers": [], "communities": [],
    }
    statuses: dict[str, int] = {}
    try:
        with TestClient(api.app) as client:
            for _ in range(repeats):
                for name, path in (
                    ("readyz", "/readyz"),
                    ("graph", "/api/v1/network/graph?limit=20000"),
                    ("tiers", "/api/v1/network/tiers?include_investors=true&limit=5000"),
                    ("communities", "/api/v1/network/communities?limit=5000"),
                ):
                    started = time.perf_counter()
                    response = client.get(path)
                    timings[name].append((time.perf_counter() - started) * 1000)
                    statuses[name] = response.status_code
                    if response.status_code != 200:
                        raise ShadowBuildError(f"API probe {name} returned HTTP {response.status_code}")
            if sample_investor:
                for name, path in (
                    ("investor_detail", f"/api/v1/network/investors/{sample_investor}"),
                    ("investor_connections", f"/api/v1/network/investors/{sample_investor}/connections?limit=1000"),
                ):
                    started = time.perf_counter()
                    response = client.get(path)
                    timings[name] = [(time.perf_counter() - started) * 1000]
                    statuses[name] = response.status_code
                    if response.status_code != 200:
                        raise ShadowBuildError(f"API probe {name} returned HTTP {response.status_code}")
    finally:
        api.settings = original_settings
    return {
        "http_status": statuses,
        "latency_ms": {
            name: {
                "p50": percentile(values, 0.50),
                "p95": percentile(values, 0.95),
                "max": round(max(values), 3),
            }
            for name, values in timings.items() if values
        },
        "repeats": repeats,
        "transport": "in-process FastAPI TestClient; excludes external network/TLS/load-balancer latency",
    }


def _snapshot_stats(database_path: Path) -> dict[str, Any]:
    conn = readonly_connection(database_path)
    try:
        run = conn.execute(
            "SELECT run_id,node_count,edge_count,metadata_json FROM network_runs "
            "WHERE run_id=(SELECT value FROM service_metadata WHERE key='active_run_id')"
        ).fetchone()
        if run is None:
            raise ShadowBuildError("shadow output has no active completed run")
        counts = {
            "co_investment_overlap": conn.execute(
                "SELECT COUNT(*) FROM network_edges WHERE run_id=? AND graph_type='co_investment_overlap'",
                (run["run_id"],),
            ).fetchone()[0],
            "event_affinity": conn.execute(
                "SELECT COUNT(*) FROM network_edges WHERE run_id=? AND graph_type='event_affinity'",
                (run["run_id"],),
            ).fetchone()[0],
        }
        return {
            "run_id": run["run_id"],
            "nodes": int(run["node_count"]),
            "edges": int(run["edge_count"]),
            "edges_by_graph_type": counts,
            "metadata": json.loads(run["metadata_json"]),
        }
    finally:
        conn.close()


def run_shadow_build(manifest_path: Path, output_dir: Path, *, min_nodes: int, repeats: int) -> dict[str, Any]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    models = manifest.get("models")
    if not isinstance(models, list) or not models:
        raise ShadowBuildError("manifest must contain a non-empty models array")
    model_ids = [str(item.get("model_id", "")).strip() for item in models]
    safe_ids = all(value and value.replace("-", "").replace("_", "").isalnum() for value in model_ids)
    if not safe_ids or len(set(model_ids)) != len(model_ids):
        raise ShadowBuildError("each model needs a unique safe model_id (letters, digits, _ or -)")

    output_dir = output_dir.expanduser().resolve()
    output_targets = validate_output_targets(models, output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    peak_before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else None
    results = []
    baseline_signature = None
    for model, output_path in zip(models, output_targets, strict=True):
        model_id = str(model["model_id"])
        before = input_fingerprints(model)
        started = time.perf_counter()
        build = build_network_snapshot(
            phase4_graph_path=str(Path(model["phase4_graph_path"]).resolve()),
            feature_store_path=str(Path(model["feature_store_path"]).resolve()),
            phase5_report_path=str(Path(model["phase5_report_path"]).resolve()),
            output_db_path=str(output_path),
            classification_store_path=model.get("classification_store_path"),
            classification_run_id=model.get("classification_run_id"),
            event_affinity_db_path=model.get("event_affinity_db_path"),
            dataset_benchmark_path=model.get("dataset_benchmark_path"),
            run_id=f"phase8-shadow-{model_id}",
        )
        build_ms = (time.perf_counter() - started) * 1000
        after = input_fingerprints(model)
        unchanged = before == after
        if not unchanged:
            raise ShadowBuildError(f"protected input changed during shadow build for {model_id}")

        stats = _snapshot_stats(output_path)
        sample = None
        conn = readonly_connection(output_path)
        try:
            row = conn.execute(
                "SELECT investor_key FROM network_nodes WHERE run_id=? "
                "AND graph_type='co_investment_overlap' ORDER BY investor_key LIMIT 1",
                (stats["run_id"],),
            ).fetchone()
            sample = row["investor_key"] if row else None
        finally:
            conn.close()
        api_metrics = _api_probe(output_path, sample, repeats)
        metadata = stats["metadata"]
        signature = {
            "nodes": stats["nodes"],
            "edges": stats["edges"],
            "edge_counts": stats["edges_by_graph_type"],
            "data_quality_status": metadata.get("data_quality_status", "unknown"),
            "warnings": metadata.get("data_quality_warnings", []),
            "output_sha256": sha256_file(output_path),
        }
        if baseline_signature is None:
            baseline_signature = signature
        results.append({
            "model_id": model_id,
            "build_status": build.get("status"),
            "build_time_ms": round(build_ms, 3),
            "input_fingerprints_before": before,
            "input_fingerprints_after": after,
            "protected_inputs_unchanged": unchanged,
            "output_sha256": signature["output_sha256"],
            "output_bytes": output_path.stat().st_size,
            "snapshot": stats,
            "api": api_metrics,
            "comparison_to_first_model": {
                "node_delta": stats["nodes"] - baseline_signature["nodes"],
                "edge_delta": stats["edges"] - baseline_signature["edges"],
                "same_output_digest": signature["output_sha256"] == baseline_signature["output_sha256"],
            },
        })

    peak_after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss if resource else None
    peak_rss = None if peak_after is None else {
        "raw_peak_before": peak_before,
        "raw_peak_after": peak_after,
        "unit": "KiB on Linux; bytes on macOS",
    }
    blockers = []
    for result in results:
        if result["snapshot"]["nodes"] < min_nodes:
            blockers.append(f"{result['model_id']}: node count below required {min_nodes}")
        if result["snapshot"]["metadata"].get("data_quality_status") != "ok":
            blockers.append(f"{result['model_id']}: data quality status is not ok")
        if not result["protected_inputs_unchanged"]:
            blockers.append(f"{result['model_id']}: protected input mutation detected")
    return {
        "phase": 8,
        "mode": "shadow_build",
        "production_activation": False,
        "merge_or_deployment_performed": False,
        "release_gate": "blocked" if blockers else "eligible_for_human_review",
        "blockers": blockers,
        "peak_rss": peak_rss,
        "models": results,
        "notes": [
            "All model outputs are isolated under the supplied output directory.",
            "Input file SHA-256 values are checked before and after each build.",
            "API latency is measured in-process; a separate deployed load test is required for network/TLS latency.",
            "The 147-workbook fixture is not a substitute for the real Phase 2 Source/Sidecar databases.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an isolated Phase 8 Investor Network shadow build")
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--min-nodes", type=int, default=1000)
    parser.add_argument("--api-repeats", type=int, default=10)
    args = parser.parse_args()
    if args.min_nodes < 1 or args.api_repeats < 1:
        parser.error("--min-nodes and --api-repeats must be positive")
    report = run_shadow_build(args.manifest, args.output_dir, min_nodes=args.min_nodes, repeats=args.api_repeats)
    target = (args.report or (args.output_dir / "phase8-shadow-report.json")).expanduser().resolve()
    protected = {str(args.manifest.expanduser().resolve())}
    for model in json.loads(args.manifest.read_text(encoding="utf-8")).get("models", []):
        protected.update(input_fingerprints(model))
    if str(target) in protected:
        raise ShadowBuildError("Phase 8 report path must be separate from the manifest and all protected inputs")
    if target.exists():
        raise ShadowBuildError(f"Phase 8 report already exists; choose a fresh path: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["release_gate"] == "blocked":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
