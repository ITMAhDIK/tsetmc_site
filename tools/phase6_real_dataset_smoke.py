"""Run Phase 4 and Phase 6 end-to-end on real workbook observations.

This isolated CI adapter materializes a disposable Phase-2-contract fixture from
positive observed share_id rows. Shares=1 is an existence sentinel only; this
is not a Source/Sidecar replacement and is never used in production.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from dataclasses import replace
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from affinity_lab.ingest import iter_observations  # noqa: E402
from affinity_lab.analyze import build_family_map, load_classification  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from investor_network_service import api  # noqa: E402
from investor_network_service.graph_builder import build_network_snapshot  # noqa: E402
from investor_network_service.repository import readonly_connection  # noqa: E402
from investor_relationship_service.overlap_repository import rebuild_co_investment_database  # noqa: E402
from investor_relationship_service.overlap_engine import build_co_investment_relationships  # noqa: E402
from investor_relationship_service.phase5_validation import run_synthetic_validation  # noqa: E402
from tools.phase8_shadow_build import run_shadow_build  # noqa: E402


def _numeric_id(value: object) -> int | None:
    raw = str(value or "").strip().replace(",", "")
    if not raw:
        return None
    try:
        number = Decimal(raw)
    except InvalidOperation:
        return None
    if not number.is_finite() or number <= 0 or number != number.to_integral_value():
        return None
    return int(number)


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def _load_rows(dataset_root: Path) -> tuple[list[dict], dict[str, str], dict[str, int], int]:
    workbooks = sorted(
        path for path in dataset_root.glob("*.xlsx")
        if path.name != "instrument_classification.xlsx" and not path.name.startswith("~$")
    )
    if len(workbooks) < 140:
        raise RuntimeError(f"expected the 147 instrument workbooks, found {len(workbooks)}")

    deduplicated: dict[tuple[str, str, str], dict] = {}
    rejected = {"non_share_id": 0, "non_numeric_id": 0, "untrusted_status": 0}
    for observation in iter_observations(workbooks, allowed_id_schemes={"share_id"}):
        if observation["id_scheme"] != "share_id":
            rejected["non_share_id"] += 1
            continue
        raw_status = str(observation.get("identity_status") or "").strip().lower()
        if raw_status == "inferred_exact_match":
            identity_status, confidence = "inferred_exact_match", 0.85
        elif raw_status in {"source_id", "stable_source_share_id", "verified_same_source_row"}:
            identity_status = "stable_source_share_id" if raw_status == "source_id" else raw_status
            confidence = 1.0 if observation["confidence"] == "high" else 0.85
        else:
            rejected["untrusted_status"] += 1
            continue
        shareholder_id = _numeric_id(observation["investor_id"])
        if shareholder_id is None:
            rejected["non_numeric_id"] += 1
            continue
        investor_key = f"share_id:{shareholder_id}"
        instrument = str(observation["instrument_id"] or "").strip()
        if not instrument:
            continue
        observed_on = observation["observed_on"].isoformat()
        natural_key = (investor_key, instrument, observed_on)
        row = {
            "investor_key": investor_key, "id_scheme": "share_id",
            "shareholder_id": shareholder_id, "as_of_date": observed_on,
            "ins_code": instrument,
            # Positive-share existence sentinel. No quantity/value inference is made.
            "shares": 1.0, "identity_status": identity_status,
            "identity_confidence": confidence,
            "shares_change_status": "test_dataset_change_direction_unavailable",
            "source_row_id": f"{observation['source']}|{instrument}|{investor_key}|{observed_on}",
            "source_id_scheme": "share_id", "sector_code": None,
            "sector_name": None, "symbol": Path(observation["source"]).stem,
        }
        previous = deduplicated.get(natural_key)
        if previous is None or confidence > previous["identity_confidence"]:
            deduplicated[natural_key] = row

    rows = list(deduplicated.values())
    if not rows:
        raise RuntimeError("no eligible numeric share_id observations found in the workbook collection")
    instruments = {row["ins_code"]: row["symbol"] for row in rows}
    return rows, instruments, rejected, len(workbooks)


def _create_disposable_inputs(
    source_path: Path, feature_path: Path, rows: list[dict], instruments: dict[str, str]
) -> str:
    source_path.unlink(missing_ok=True)
    feature_path.unlink(missing_ok=True)
    source = sqlite3.connect(source_path)
    try:
        source.executescript("""
            CREATE TABLE equity_universe(
                ins_code TEXT PRIMARY KEY, symbol TEXT NOT NULL, market TEXT NOT NULL,
                kind TEXT NOT NULL, decision TEXT NOT NULL
            );
        """)
        source.executemany(
            "INSERT INTO equity_universe VALUES(?,?,?,?,?)",
            [(code, symbol, "TSE", "ordinary_equity", "eligible")
             for code, symbol in sorted(instruments.items())],
        )
        source.commit()
    finally:
        source.close()

    stat = source_path.stat()
    fingerprint = f"{stat.st_size}:{int(stat.st_mtime)}"
    feature = sqlite3.connect(feature_path)
    try:
        feature.executescript("""
            CREATE TABLE feature_runs(
                run_id TEXT PRIMARY KEY, feature_set_id TEXT NOT NULL,
                feature_set_version TEXT NOT NULL, status TEXT NOT NULL,
                completed_at TEXT NOT NULL, source_fingerprint TEXT NOT NULL
            );
            CREATE TABLE position_observations(
                run_id TEXT NOT NULL, investor_key TEXT NOT NULL, id_scheme TEXT NOT NULL,
                shareholder_id INTEGER NOT NULL, as_of_date TEXT NOT NULL, ins_code TEXT NOT NULL,
                shares REAL NOT NULL, identity_status TEXT NOT NULL, identity_confidence REAL NOT NULL,
                shares_change_status TEXT NOT NULL, source_row_id TEXT,
                source_id_scheme TEXT NOT NULL, sector_code TEXT, sector_name TEXT
            );
        """)
        feature.execute(
            "INSERT INTO feature_runs VALUES(?,?,?,?,?,?)",
            ("phase6-real-workbook-run", "investor_profile", "1.0.0",
             "completed", "2026-12-03T00:00:00+00:00", fingerprint),
        )
        feature.executemany(
            """INSERT INTO position_observations(
                run_id,investor_key,id_scheme,shareholder_id,as_of_date,ins_code,shares,
                identity_status,identity_confidence,shares_change_status,source_row_id,
                source_id_scheme,sector_code,sector_name
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [(
                "phase6-real-workbook-run", row["investor_key"], row["id_scheme"],
                row["shareholder_id"], row["as_of_date"], row["ins_code"], row["shares"],
                row["identity_status"], row["identity_confidence"], row["shares_change_status"],
                row["source_row_id"], row["source_id_scheme"], row["sector_code"], row["sector_name"],
            ) for row in rows],
        )
        feature.commit()
    finally:
        feature.close()
    return fingerprint


