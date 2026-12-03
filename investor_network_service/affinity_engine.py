"""Graph adapters; event-affinity and co-investment scores remain separate."""
from __future__ import annotations
from typing import Any, Mapping

def co_investment_edge(row: Mapping[str, Any]) -> dict[str, Any]:
    return {"graph_type":"co_investment_overlap","investor_a":str(row["investor_a"]),
        "investor_b":str(row["investor_b"]),"score":float(row["score"]),
        "score_semantics":"co-investment evidence-strength index; not a probability",
        "confidence":float(row["evidence_confidence"]),
        "identity_confidence":float(row["identity_confidence"]),
        "common_company_count":int(row["common_company_count"]),
        "shared_observation_dates":int(row["shared_observation_dates"]),
        "overlap_start_date":row["overlap_start_date"],"overlap_end_date":row["overlap_end_date"]}

def event_affinity_edge(row: Mapping[str, Any]) -> dict[str, Any]:
    """Project legacy event co-movement without blending it into co-investment."""
    return {"graph_type":"event_affinity","investor_a":str(row["investor_a"]),
        "investor_b":str(row["investor_b"]),"score":float(row["normalized_score"]),
        "score_semantics":"event co-movement evidence index; not a probability",
        "confidence":float(row["confidence_score"]),
        "identity_confidence":float(row["identity_confidence"]),
        "common_company_count":int(row["same_instrument_count"]),
        "shared_observation_dates":0,  # not measured by the legacy event-affinity schema
        "overlap_start_date":row["first_evidence_date"],"overlap_end_date":row["last_evidence_date"]}
