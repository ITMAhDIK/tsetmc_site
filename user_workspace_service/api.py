"""Private Pro Workspace API. Market facts remain owned by Market services."""
from __future__ import annotations
import json,os
from contextlib import asynccontextmanager
from uuid import UUID
from urllib.parse import urlsplit
from fastapi import Depends,FastAPI,HTTPException,Query,Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel,Field
from user_workspace_service.db import get_conn,lifespan_pool
from user_workspace_service.identity import bearer,current_user,require_pro

class WatchlistBody(BaseModel):
    name:str=Field(min_length=1,max_length=80)
    description:str|None=Field(default=None,max_length=240)
class SymbolBody(BaseModel):
    instrument_key:str=Field(min_length=1,max_length=180)
    symbol:str=Field(min_length=1,max_length=80)
    note:str|None=Field(default=None,max_length=500)
class FollowBody(BaseModel):
    entity_type:str=Field(pattern="^(investor|company)$")
    display_name:str=Field(min_length=1,max_length=240)
    id_scheme:str|None=Field(default=None,max_length=32)
    shareholder_id:str|None=Field(default=None,max_length=180)
    instrument_key:str|None=Field(default=None,max_length=180)
    note:str|None=Field(default=None,max_length=500)
class AlertBody(BaseModel):
    scope:str=Field(pattern="^(watchlist|entity|global)$")
    scope_id:UUID|None=None
    event_type:str=Field(min_length=2,max_length=48)
    threshold:dict=Field(default_factory=dict)
    comparison_window:str=Field(default="latest",max_length=24)
    cooldown_seconds:int=Field(default=3600,ge=60,le=2592000)
    channels:list[str]=Field(default_factory=lambda:["in_app"],min_length=1,max_length=3)
    is_enabled:bool=True

APP_ENV=os.getenv("APP_ENV","development").strip().lower()
TRUSTED_HOSTS=[x.strip() for x in os.getenv("WORKSPACE_TRUSTED_HOSTS","").split(",") if x.strip()]
ALLOWED_ORIGINS=[x.strip().rstrip("/") for x in os.getenv("WORKSPACE_ALLOWED_ORIGINS","").split(",") if x.strip()]

def validate_config():
    if APP_ENV not in {"prod","production"}: return
    if not TRUSTED_HOSTS or "*" in TRUSTED_HOSTS or not ALLOWED_ORIGINS:
        raise RuntimeError("Workspace trusted hosts and allowed origins are required")
    for origin in ALLOWED_ORIGINS:
        p=urlsplit(origin)
        if p.scheme!="https" or not p.netloc or p.path or p.query or p.fragment or p.username or p.password:
            raise RuntimeError("Workspace allowed origins must be HTTPS origins")
    for key in ("IDENTITY_SERVICE_TOKEN","COMMERCE_SERVICE_TOKEN","NOTIFICATION_INGEST_TOKEN"):
        if len(os.getenv(key,"").strip())<32: raise RuntimeError(f"{key} must be at least 32 characters")

@asynccontextmanager
async def lifespan(app):
    validate_config()
    async with lifespan_pool(app): yield
app=FastAPI(title="Tloomberg Pro Workspace",version="1.0.0",lifespan=lifespan)
if TRUSTED_HOSTS: app.add_middleware(TrustedHostMiddleware,allowed_hosts=TRUSTED_HOSTS)
if ALLOWED_ORIGINS:
    app.add_middleware(CORSMiddleware,allow_origins=ALLOWED_ORIGINS,allow_credentials=True,
                       allow_methods=["GET","POST","PATCH","DELETE","OPTIONS"],
                       allow_headers=["Authorization","Content-Type"],max_age=600)

def _principal(request:Request,credentials=Depends(bearer)):
    return require_pro(current_user(request,credentials))

def _csrf(request:Request):
    if request.cookies.get("tloomberg_session") and request.method.upper() not in {"GET","HEAD","OPTIONS"}:
        origin=request.headers.get("origin","").rstrip("/")
        own=f"{request.url.scheme}://{request.url.netloc}"
        if not origin or (origin!=own and origin not in ALLOWED_ORIGINS):
            raise HTTPException(403,detail="request origin is not allowed")

