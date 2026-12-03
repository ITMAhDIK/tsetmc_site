"""Build a versioned Investor Network projection from Phase 2–5 artifacts."""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import sqlite3
import uuid
from collections import defaultdict
from datetime import datetime,timezone
from pathlib import Path
from typing import Any

from .affinity_engine import co_investment_edge,event_affinity_edge
from .capital_classifier import load_capital_tiers
from .dataset_benchmark import load_dataset_benchmark
from .feature_store import readonly_connection,validate_feature_run
from .identity_resolver import try_resolve_investor_identity
from .repository import persist_snapshot

SERVICE_VERSION="1.0.0"

class NetworkBuildError(RuntimeError):
    pass

def _metadata(conn:sqlite3.Connection)->dict[str,str]:
    try:
        return {str(r["key"]):str(r["value"]) for r in conn.execute("SELECT key,value FROM metadata")}
    except sqlite3.Error as exc:
        raise NetworkBuildError("source graph metadata table is unavailable") from exc

def _load_phase4(path:str|Path):
    conn=readonly_connection(path)
    try:
        meta=_metadata(conn)
        if meta.get("schema_version")!="1" or meta.get("graph_type")!="co_investment_overlap":
            raise NetworkBuildError("Phase 4 input is not a supported co_investment_overlap graph")
        if meta.get("graph_version")!="1.0.0" or not meta.get("built_at"):
            raise NetworkBuildError("unsupported or incomplete Phase 4 graph version")
        if str(meta.get("capital_classification_changes_relationship_score","false")).lower()!="false":
            raise NetworkBuildError("Phase 4 contract violation: capital tier must not change relationship scores")
        tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required={"investor_nodes","co_investment_edges","co_investment_evidence"}
        if not required.issubset(tables):
            raise NetworkBuildError("Phase 4 graph schema is incomplete")
        nodes=[dict(r) for r in conn.execute("SELECT * FROM investor_nodes ORDER BY investor_key")]
        edges=[dict(r) for r in conn.execute("SELECT * FROM co_investment_edges ORDER BY investor_a,investor_b")]
        evidence:dict[tuple[str,str],list[dict]]=defaultdict(list)
        for row in conn.execute("SELECT * FROM co_investment_evidence ORDER BY investor_a,investor_b,rarity_weight DESC"):
            item=dict(row)
            for field in ("instrument_codes_json","sector_codes_json","shared_dates_json","shared_observations_json"):
                try:
                    item[field.removesuffix("_json")]=json.loads(item.pop(field))
                except (TypeError,json.JSONDecodeError) as exc:
                    raise NetworkBuildError(f"invalid Phase 4 evidence JSON field: {field}") from exc
            evidence[(item["investor_a"],item["investor_b"])].append(item)
        return meta,nodes,edges,evidence
    finally:
        conn.close()

def _load_event_affinity(path:str|Path):
    conn=readonly_connection(path)
    try:
        meta=_metadata(conn)
        if meta.get("schema_version")!="1" or not meta.get("built_at"):
            raise NetworkBuildError("legacy event-affinity graph is incomplete")
        tables={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"investor_nodes","relationship_edges"}.issubset(tables):
            raise NetworkBuildError("legacy event-affinity graph schema is incomplete")
        nodes=[dict(r) for r in conn.execute("SELECT * FROM investor_nodes ORDER BY investor_key")]
        edges=[dict(r) for r in conn.execute("SELECT * FROM relationship_edges ORDER BY investor_a,investor_b")]
        return nodes,edges
    finally:
        conn.close()

