"""Independent read-only Investor Network API."""
from __future__ import annotations
import sqlite3
import json
from urllib.parse import urlsplit
from fastapi import FastAPI,HTTPException,Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from .identity_resolver import STABLE_SCHEMES
from .repository import NetworkRepositoryError,active_run,readonly_connection
from .runtime import Settings,health_payload,readiness_payload

settings=Settings.from_env()
app=FastAPI(title="Tloomberg Investor Network Service",version="1.0.0",
 description="Versioned investor graph read model. Co-investment and event-affinity scores remain separate.")
if settings.trusted_hosts:
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=list(settings.trusted_hosts))
if settings.allowed_origins:
    for origin in settings.allowed_origins:
        parsed=urlsplit(origin)
        if parsed.scheme!="https" or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
            raise RuntimeError("Investor Network origins must be HTTPS origins")
    app.add_middleware(CORSMiddleware,allow_origins=list(settings.allowed_origins),
        allow_credentials=False,allow_methods=["GET","OPTIONS"],allow_headers=["Accept"],max_age=600)

def _connection():
    conn=None
    try:
        conn=readonly_connection(settings.database_path)
        active_run(conn)
        return conn
    except (OSError,sqlite3.Error,NetworkRepositoryError):
        if conn is not None:
            conn.close()
        raise HTTPException(status_code=503,detail="Investor Network database is unavailable or invalid") from None

def _graph_type(value:str)->str:
    if value not in {"co_investment_overlap","event_affinity"}:
        raise HTTPException(status_code=422,detail="unsupported graph_type")
    return value

def _investor_key(value:str)->str:
    if ":" not in value:
        raise HTTPException(status_code=422,detail="investor_id must use scheme:id form")
    scheme,raw=value.split(":",1)
    if scheme not in STABLE_SCHEMES or not raw.isdigit() or int(raw)<=0:
        raise HTTPException(status_code=422,detail="only stable share_id/holder_id identifiers are accepted")
    return f"{scheme}:{int(raw)}"

def _node(row):
    return {"investor_key":row["investor_key"],"id_scheme":row["id_scheme"],
        "shareholder_id":int(row["shareholder_id"]),"display_name":row["display_name"],
        "shareholder_type":row["shareholder_type"],"capital_tier_code":row["capital_tier_code"],
        "capital_tier_label_fa":row["capital_tier_label_fa"],
        "capital_reference_value_rial":row["capital_reference_value_rial"],
        "capital_percentile_rank":row["capital_percentile_rank"],
        "capital_classification_reason":row["capital_classification_reason"],
        "observed_company_count":int(row["observed_company_count"]),
        "observed_date_count":int(row["observed_date_count"]),
        "identity_confidence_mean":float(row["identity_confidence_mean"]),
        "community_id":row["community_id"]}

def _edge(row):
    return {"graph_type":row["graph_type"],"investor_a":row["investor_a"],"investor_b":row["investor_b"],
        "score":float(row["score"]),"score_semantics":row["score_semantics"],
        "confidence":float(row["confidence"]),"identity_confidence":float(row["identity_confidence"]),
        "common_company_count":int(row["common_company_count"]),
        "shared_observation_dates":int(row["shared_observation_dates"]),
        "overlap_start_date":row["overlap_start_date"],"overlap_end_date":row["overlap_end_date"],
        "evidence":json.loads(row["evidence_json"])}

@app.get("/healthz")
def healthz():
    return health_payload()

@app.get("/readyz")
def readyz():
    try:
        return readiness_payload(settings.database_path)
    except (OSError,sqlite3.Error,NetworkRepositoryError):
        raise HTTPException(status_code=503,detail="Investor Network database is unavailable or invalid") from None

@app.get("/api/v1/network/graph")
def graph(graph_type:str=Query(default="co_investment_overlap"),
          min_score:float=Query(default=0.0,ge=0.0,le=100.0),
          limit:int=Query(default=5000,ge=1,le=20000)):
    kind=_graph_type(graph_type)
    conn=_connection()
    try:
        run=active_run(conn)
        edges=conn.execute("""SELECT * FROM network_edges
            WHERE run_id=? AND graph_type=? AND score>=?
            ORDER BY score DESC,investor_a,investor_b LIMIT ?""",
            (run["run_id"],kind,min_score,limit)).fetchall()
        nodes=conn.execute("""SELECT * FROM network_nodes
            WHERE run_id=? AND graph_type=? ORDER BY investor_key LIMIT 20000""",
            (run["run_id"],kind)).fetchall()
        return {"run_id":run["run_id"],"graph_type":kind,
            "score_semantics":"co-investment evidence-strength index; not a probability"
                if kind=="co_investment_overlap" else "event co-movement evidence index; not a probability",
            "metadata":json.loads(run["metadata_json"]),"nodes":[_node(r) for r in nodes],
            "edges":[_edge(r) for r in edges],"truncated":len(edges)==limit}
    finally:
        conn.close()