def _real_data_sensitivity(
    dataset_root: Path, rows: list[dict], instruments: dict[str, str],
    as_of_date: str, phase4_graph_path: Path,
) -> dict:
    classification = load_classification(dataset_root)
    instrument_codes = set(instruments)
    symbol_family, family_members = build_family_map(instrument_codes, classification)
    family_memberships = {}
    for code in instrument_codes:
        family_id = symbol_family.get(code, code)
        members = family_members.get(family_id, [code])
        if len(members) > 1:
            family_memberships[code] = [(family_id, None, None)]

    eligible = {
        code: {"market": "TSE", "kind": "ordinary_equity", "decision": "eligible"}
        for code in instrument_codes
    }
    heuristic_edges, _, heuristic_metrics = build_co_investment_relationships(
        rows, eligible_instruments=eligible, family_memberships=family_memberships,
        as_of_date=as_of_date, min_common_companies=2, min_shared_dates=2,
    )
    direct_rows = [row for row in rows if row["identity_status"] != "inferred_exact_match"]
    direct_edges, _, direct_metrics = build_co_investment_relationships(
        direct_rows, eligible_instruments=eligible, as_of_date=as_of_date,
        min_common_companies=2, min_shared_dates=2,
    )

    conn = sqlite3.connect(phase4_graph_path.resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        edge_rows = conn.execute("""
            SELECT score,identity_confidence,verified_or_direct_identity_evidence_count,
                   inferred_identity_evidence_count
            FROM co_investment_edges
        """).fetchall()
    finally:
        conn.close()
    scores = sorted(float(row["score"]) for row in edge_rows)
    direct_supported = sum(int(row["verified_or_direct_identity_evidence_count"]) > 0
                           for row in edge_rows)
    inferred_only = sum(
        int(row["verified_or_direct_identity_evidence_count"]) == 0
        and int(row["inferred_identity_evidence_count"]) > 0
        for row in edge_rows
    )
    benchmark_path = dataset_root / "instrument_classification.xlsx"
    return {
        "heuristic_family_screen": {
            "method": "same symbol-root / ISIN / exact-title grouping used by the independent affinity analyzer",
            "instrument_count": len(instrument_codes),
            "heuristic_family_count": len(family_members),
            "instruments_in_multi_symbol_families": sum(
                len(members) for members in family_members.values() if len(members) > 1
            ),
            "classification_symbol_coverage": len(instrument_codes & set(classification)),
            "family_groups_are_manually_verified": False,
            "phase4_relationships_after_test_only_heuristic_family_collapse": len(heuristic_edges),
            "phase4_sensitivity_metrics": heuristic_metrics,
        },
        "direct_identity_sensitivity": {
            "direct_only_observation_count": len(direct_rows),
            "direct_only_relationship_count_without_family_collapse": len(direct_edges),
            "direct_only_metrics": direct_metrics,
        },
        "baseline_phase4_edge_identity_support": {
            "edge_count": len(edge_rows),
            "edges_with_any_direct_identity_evidence": direct_supported,
            "inferred_only_edges": inferred_only,
            "mean_identity_confidence": (
                sum(float(row["identity_confidence"]) for row in edge_rows) / len(edge_rows)
                if edge_rows else 0.0
            ),
            "score_p50": scores[len(scores) // 2] if scores else 0.0,
            "score_p90": scores[min(len(scores) - 1, int(0.9 * len(scores)))] if scores else 0.0,
        },
        "classification_workbook_present": benchmark_path.is_file(),
        "warning": (
            "Heuristic family grouping is a sensitivity screen only. It is not approval "
            "for docs/data/instrument_families.json and must not be used to auto-merge issuers."
        ),
    }


def run(dataset_root: Path, benchmark_report: Path, output_dir: Path) -> dict:
    dataset_root = dataset_root.resolve()
    benchmark_report = benchmark_report.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    rows, instruments, rejected, workbook_count = _load_rows(dataset_root)
    source = output_dir / "test_source.sqlite"
    feature = output_dir / "test_feature_store.sqlite"
    phase4 = output_dir / "test_phase4_graph.sqlite"
    phase5 = output_dir / "test_phase5_report.json"
    network = output_dir / "test_investor_network.sqlite"
    fingerprint = _create_disposable_inputs(source, feature, rows, instruments)
    protected = (source, feature, benchmark_report)
    input_hashes = {str(path): _digest(path) for path in protected}

    dates = sorted({row["as_of_date"] for row in rows})
    window_days = max(1, (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days + 1)
    phase4_result = rebuild_co_investment_database(
        feature_store_path=str(feature), source_db_path=str(source),
        output_db_path=str(phase4), site_dir=str(ROOT),
        family_registry_path=str(ROOT / "docs" / "data" / "instrument_families.json"),
        as_of_date=dates[-1], window_days=window_days,
        min_common_companies=2, min_shared_dates=2,
    )
    phase5_report = run_synthetic_validation(seed=20261203, repetitions=20)
    phase5.write_text(json.dumps(phase5_report, ensure_ascii=False, indent=2), encoding="utf-8")
    protected = (source, feature, benchmark_report, phase5)
    input_hashes = {str(path): _digest(path) for path in protected}
    phase4_hash = _digest(phase4)
    sensitivity = _real_data_sensitivity(dataset_root, rows, instruments, dates[-1], phase4)
    benchmark_payload = json.loads(benchmark_report.read_text(encoding="utf-8"))
    sensitivity["heuristic_family_screen"]["benchmark_report_family_count"] = int(
        benchmark_payload["distinct_instrument_family_count"]
    )
    sensitivity["heuristic_family_screen"]["matches_benchmark_family_count"] = (
        sensitivity["heuristic_family_screen"]["heuristic_family_count"]
        == sensitivity["heuristic_family_screen"]["benchmark_report_family_count"]
    )
    if not sensitivity["heuristic_family_screen"]["matches_benchmark_family_count"]:
        raise RuntimeError(
            "test-only heuristic family grouping differs from the independent dataset analyzer"
        )
    network_hash_before_api = None
    network_result = build_network_snapshot(
        phase4_graph_path=str(phase4), feature_store_path=str(feature),
        phase5_report_path=str(phase5), dataset_benchmark_path=str(benchmark_report),
        output_db_path=str(network), run_id="phase6-real-workbook-dataset",
    )

    network_hash_before_api = _digest(network)
    api.settings = replace(api.settings, database_path=str(network))
    client = TestClient(api.app)
    health, ready = client.get("/healthz"), client.get("/readyz")
    if health.status_code != 200 or ready.status_code != 200:
        raise RuntimeError(f"Investor Network health/readiness failed: {health.status_code}/{ready.status_code}")
    ready_payload = ready.json()
    if ready_payload.get("data_quality_status") != "warning":
        raise RuntimeError("real-data readiness must surface the unresolved family/corporate-action quality warnings")
    graph_response = client.get("/api/v1/network/graph?limit=20000")
    tiers_response = client.get("/api/v1/network/tiers")
    communities_response = client.get("/api/v1/network/communities?min_members=1")
    if any(response.status_code != 200 for response in (graph_response, tiers_response, communities_response)):
        raise RuntimeError("Investor Network graph, tiers or communities API failed")
    graph = graph_response.json()
    identity_support = graph["metadata"]["phase4_graph"]["edge_identity_support"]
    if identity_support["inferred_only_edges"] > identity_support["edge_count"] / 2:
        if not any("inferred-only identity evidence" in warning
                   for warning in graph["metadata"]["data_quality_warnings"]):
            raise RuntimeError("Phase 6 did not surface the inferred-only identity warning")
    if not graph["nodes"]:
        raise RuntimeError("real workbook dataset produced no stable investor nodes in Phase 6")
    first_key = graph["nodes"][0]["investor_key"]
    if client.get(f"/api/v1/network/investors/{first_key}").status_code != 200:
        raise RuntimeError("real-data investor detail endpoint failed")
    if client.get(f"/api/v1/network/investors/{first_key}/connections").status_code != 200:
        raise RuntimeError("real-data investor connections endpoint failed")
    if graph["graph_type"] != "co_investment_overlap":
        raise RuntimeError("Phase 6 default graph type is not the Phase 4 co-investment graph")

    # Phase 8 shadow replay against the 147 real-workbook observations. The
    # runner writes a second service DB in an isolated directory and must
    # block release while the real-data warnings remain unresolved.
    shadow_manifest = output_dir / "phase8-shadow-manifest.json"
    shadow_manifest.write_text(json.dumps({
        "models": [{
            "model_id": "real-147-phase4-v1",
            "phase4_graph_path": str(phase4),
            "feature_store_path": str(feature),
            "phase5_report_path": str(phase5),
            "dataset_benchmark_path": str(benchmark_report),
        }]
    }), encoding="utf-8")
    phase8_shadow = run_shadow_build(
        shadow_manifest, output_dir / "phase8-shadow", min_nodes=500, repeats=5
    )
    if phase8_shadow["release_gate"] != "blocked":
        raise RuntimeError("Phase 8 must block release while real-workbook quality warnings remain")
    if not all(item["protected_inputs_unchanged"] for item in phase8_shadow["models"]):
        raise RuntimeError("Phase 8 shadow build changed a protected real-workbook input")

    conn = readonly_connection(network)
    try:
        run_row = conn.execute(
            "SELECT metadata_json FROM network_runs WHERE run_id=?",
            ("phase6-real-workbook-dataset",),
        ).fetchone()
        metadata = json.loads(run_row["metadata_json"])
    finally:
        conn.close()
    benchmark = metadata["test_dataset_benchmark"]
    if benchmark["legal_name_candidates_promoted_to_identity"] is not False:
        raise RuntimeError("real-data legal-name candidates were incorrectly promoted to identity")
    if metadata["capital_tier_affects_edges"] is not False:
        raise RuntimeError("capital tiers must remain metadata only")

    after_hashes = {str(path): _digest(path) for path in protected}
    if input_hashes != after_hashes or phase4_hash != _digest(phase4):
        raise RuntimeError("Phase 6 mutated a protected input or the Phase 4 source graph")
    network_hash_after_api = _digest(network)
    if network_hash_before_api != network_hash_after_api:
        raise RuntimeError("read-only Investor Network API changed its service-owned database")
    result = {
        "status": "completed", "source_workbook_count": workbook_count,
        "eligible_observation_count": len(rows),
        "distinct_share_id_investors": len({row["investor_key"] for row in rows}),
        "distinct_instruments": len(instruments), "rejected_rows": rejected,
        "source_fingerprint": fingerprint, "phase4": phase4_result,
        "phase4_real_data_sensitivity": sensitivity,
        "phase5": phase5_report["aggregate"],
        "phase6": {
            "run_id": network_result["run_id"], "nodes": len(graph["nodes"]),
            "edges": len(graph["edges"]),
            "communities": len(communities_response.json()["communities"]),
            "api_health": health.json(), "api_readiness": ready.json(),
            "tier_groups": tiers_response.json()["tiers"],
            "benchmark_semantics": benchmark["source_semantics"],
            "data_quality_status": graph["metadata"]["data_quality_status"],
            "data_quality_warnings": graph["metadata"]["data_quality_warnings"],
            "phase4_family_registry_status": graph["metadata"]["phase4_graph"]["instrument_family_registry_status"],
            "phase4_approved_family_groups": graph["metadata"]["phase4_graph"]["instrument_family_groups"],
            "phase4_edge_identity_support": graph["metadata"]["phase4_graph"]["edge_identity_support"],
            "corporate_action_metadata": graph["metadata"]["phase4_graph"]["corporate_action_metadata"],
            "legal_name_candidates_promoted_to_identity": False,
            "capital_tier_affects_edges": False,
        },
        "phase8": phase8_shadow,
        "protected_inputs_unchanged": True,
        "service_database_sha256_after_api_reads": network_hash_after_api,
        "limitations": [
            "The 147-workbook collection is not a Phase 2 Source/Sidecar database.",
            "A disposable Phase-2-contract fixture was materialized from observed positive share_id rows.",
            "shares=1 is an existence sentinel only; no price, market value or ownership quantity is inferred.",
            "Workbook instruments are marked eligible TSE ordinary equities only inside this isolated test fixture.",
            "This validates Phase 4 repository + Phase 6 service/API compatibility on real workbook observations, not production Phase 2 price/Sidecar construction.",
            "No real-world edge accuracy or calibrated probability is inferred from this unlabelled dataset.",
        ],
    }
    (output_dir / "phase6_real_dataset_smoke.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Exercise Phase 4/6 on real workbook observations")
    parser.add_argument("--dataset-root", required=True)
    parser.add_argument("--benchmark-report", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    result = run(Path(args.dataset_root), Path(args.benchmark_report), Path(args.output_dir))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