def _community_projection(nodes:list[dict],edges:list[dict],*,min_score:float):
    """Connected components are graph partitions, never claims of social groups."""
    parent={(n["graph_type"],n["investor_key"]):(n["graph_type"],n["investor_key"]) for n in nodes}
    def find(value):
        while parent[value]!=value:
            parent[value]=parent[parent[value]]
            value=parent[value]
        return value
    for edge in edges:
        if float(edge["score"])<min_score:
            continue
        kind=edge["graph_type"]
        left,right=(kind,edge["investor_a"]),(kind,edge["investor_b"])
        if left not in parent or right not in parent:
            continue
        a,b=find(left),find(right)
        if a!=b:
            low,high=sorted((a,b))
            parent[high]=low
    groups:dict[tuple[str,str],list[str]]=defaultdict(list)
    for graph_key in sorted(parent):
        groups[find(graph_key)].append(graph_key[1])
    communities=[]
    node_community={}
    for (kind,_),members in sorted(groups.items()):
        members=sorted(members)
        digest=hashlib.sha256((kind+"|"+"|".join(members)).encode()).hexdigest()[:16]
        community_id=f"component:{digest}"
        member_set=set(members)
        edge_count=sum(edge["graph_type"]==kind and edge["investor_a"] in member_set
                       and edge["investor_b"] in member_set and float(edge["score"])>=min_score
                       for edge in edges)
        communities.append({"graph_type":kind,"community_id":community_id,
                            "member_count":len(members),"edge_count":edge_count,"members":members})
        for key in members:
            node_community[(kind,key)]=community_id
    for node in nodes:
        node["community_id"]=node_community[(node["graph_type"],node["investor_key"])]
    return communities,nodes