def _audit(conn,user_id,action,kind,object_id=None,metadata=None):
    conn.execute("INSERT INTO workspace_audit_log(user_id,action,object_type,object_id,metadata) VALUES(%s,%s,%s,%s,%s::jsonb)",
                 (user_id,action,kind,str(object_id) if object_id else None,json.dumps(metadata or {},separators=(",",":"))))

def _stable_key(body:FollowBody)->str:
    if body.entity_type=="investor":
        if not body.id_scheme or not body.shareholder_id or body.instrument_key:
            raise HTTPException(422,detail="شناسهٔ سرمایه‌گذار باید شامل id_scheme و shareholder_id باشد.")
        return f"investor:{body.id_scheme.strip()}:{body.shareholder_id.strip()}"
    if not body.instrument_key or body.id_scheme or body.shareholder_id:
        raise HTTPException(422,detail="شرکت باید با شناسهٔ پایدار نماد معرفی شود.")
    return f"company:{body.instrument_key.strip()}"

def _validate_scope(conn,user_id,scope,scope_id):
    if scope=="global":
        if scope_id is not None: raise HTTPException(422,detail="global alert must not have scope_id")
        return
    table="workspace_watchlists" if scope=="watchlist" else "workspace_entities"
    if scope_id is None:
        raise HTTPException(422,detail="scope_id is required")
    row=conn.execute(f"SELECT id FROM {table} WHERE id=%s AND user_id=%s",(scope_id,user_id)).fetchone()
    if not row: raise HTTPException(404,detail="alert scope not found")

@app.get("/health")
def health(): return {"status":"ok","service":"user-workspace"}

@app.get("/ready")
def ready(conn=Depends(get_conn)):
    required=("workspace_watchlists","workspace_watchlist_symbols","workspace_entities","workspace_alert_rules",
              "workspace_alert_events","workspace_entity_snapshots","workspace_preferences","workspace_audit_log")
    missing=conn.execute("SELECT name FROM unnest(%s::text[]) name WHERE to_regclass('public.'||name) IS NULL",
                         (list(required),)).fetchall()
    if missing: raise HTTPException(503,detail="Workspace schema is not ready")
    return {"status":"ready","service":"user-workspace"}