@app.get("/api/v1/network/investors/{investor_id}")
def investor(investor_id:str,graph_type:str=Query(default="co_investment_overlap")):
    kind=_graph_type(graph_type)
    key=_investor_key(investor_id)
    conn=_connection()
    try:
        run=active_run(conn)
        row=conn.execute("""SELECT * FROM network_nodes
            WHERE run_id=? AND graph_type=? AND investor_key=?""",(run["run_id"],kind,key)).fetchone()
        if row is None:
            raise HTTPException(status_code=404,detail="investor not found in selected network")
        return {"run_id":run["run_id"],"graph_type":kind,"investor":_node(row)}
    finally:
        conn.close()

@app.get("/api/v1/network/investors/{investor_id}/connections")
def connections(investor_id:str,graph_type:str=Query(default="co_investment_overlap"),
                min_score:float=Query(default=0.0,ge=0.0,le=100.0),
                limit:int=Query(default=100,ge=1,le=1000)):
    kind=_graph_type(graph_type)
    key=_investor_key(investor_id)
    conn=_connection()
    try:
        run=active_run(conn)
        node=conn.execute("""SELECT * FROM network_nodes
            WHERE run_id=? AND graph_type=? AND investor_key=?""",(run["run_id"],kind,key)).fetchone()
        if node is None:
            raise HTTPException(status_code=404,detail="investor not found in selected network")
        rows=conn.execute("""SELECT * FROM network_edges
            WHERE run_id=? AND graph_type=? AND (investor_a=? OR investor_b=?) AND score>=?
            ORDER BY score DESC,investor_a,investor_b LIMIT ?""",
            (run["run_id"],kind,key,key,min_score,limit)).fetchall()
        result=[]
        for edge in rows:
            neighbor_key=edge["investor_b"] if edge["investor_a"]==key else edge["investor_a"]
            neighbor=conn.execute("""SELECT * FROM network_nodes
                WHERE run_id=? AND graph_type=? AND investor_key=?""",
                (run["run_id"],kind,neighbor_key)).fetchone()
            result.append({"investor":_node(neighbor),"connection":_edge(edge)})
        return {"run_id":run["run_id"],"graph_type":kind,"investor":_node(node),"connections":result}
    finally:
        conn.close()

@app.get("/api/v1/network/tiers")
def tiers(graph_type:str=Query(default="co_investment_overlap"),
          include_investors:bool=False,limit:int=Query(default=500,ge=1,le=5000)):
    kind=_graph_type(graph_type)
    conn=_connection()
    try:
        run=active_run(conn)
        rows=conn.execute("""SELECT capital_tier_code,capital_tier_label_fa,COUNT(*) AS n
            FROM network_nodes WHERE run_id=? AND graph_type=?
            GROUP BY capital_tier_code,capital_tier_label_fa ORDER BY capital_tier_code""",
            (run["run_id"],kind)).fetchall()
        result={"run_id":run["run_id"],"graph_type":kind,
            "tiers":[{"tier_code":r["capital_tier_code"],"label_fa":r["capital_tier_label_fa"],
                      "investor_count":int(r["n"])} for r in rows]}
        if include_investors:
            people=conn.execute("""SELECT * FROM network_nodes WHERE run_id=? AND graph_type=?
                ORDER BY capital_tier_code,investor_key LIMIT ?""",
                (run["run_id"],kind,limit)).fetchall()
            result["investors"]=[_node(r) for r in people]
        return result
    finally:
        conn.close()

@app.get("/api/v1/network/communities")
def communities(graph_type:str=Query(default="co_investment_overlap"),
                min_members:int=Query(default=1,ge=1,le=10000),
                limit:int=Query(default=500,ge=1,le=5000)):
    kind=_graph_type(graph_type)
    conn=_connection()
    try:
        run=active_run(conn)
        rows=conn.execute("""SELECT * FROM network_communities
            WHERE run_id=? AND graph_type=? AND member_count>=?
            ORDER BY member_count DESC,edge_count DESC,community_id LIMIT ?""",
            (run["run_id"],kind,min_members,limit)).fetchall()
        return {"run_id":run["run_id"],"graph_type":kind,
            "method":"deterministic connected components; not social groups",
            "communities":[{"community_id":r["community_id"],"member_count":int(r["member_count"]),
                "edge_count":int(r["edge_count"]),"members":json.loads(r["members_json"])} for r in rows]}
    finally:
        conn.close()