def build_network_snapshot(*,phase4_graph_path:str,feature_store_path:str,output_db_path:str,
    phase5_report_path:str,classification_store_path:str|None=None,classification_run_id:str|None=None,
    event_affinity_db_path:str|None=None,dataset_benchmark_path:str|None=None,
    run_id:str|None=None,community_min_score:float=20.0)->dict[str,Any]:
    if not 0<=community_min_score<=100:
        raise ValueError("community_min_score must be between 0 and 100")
    paths=[Path(phase4_graph_path).resolve(),Path(feature_store_path).resolve()]
    if classification_store_path: paths.append(Path(classification_store_path).resolve())
    if event_affinity_db_path: paths.append(Path(event_affinity_db_path).resolve())
    output=Path(output_db_path).resolve()
    paths.append(Path(phase5_report_path).resolve())
    if dataset_benchmark_path:
        paths.append(Path(dataset_benchmark_path).resolve())
    if output in set(paths):
        raise NetworkBuildError("Investor Network output must be separate from all input stores")
    try:
        report=json.loads(Path(phase5_report_path).read_text(encoding="utf-8"))
    except (OSError,json.JSONDecodeError) as exc:
        raise NetworkBuildError(f"Phase 5 validation report cannot be read: {exc}") from exc
    aggregate=report.get("aggregate",{})
    required_metrics={"mean_false_positive_rate","mean_false_discovery_rate","mean_precision","mean_recall"}
    if report.get("schema_version") != 1 or not report.get("validation_id") or not required_metrics.issubset(aggregate):
        raise NetworkBuildError("Phase 5 report is missing its versioned statistical-control metrics")
    for metric in required_metrics:
        try:
            value=float(aggregate[metric])
        except (TypeError,ValueError,OverflowError) as exc:
            raise NetworkBuildError(f"Phase 5 metric {metric} is invalid") from exc
        if not math.isfinite(value) or not 0.0<=value<=1.0:
            raise NetworkBuildError(f"Phase 5 metric {metric} must be finite and in [0,1]")
    if int(report.get("repetitions",0))<1:
        raise NetworkBuildError("Phase 5 report must contain at least one experiment repetition")
    graph_meta,source_nodes,source_edges,evidence=_load_phase4(phase4_graph_path)
    feature_meta=validate_feature_run(feature_store_path,expected_run_id=graph_meta["feature_run_id"],
                                      expected_source_fingerprint=graph_meta["source_fingerprint"])
    tiers={}
    tier_meta={}
    if classification_store_path:
        tiers,tier_meta=load_capital_tiers(classification_store_path,run_id=classification_run_id,
            expected_feature_run_id=graph_meta["feature_run_id"],
            expected_source_fingerprint=graph_meta["source_fingerprint"])
        graph_join=json.loads(graph_meta.get("capital_classification_join","{}"))
        if graph_join.get("capital_classification_run_id") and graph_join["capital_classification_run_id"]!=tier_meta["capital_classification_run_id"]:
            raise NetworkBuildError("Phase 3 classification run differs from the Phase 4 tier join")
    dataset_meta=load_dataset_benchmark(dataset_benchmark_path) if dataset_benchmark_path else None

    nodes=[]
    node_keys=set()
    for raw in source_nodes:
        identity=try_resolve_investor_identity(raw)
        if identity is None:
            continue
        key=identity["investor_key"]
        node_keys.add(key)
        tier={
            "capital_tier_code":raw.get("capital_tier_code","unknown"),
            "capital_tier_label_fa":raw.get("capital_tier_label_fa","نامشخص"),
            "capital_reference_value_rial":raw.get("capital_reference_value_rial"),
            "capital_percentile_rank":raw.get("capital_percentile_rank"),
            "capital_classification_reason":raw.get("capital_classification_reason")}
        tier.update(tiers.get(key,{}))
        nodes.append({"graph_type":"co_investment_overlap",**identity,
            "display_name":raw.get("display_name"),"shareholder_type":raw.get("shareholder_type"),
            **tier,"observed_company_count":int(raw.get("observed_company_count",0)),
            "observed_date_count":int(raw.get("observed_date_count",0)),
            "identity_confidence_mean":float(raw.get("identity_confidence_mean",0.0))})
    if not nodes:
        raise NetworkBuildError("Phase 4 graph has no accepted stable-identity investor nodes")
    edges=[]
    for raw in source_edges:
        if raw["investor_a"] not in node_keys or raw["investor_b"] not in node_keys:
            continue
        edge=co_investment_edge(raw)
        edge["evidence"]=evidence.get((edge["investor_a"],edge["investor_b"]),[])
        edges.append(edge)
    if event_affinity_db_path:
        legacy_nodes,legacy_edges=_load_event_affinity(event_affinity_db_path)
        legacy_keys=set()
        for raw in legacy_nodes:
            identity=try_resolve_investor_identity(raw)
            if identity is None: continue
            key=identity["investor_key"]
            legacy_keys.add(key)
            nodes.append({"graph_type":"event_affinity",**identity,
                "display_name":raw.get("display_name"),"shareholder_type":raw.get("shareholder_type"),
                "capital_tier_code":"unknown","capital_tier_label_fa":"نامشخص",
                "observed_company_count":int(raw.get("event_count",0)),
                "observed_date_count":int(raw.get("event_count",0)),"identity_confidence_mean":0.0})
        for raw in legacy_edges:
            if raw["investor_a"] not in legacy_keys or raw["investor_b"] not in legacy_keys: continue
            edge=event_affinity_edge(raw)
            edge["evidence"]=[]
            edges.append(edge)
    communities,nodes=_community_projection(nodes,edges,min_score=community_min_score)
    now=datetime.now(timezone.utc).isoformat()
    effective_run_id=run_id or str(uuid.uuid4())
    family_group_count=int(graph_meta.get("instrument_family_groups") or 0)
    family_registry_status=str(graph_meta.get("instrument_family_registry_status") or "unknown")
    corporate_action_meta=graph_meta.get("corporate_action_metadata")
    co_investment_edges=[edge for edge in edges if edge["graph_type"] == "co_investment_overlap"]
    edge_direct_supported_count=sum(
        int(edge.get("verified_or_direct_identity_evidence_count") or 0) > 0
        for edge in co_investment_edges
    )
    edge_inferred_only_count=sum(
        int(edge.get("verified_or_direct_identity_evidence_count") or 0) == 0
        and int(edge.get("inferred_identity_evidence_count") or 0) > 0
        for edge in co_investment_edges
    )
    edge_inferred_only_share=edge_inferred_only_count / len(co_investment_edges) if co_investment_edges else 0.0
    edge_identity_support={
        "edge_count":len(co_investment_edges),
        "edges_with_direct_identity_evidence":edge_direct_supported_count,
        "inferred_only_edges":edge_inferred_only_count,
        "inferred_only_edge_share":edge_inferred_only_share,
    }
    quality_warnings=[]
    if edge_inferred_only_share > 0.5:
        quality_warnings.append(
            "More than half of Phase 4 edges have inferred-only identity evidence; review identity provenance before treating edges as reliable."
        )
    if family_group_count == 0:
        quality_warnings.append(
            "No manually verified equivalent-share-line families are active; symbol variants may remain separate company witnesses."
        )
    if not isinstance(corporate_action_meta, dict) or corporate_action_meta.get("status") != "loaded":
        quality_warnings.append(
            "Corporate-action coverage is unavailable or unverified; inspect the Phase 4 corporate_action_metadata before interpreting affected edges."
        )
    if dataset_meta:
        quality_warnings.append(
            "The 147-workbook benchmark is unlabelled instrument-to-instrument research, not ground truth for investor-to-investor edges."
        )
    metadata={
        "service":"investor-network","service_version":SERVICE_VERSION,
        "graph_types":sorted({n["graph_type"] for n in nodes}),
        "phase0_baseline":"investor-network-baseline-v1",
        "phase1_data_contract":"stable-canonical-identities;unknown-is-not-zero",
        "phase2_feature_run":feature_meta,
        "phase3_classification":tier_meta or {"status":"embedded_in_phase4_graph",
            "capital_classification_changes_edge_scores":False},
        "phase4_graph":{"graph_type":graph_meta["graph_type"],"graph_version":graph_meta["graph_version"],
            "built_at":graph_meta["built_at"],
            "instrument_family_registry_status":family_registry_status,
            "instrument_family_groups":family_group_count,
            "corporate_action_metadata":corporate_action_meta,
            "edge_identity_support":edge_identity_support},
        "phase5_validation":{"validation_id":report["validation_id"],"repetitions":int(report["repetitions"]),
            "aggregate":{key:aggregate[key] for key in sorted(required_metrics)},
            "interpretation":"synthetic-control diagnostics; not calibrated probabilities or real-world accuracy"},
        "test_dataset_benchmark":dataset_meta,
        "data_quality_status":"warning" if quality_warnings else "ok",
        "data_quality_status":"warning" if quality_warnings else "ok",
        "data_quality_warnings":quality_warnings,
        "community_method":"deterministic connected components over edges >= configured threshold; not social groups",
        "score_semantics":{"co_investment_overlap":"co-investment evidence-strength index; not a probability",
            "event_affinity":"event co-movement evidence index; not a probability"},
        "capital_tier_affects_edges":False,"community_min_score":community_min_score}
    run={"run_id":effective_run_id,"service_version":SERVICE_VERSION,"created_at":now,
        "source_graph_type":graph_meta["graph_type"],"source_graph_version":graph_meta["graph_version"],
        "feature_run_id":feature_meta["feature_run_id"],
        "classification_run_id":tier_meta.get("capital_classification_run_id"),
        "phase5_validation_id":report["validation_id"],"source_fingerprint":graph_meta["source_fingerprint"],
        "metadata":metadata,"protected_input_paths":[str(p) for p in paths]}
    return persist_snapshot(output,run=run,nodes=nodes,edges=edges,communities=communities)

def main()->None:
    parser=argparse.ArgumentParser(description="Build an independent Investor Network snapshot")
    parser.add_argument("--phase4-graph",required=True)
    parser.add_argument("--feature-store",required=True)
    parser.add_argument("--phase5-report",required=True)
    parser.add_argument("--output",required=True)
    parser.add_argument("--classification-store")
    parser.add_argument("--classification-run-id")
    parser.add_argument("--event-affinity-db")
    parser.add_argument("--dataset-benchmark")
    parser.add_argument("--run-id")
    parser.add_argument("--community-min-score",type=float,default=20.0)
    args=parser.parse_args()
    result=build_network_snapshot(phase4_graph_path=args.phase4_graph,feature_store_path=args.feature_store,
        phase5_report_path=args.phase5_report,output_db_path=args.output,
        classification_store_path=args.classification_store,classification_run_id=args.classification_run_id,
        event_affinity_db_path=args.event_affinity_db,dataset_benchmark_path=args.dataset_benchmark,
        run_id=args.run_id,community_min_score=args.community_min_score)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()