@app.get("/api/v1/workspace/summary")
def summary(request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    uid=user["id"]
    lists=conn.execute("SELECT count(*)::int AS n FROM workspace_watchlists WHERE user_id=%s",(uid,)).fetchone()["n"]
    symbols=conn.execute("SELECT count(*)::int AS n FROM workspace_watchlist_symbols WHERE user_id=%s",(uid,)).fetchone()["n"]
    entities=conn.execute("SELECT entity_type,count(*)::int AS n FROM workspace_entities WHERE user_id=%s GROUP BY entity_type",(uid,)).fetchall()
    return {"watchlists":lists,"watchlist_symbols":symbols,"followed_entities":{r["entity_type"]:r["n"] for r in entities}}

@app.get("/api/v1/workspace/watchlists")
def watchlists(request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    rows=conn.execute("SELECT id,name,description,sort_order,is_default,created_at,updated_at FROM workspace_watchlists WHERE user_id=%s ORDER BY sort_order,created_at,id",
                      (user["id"],)).fetchall()
    return {"watchlists":rows}

@app.post("/api/v1/workspace/watchlists",status_code=201)
def create_watchlist(body:WatchlistBody,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    _csrf(request)
    row=conn.execute("INSERT INTO workspace_watchlists(user_id,name,description) VALUES(%s,%s,%s) RETURNING id,name,description,sort_order,is_default,created_at",
                     (user["id"],body.name.strip(),body.description)).fetchone()
    _audit(conn,user["id"],"watchlist.create","watchlist",row["id"])
    return {"watchlist":row}

@app.get("/api/v1/workspace/watchlists/{list_id}")
def watchlist_detail(list_id:UUID,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    row=conn.execute("SELECT id,name,description,sort_order,is_default FROM workspace_watchlists WHERE id=%s AND user_id=%s",
                     (list_id,user["id"])).fetchone()
    if not row: raise HTTPException(404,detail="watchlist not found")
    items=conn.execute("SELECT id,instrument_key,symbol_snapshot,note,tags,position,created_at FROM workspace_watchlist_symbols WHERE list_id=%s AND user_id=%s ORDER BY position,created_at",
                       (list_id,user["id"])).fetchall()
    return {"watchlist":row,"items":items}

@app.delete("/api/v1/workspace/watchlists/{list_id}")
def delete_watchlist(list_id:UUID,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    _csrf(request)
    row=conn.execute("DELETE FROM workspace_watchlists WHERE id=%s AND user_id=%s RETURNING id",(list_id,user["id"])).fetchone()
    if not row: raise HTTPException(404,detail="watchlist not found")
    _audit(conn,user["id"],"watchlist.delete","watchlist",list_id)
    return {"deleted":True}

@app.post("/api/v1/workspace/watchlists/{list_id}/symbols",status_code=201)
def add_symbol(list_id:UUID,body:SymbolBody,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    _csrf(request)
    owner=conn.execute("SELECT id FROM workspace_watchlists WHERE id=%s AND user_id=%s",(list_id,user["id"])).fetchone()
    if not owner: raise HTTPException(404,detail="watchlist not found")
    row=conn.execute("INSERT INTO workspace_watchlist_symbols(user_id,list_id,instrument_key,symbol_snapshot,note) VALUES(%s,%s,%s,%s,%s) ON CONFLICT(list_id,instrument_key) DO UPDATE SET symbol_snapshot=EXCLUDED.symbol_snapshot,note=COALESCE(EXCLUDED.note,workspace_watchlist_symbols.note) RETURNING id,instrument_key,symbol_snapshot,note,tags,position",
                     (user["id"],list_id,body.instrument_key.strip(),body.symbol.strip(),body.note)).fetchone()
    _audit(conn,user["id"],"watchlist.symbol.add","watchlist_symbol",row["id"])
    return {"item":row}

@app.delete("/api/v1/workspace/watchlists/{list_id}/symbols/{instrument_key}")
def remove_symbol(list_id:UUID,instrument_key:str,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    _csrf(request)
    row=conn.execute("DELETE FROM workspace_watchlist_symbols WHERE list_id=%s AND user_id=%s AND instrument_key=%s RETURNING id",
                     (list_id,user["id"],instrument_key)).fetchone()
    if not row: raise HTTPException(404,detail="watchlist symbol not found")
    _audit(conn,user["id"],"watchlist.symbol.remove","watchlist_symbol",row["id"])
    return {"deleted":True}

@app.get("/api/v1/workspace/entities")
def entities(request:Request,entity_type:str|None=Query(default=None,pattern="^(investor|company)$"),
              user=Depends(_principal),conn=Depends(get_conn)):
    rows=conn.execute("SELECT id,entity_type,id_scheme,shareholder_id,instrument_key,stable_entity_key,display_snapshot,folder,note,created_at,updated_at FROM workspace_entities WHERE user_id=%s AND (%s IS NULL OR entity_type=%s) ORDER BY updated_at DESC,id LIMIT 500",
                      (user["id"],entity_type,entity_type)).fetchall()
    return {"entities":rows}

@app.post("/api/v1/workspace/entities",status_code=201)
def follow_entity(body:FollowBody,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    _csrf(request); key=_stable_key(body)
    row=conn.execute("INSERT INTO workspace_entities(user_id,entity_type,id_scheme,shareholder_id,instrument_key,stable_entity_key,display_snapshot,note) VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(user_id,stable_entity_key) DO UPDATE SET display_snapshot=EXCLUDED.display_snapshot,note=COALESCE(EXCLUDED.note,workspace_entities.note),updated_at=now() RETURNING id,entity_type,stable_entity_key,display_snapshot,created_at",
                     (user["id"],body.entity_type,body.id_scheme,body.shareholder_id,body.instrument_key,key,body.display_name.strip(),body.note)).fetchone()
    _audit(conn,user["id"],"entity.follow","entity",row["id"],{"entity_type":body.entity_type})
    return {"entity":row}

@app.delete("/api/v1/workspace/entities/{entity_id}")
def unfollow_entity(entity_id:UUID,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    _csrf(request)
    row=conn.execute("DELETE FROM workspace_entities WHERE id=%s AND user_id=%s RETURNING id",(entity_id,user["id"])).fetchone()
    if not row: raise HTTPException(404,detail="entity not found")
    _audit(conn,user["id"],"entity.unfollow","entity",entity_id)
    return {"deleted":True}

@app.get("/api/v1/workspace/alerts")
def alerts(request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    rows=conn.execute("SELECT id,scope,scope_id,event_type,threshold,comparison_window,cooldown_seconds,channels,is_enabled,last_triggered_at,created_at FROM workspace_alert_rules WHERE user_id=%s ORDER BY created_at DESC LIMIT 200",
                      (user["id"],)).fetchall()
    return {"rules":rows}

@app.post("/api/v1/workspace/alerts",status_code=201)
def create_alert(body:AlertBody,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    _csrf(request)
    if not set(body.channels)<={"in_app","email","sms"}:
        raise HTTPException(422,detail="invalid alert channels")
    _validate_scope(conn,user["id"],body.scope,body.scope_id)
    row=conn.execute("INSERT INTO workspace_alert_rules(user_id,scope,scope_id,event_type,threshold,comparison_window,cooldown_seconds,channels,is_enabled) VALUES(%s,%s,%s,%s,%s::jsonb,%s,%s,%s,%s) RETURNING id,scope,event_type,threshold,cooldown_seconds,channels,is_enabled,created_at",
                     (user["id"],body.scope,body.scope_id,body.event_type,json.dumps(body.threshold),body.comparison_window,body.cooldown_seconds,body.channels,body.is_enabled)).fetchone()
    _audit(conn,user["id"],"alert.create","alert_rule",row["id"])
    return {"rule":row}

@app.get("/api/v1/workspace/alert-events")
def alert_events(request:Request,limit:int=Query(50,ge=1,le=200),offset:int=Query(0,ge=0,le=10000),
                 user=Depends(_principal),conn=Depends(get_conn)):
    rows=conn.execute("SELECT id,rule_id,event_key,source_event_ref,observed_at,payload,notification_ids,created_at FROM workspace_alert_events WHERE user_id=%s ORDER BY observed_at DESC,id LIMIT %s OFFSET %s",
                      (user["id"],limit,offset)).fetchall()
    return {"events":rows,"limit":limit,"offset":offset}

@app.get("/api/v1/workspace/entities/{entity_id}/dossier")
def entity_dossier(entity_id:UUID,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    entity=conn.execute("SELECT id,entity_type,id_scheme,shareholder_id,instrument_key,display_snapshot FROM workspace_entities WHERE id=%s AND user_id=%s",(entity_id,user["id"])).fetchone()
    if not entity: raise HTTPException(404,detail="entity not found")
    if entity["entity_type"]=="company":
        raise HTTPException(422,detail="Company dossier requires the market instrument detail contract.")
    base=os.getenv("PORTFOLIO_SERVICE_URL","").strip().rstrip("/")
    if not base:
        raise HTTPException(503,detail="Portfolio read service is not configured.")
    investor_id=f'{entity["id_scheme"]}:{entity["shareholder_id"]}'
    url=base+"/api/v1/portfolios/"+urllib.parse.quote(investor_id,safe=":")
    req=urllib.request.Request(url,headers={"Accept":"application/json"},method="GET")
    try:
        with urllib.request.urlopen(req,timeout=8) as response:
            raw=response.read(2*1024*1024+1)
        if len(raw)>2*1024*1024: raise ValueError("response too large")
        dossier=json.loads(raw.decode("utf-8"))
        if not isinstance(dossier,dict) or not isinstance(dossier.get("summary"),dict):
            raise ValueError("invalid portfolio response")
    except urllib.error.HTTPError as exc:
        if exc.code==404: raise HTTPException(404,detail="Investor identity not found in portfolio source.") from None
        raise HTTPException(503,detail="Portfolio source service is unavailable.") from None
    except (urllib.error.URLError,TimeoutError,OSError,UnicodeError,ValueError,json.JSONDecodeError):
        raise HTTPException(503,detail="Portfolio source service is unavailable or returned invalid data.") from None
    return {
        "entity": entity,
        "investor": dossier.get("investor"),
        "identity_evidence": dossier.get("identity_evidence"),
        "summary": dossier["summary"],
        "confirmed_positions": dossier.get("confirmed_positions",[]),
        "probable_positions": dossier.get("probable_positions",[]),
        "uncertain_candidates": dossier.get("uncertain_candidates",[]),
        "history_series": dossier.get("history_series",[]),
        "sector_affinity": dossier.get("sector_affinity"),
        "historical_summary": dossier.get("historical_summary"),
        "historical_symbols": dossier.get("historical_symbols",[]),
        "semantics": {
            "value_basis":"observed disclosure snapshots; not personal brokerage NAV",
            "confirmed":"positions under the requested canonical source identity",
            "probable":"positions supported by inferred/linked identity evidence; separate from confirmed",
            "transactions":"disclosure changes are not proof of exchange executions",
            "overlap":"summing multiple tracked investors may double-count the same securities"
        }
    }


@app.get("/api/v1/workspace/entities/{entity_id}/dossier")
def entity_dossier(entity_id:UUID,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    entity=conn.execute("SELECT id,entity_type,id_scheme,shareholder_id,instrument_key,display_snapshot FROM workspace_entities WHERE id=%s AND user_id=%s",(entity_id,user["id"])).fetchone()
    if not entity: raise HTTPException(404,detail="entity not found")
    if entity["entity_type"]=="company":
        raise HTTPException(422,detail="Company dossier requires the market instrument detail contract.")
    base=os.getenv("PORTFOLIO_SERVICE_URL","").strip().rstrip("/")
    if not base:
        raise HTTPException(503,detail="Portfolio read service is not configured.")
    investor_id=f'{entity["id_scheme"]}:{entity["shareholder_id"]}'
    url=base+"/api/v1/portfolios/"+urllib.parse.quote(investor_id,safe=":")
    req=urllib.request.Request(url,headers={"Accept":"application/json"},method="GET")
    try:
        with urllib.request.urlopen(req,timeout=8) as response:
            raw=response.read(2*1024*1024+1)
        if len(raw)>2*1024*1024: raise ValueError("response too large")
        dossier=json.loads(raw.decode("utf-8"))
        if not isinstance(dossier,dict) or not isinstance(dossier.get("summary"),dict):
            raise ValueError("invalid portfolio response")
    except urllib.error.HTTPError as exc:
        if exc.code==404: raise HTTPException(404,detail="Investor identity not found in portfolio source.") from None
        raise HTTPException(503,detail="Portfolio source service is unavailable.") from None
    except (urllib.error.URLError,TimeoutError,OSError,UnicodeError,ValueError,json.JSONDecodeError):
        raise HTTPException(503,detail="Portfolio source service is unavailable or returned invalid data.") from None
    return {
        "entity": entity,
        "investor": dossier.get("investor"),
        "identity_evidence": dossier.get("identity_evidence"),
        "summary": dossier["summary"],
        "confirmed_positions": dossier.get("confirmed_positions",[]),
        "probable_positions": dossier.get("probable_positions",[]),
        "uncertain_candidates": dossier.get("uncertain_candidates",[]),
        "history_series": dossier.get("history_series",[]),
        "sector_affinity": dossier.get("sector_affinity"),
        "historical_summary": dossier.get("historical_summary"),
        "historical_symbols": dossier.get("historical_symbols",[]),
        "semantics": {
            "value_basis":"observed disclosure snapshots; not personal brokerage NAV",
            "confirmed":"positions under the requested canonical source identity",
            "probable":"positions supported by inferred/linked identity evidence; separate from confirmed",
            "transactions":"disclosure changes are not proof of exchange executions",
            "overlap":"summing multiple tracked investors may double-count the same securities"
        }
    }

@app.get("/api/v1/workspace/entities/{entity_id}/history")
def entity_history(entity_id:UUID,request:Request,user=Depends(_principal),conn=Depends(get_conn)):
    entity=conn.execute("SELECT id FROM workspace_entities WHERE id=%s AND user_id=%s",(entity_id,user["id"])).fetchone()
    if not entity: raise HTTPException(404,detail="entity not found")
    rows=conn.execute("SELECT as_of_date,observed_value_rial,valued_position_count,unvalued_position_count,value_coverage_ratio,concentration_top5,sector_exposure,data_quality FROM workspace_entity_snapshots WHERE entity_id=%s AND user_id=%s ORDER BY as_of_date DESC LIMIT 500",
                      (entity_id,user["id"])).fetchall()
    return {"snapshots":rows}
