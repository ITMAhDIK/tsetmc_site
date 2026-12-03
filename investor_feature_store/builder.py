"""Versioned, append-only investor feature store; market databases are read-only."""
from __future__ import annotations
import argparse, hashlib, json, math, os, sqlite3, statistics, uuid
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

FEATURE_SET_ID="investor_profile"
FEATURE_SET_VERSION="1.0.0"
STORE_SCHEMA_VERSION=1
TRUSTED_XREF_STATUSES={"verified_same_source_row","inferred_exact_match"}
STABLE_ID_SCHEMES={"share_id","holder_id"}
FEATURE_DEFINITION={
 "feature_set_id":FEATURE_SET_ID,"version":FEATURE_SET_VERSION,
 "identity":{"share_id":"primary stable namespace","holder_id":"unique trusted xref required",
 "ondate_share_id":"unique trusted xref to stable identity required","inferred_exact_match_confidence":0.85,
 "verified_same_source_row_confidence":1.0,"unresolved":"audit and exclude"},
 "position_value":"shares times positive unique close on exact same instrument and date",
 "no_forward_fill":True,"company_count":"distinct ins_code, no issuer alias merge",
 "sector_count":"distinct official cSecVal","mean_median":"valid same-date priced positions only",
 "persistence":"count of distinct dates with eligible observed positions; not continuous ownership",
 "share_changes":"Sidecar consecutive_observations only; exclude action/anomaly",
 "unknowns":"missing data stays unknown, not zero","storage":"append-only runs; immutable feature version"
}
FEATURE_DEFINITION_JSON=json.dumps(FEATURE_DEFINITION,ensure_ascii=False,sort_keys=True,separators=(",",":"))
FEATURE_DEFINITION_HASH=hashlib.sha256(FEATURE_DEFINITION_JSON.encode()).hexdigest()

class FeatureStoreContractError(RuntimeError):
    """Source/Sidecar contract cannot safely satisfy the feature definitions."""

def _utc_now():
    return datetime.now(timezone.utc).isoformat()

def _readonly_uri(path):
    resolved=Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"Database not found: {resolved}")
    return resolved.as_uri()+"?mode=ro"

def _tables(conn,schema):
    return {str(r[0]) for r in conn.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type='table'")}

def _columns(conn,schema,table):
    return {str(r[1]) for r in conn.execute(f'PRAGMA {schema}.table_info("{table}")')}

def _parse_date(value):
    if value is None: return None
    raw=str(value).strip().replace("/","-")
    if len(raw)==8 and raw.isdigit(): raw=f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    try: return date.fromisoformat(raw[:10])
    except (TypeError,ValueError): return None

def _number(value):
    if value is None or isinstance(value,bool): return None
    try: result=float(value)
    except (TypeError,ValueError,OverflowError): return None
    return result if math.isfinite(result) else None

def _flag(value):
    if value is None: return False
    if isinstance(value,bool): return value
    if isinstance(value,(int,float)): return value!=0
    return str(value).strip().lower() not in {"","0","false","no","none","null","[]","{}","nan"}

def _load_sector_registry(path):
    if not path: return {}
    target=Path(path).expanduser()
    if not target.is_file(): return {}
    try: payload=json.loads(target.read_text(encoding="utf-8"))
    except (OSError,json.JSONDecodeError) as exc: raise FeatureStoreContractError(f"invalid sector registry: {exc}") from exc
    instruments=payload.get("instruments",{})
    if not isinstance(instruments,dict): raise FeatureStoreContractError("sector registry instruments must be an object")
    result={}
    for key,item in instruments.items():
        if not isinstance(item,dict): continue
        code=str(item.get("ins_code") or key).strip()
        if code:
            result[code]={"sector_code":str(item.get("cSecVal") or "").strip() or None,
                          "sector_name":str(item.get("lSecVal") or "").strip() or None}
    return result

def _open_market_stores(source_path,sidecar_path):
    if Path(source_path).resolve()==Path(sidecar_path).resolve():
        raise FeatureStoreContractError("source and Sidecar must be separate databases")
    conn=sqlite3.connect(_readonly_uri(sidecar_path),uri=True,timeout=60)
    conn.row_factory=sqlite3.Row
    try:
        conn.execute("ATTACH DATABASE ? AS source",(_readonly_uri(source_path),))
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA busy_timeout=60000")
        missing={"sidecar":sorted({"site_meta","site_holder_history"}-_tables(conn,"main")),
                 "source":sorted({"shareholder_holdings","shareholder_id_xref","trading_days"}-_tables(conn,"source"))}
        if missing["sidecar"] or missing["source"]:
            raise FeatureStoreContractError(f"required source schema is missing: {missing}")
        hcols=_columns(conn,"source","shareholder_holdings")
        xcols=_columns(conn,"source","shareholder_id_xref")
        scols=_columns(conn,"main","site_holder_history")
        required_h={"ins_code","date","id_scheme","shareholder_id","shares"}
        required_x={"ins_code","source_scheme","source_id","canonical_scheme","canonical_id","status"}
        required_s={"ins_code","date","id_scheme","shareholder_id","shares_change","change_type",
                    "change_calculation_status","corporate_action","anomaly_flags","data_available"}
        for label,missing_cols in (("shareholder_holdings",required_h-hcols),
                                   ("shareholder_id_xref",required_x-xcols),
                                   ("site_holder_history",required_s-scols)):
            if missing_cols: raise FeatureStoreContractError(f"{label} columns missing: {sorted(missing_cols)}")
        marker=conn.execute("SELECT value FROM site_meta WHERE key='last_refresh'").fetchone()
        if not marker or not marker["value"]: raise FeatureStoreContractError("Sidecar has no completed last_refresh marker")
        return conn
    except Exception:
        conn.close()
        raise

def _create_store_schema(conn):
    version=int(conn.execute("PRAGMA user_version").fetchone()[0])
    if version not in (0,STORE_SCHEMA_VERSION):
        raise FeatureStoreContractError(f"unsupported feature-store schema version {version}")
    conn.executescript("""
      PRAGMA foreign_keys=ON;
      CREATE TABLE IF NOT EXISTS feature_set_registry(
        feature_set_id TEXT NOT NULL,feature_set_version TEXT NOT NULL,definition_hash TEXT NOT NULL,
        definition_json TEXT NOT NULL,created_at TEXT NOT NULL,PRIMARY KEY(feature_set_id,feature_set_version));
      CREATE TABLE IF NOT EXISTS feature_runs(
        run_id TEXT PRIMARY KEY,feature_set_id TEXT NOT NULL,feature_set_version TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN ('building','completed','failed')),started_at TEXT NOT NULL,
        completed_at TEXT,as_of_date TEXT,source_fingerprint TEXT,sidecar_refresh_marker TEXT,
        sidecar_version TEXT,code_version TEXT,metrics_json TEXT NOT NULL DEFAULT '{}',error_text TEXT);
      CREATE INDEX IF NOT EXISTS idx_feature_runs_status_date ON feature_runs(status,as_of_date);
      CREATE TABLE IF NOT EXISTS feature_snapshots(
        run_id TEXT NOT NULL,investor_key TEXT NOT NULL,id_scheme TEXT NOT NULL,shareholder_id INTEGER NOT NULL,
        as_of_date TEXT NOT NULL,feature_set_id TEXT NOT NULL,feature_set_version TEXT NOT NULL,
        visible_assets_value REAL,value_coverage_ratio REAL NOT NULL,position_count INTEGER NOT NULL,
        priced_position_count INTEGER NOT NULL,company_count INTEGER NOT NULL,sector_count INTEGER,
        mean_position_value REAL,median_position_value REAL,observed_dates_count INTEGER NOT NULL,
        first_observed_date TEXT NOT NULL,last_observed_date TEXT NOT NULL,
        observation_span_calendar_days INTEGER NOT NULL,positions_increased_count INTEGER NOT NULL,
        positions_decreased_count INTEGER NOT NULL,shares_change_observation_count INTEGER NOT NULL,
        shares_change_coverage_ratio REAL NOT NULL,identity_confidence_mean REAL NOT NULL,
        identity_confidence_min REAL NOT NULL,sector_coverage_ratio REAL NOT NULL,feature_payload_json TEXT NOT NULL,
        PRIMARY KEY(run_id,investor_key,as_of_date),FOREIGN KEY(run_id) REFERENCES feature_runs(run_id));
      CREATE INDEX IF NOT EXISTS idx_feature_snapshots_investor_date ON feature_snapshots(investor_key,as_of_date);
      CREATE INDEX IF NOT EXISTS idx_feature_snapshots_run_date ON feature_snapshots(run_id,as_of_date);
      CREATE TABLE IF NOT EXISTS position_observations(
        run_id TEXT NOT NULL,investor_key TEXT NOT NULL,as_of_date TEXT NOT NULL,ins_code TEXT NOT NULL,
        source_row_id TEXT,source_id_scheme TEXT NOT NULL,source_shareholder_id INTEGER NOT NULL,
        shares REAL NOT NULL,close_price REAL,market_value REAL,price_status TEXT NOT NULL,
        sector_code TEXT,sector_name TEXT,identity_status TEXT NOT NULL,identity_confidence REAL NOT NULL,
        shares_change REAL,shares_change_status TEXT NOT NULL,change_type TEXT,previous_date TEXT,
        gap_trading_days INTEGER,PRIMARY KEY(run_id,investor_key,as_of_date,ins_code),
        FOREIGN KEY(run_id) REFERENCES feature_runs(run_id));
      CREATE INDEX IF NOT EXISTS idx_position_observations_investor_date ON position_observations(investor_key,as_of_date);
      CREATE INDEX IF NOT EXISTS idx_position_observations_instrument_date ON position_observations(ins_code,as_of_date);
      CREATE TABLE IF NOT EXISTS source_observation_audit(
        run_id TEXT NOT NULL,source_row_id TEXT,observation_date TEXT,ins_code TEXT,raw_id_scheme TEXT,
        raw_shareholder_id INTEGER,raw_shares REAL,investor_key TEXT,identity_status TEXT,xref_status TEXT,
        disposition TEXT NOT NULL,reason TEXT,
        PRIMARY KEY(run_id,source_row_id,ins_code,observation_date,raw_id_scheme,raw_shareholder_id),
        FOREIGN KEY(run_id) REFERENCES feature_runs(run_id));
      CREATE INDEX IF NOT EXISTS idx_source_observation_audit_run_disposition
        ON source_observation_audit(run_id,disposition);
    """)
    conn.execute(f"PRAGMA user_version={STORE_SCHEMA_VERSION}")
    old=conn.execute("SELECT definition_hash FROM feature_set_registry WHERE feature_set_id=? AND feature_set_version=?",
                     (FEATURE_SET_ID,FEATURE_SET_VERSION)).fetchone()
    if old and old["definition_hash"]!=FEATURE_DEFINITION_HASH:
        raise FeatureStoreContractError("feature-set version is immutable; increment FEATURE_SET_VERSION")
    if not old:
        conn.execute("INSERT INTO feature_set_registry VALUES(?,?,?,?,?)",
                     (FEATURE_SET_ID,FEATURE_SET_VERSION,FEATURE_DEFINITION_HASH,FEATURE_DEFINITION_JSON,_utc_now()))
    conn.commit()

def _identity(row):
    scheme=str(row["id_scheme"] or "").strip()
    try: raw_id=int(row["shareholder_id"])
    except (TypeError,ValueError,OverflowError): return None,None,0.0,"invalid_source_identity"
    if raw_id<=0: return None,None,0.0,"invalid_source_identity"
    if scheme=="share_id": return f"share_id:{raw_id}","share_id",1.0,"stable_source_share_id"
    if scheme not in {"holder_id","ondate_share_id"}: return None,None,0.0,"unsupported_identity_scheme"
    if int(row["xref_rows"] or 0)!=1 or int(row["xref_targets"] or 0)!=1:
        return None,None,0.0,"missing_or_duplicate_xref"
    status=str(row["xref_status"] or "")
    canonical_scheme=str(row["canonical_scheme"] or "")
    try: canonical_id=int(row["canonical_id"])
    except (TypeError,ValueError,OverflowError): return None,None,0.0,"invalid_canonical_identity"
    if status not in TRUSTED_XREF_STATUSES or canonical_scheme not in STABLE_ID_SCHEMES or canonical_id<=0:
        return None,None,0.0,"untrusted_or_unstable_xref"
    return f"{canonical_scheme}:{canonical_id}",canonical_scheme,(1.0 if status=="verified_same_source_row" else 0.85),status

def _price(row):
    n=int(row["price_rows"] or 0); distinct=int(row["positive_price_count"] or 0)
    if n==0: return None,"missing_same_date_price"
    if distinct==0: return None,"nonpositive_or_missing_price"
    if distinct>1: return None,"ambiguous_same_date_price"
    value=_number(row["close_price"])
    if value is None or value<=0: return None,"nonpositive_or_missing_price"
    return value,"valid_same_date_price"

def _share_change(row):
    if int(row["sidecar_rows"] or 0)!=1: return None,"sidecar_missing_or_duplicate"
    if not _flag(row["sidecar_data_available"]): return None,"sidecar_observation_unavailable"
    if _flag(row["corporate_action"]) or (row["corporate_action_ratio"] is not None and
        _number(row["corporate_action_ratio"]) not in (None,1.0)):
        return None,"corporate_action"
    if _flag(row["anomaly_flags"]): return None,"source_anomaly"
    calculation=str(row["change_calculation_status"] or "")
    if calculation!="consecutive_observations": return None,calculation or "change_not_calculated"
    direction=str(row["sidecar_change_type"] or "")
    if direction not in {"increase","decrease"}: return None,"no_directional_change"
    delta=_number(row["shares_change"])
    if delta is None: return None,"missing_shares_change"
    if (direction=="increase" and delta<=0) or (direction=="decrease" and delta>=0):
        return None,"inconsistent_change_direction"
    return delta,"eligible_consecutive_change"

def _build_query(conn,as_of_date):
    hcols=_columns(conn,"source","shareholder_holdings")
    pcols=_columns(conn,"source","trading_days")
    scols=_columns(conn,"main","site_holder_history")
    source_row_id="CAST(h.id AS TEXT)" if "id" in hcols else "CAST(h.rowid AS TEXT)"
    price_cte=("""prices AS (SELECT ins_code,date,COUNT(*) price_rows,
      COUNT(DISTINCT CASE WHEN p_closing>0 THEN p_closing END) positive_price_count,
      MIN(CASE WHEN p_closing>0 THEN p_closing END) close_price
      FROM source.trading_days GROUP BY ins_code,date),"""
      if {"ins_code","date","p_closing"}<=pcols else
      """prices AS (SELECT NULL ins_code,NULL date,0 price_rows,0 positive_price_count,NULL close_price WHERE 0),""")
    ratio_expr="MIN(corporate_action_ratio)" if "corporate_action_ratio" in scols else "NULL"
    prev_expr="MIN(previous_date)" if "previous_date" in scols else "NULL"
    gap_expr="MIN(gap_trading_days)" if "gap_trading_days" in scols else "NULL"
    sql=f"""
      WITH duplicate_keys AS (
        SELECT ins_code,date,id_scheme,shareholder_id,COUNT(*) natural_key_rows
        FROM source.shareholder_holdings GROUP BY ins_code,date,id_scheme,shareholder_id),
      xrefs AS (
        SELECT ins_code,source_scheme,source_id,COUNT(*) xref_rows,
          COUNT(DISTINCT COALESCE(canonical_scheme,'')||':'||COALESCE(CAST(canonical_id AS TEXT),'')) xref_targets,
          MIN(canonical_scheme) canonical_scheme,MIN(canonical_id) canonical_id,MIN(status) xref_status
        FROM source.shareholder_id_xref GROUP BY ins_code,source_scheme,source_id),
      {price_cte}
      sidecar_rows AS (
        SELECT ins_code,date,id_scheme,shareholder_id,COUNT(*) sidecar_rows,
          MIN(shares_change) shares_change,MIN(change_type) sidecar_change_type,
          MIN(change_calculation_status) change_calculation_status,MIN(corporate_action) corporate_action,
          {ratio_expr} corporate_action_ratio,MIN(anomaly_flags) anomaly_flags,
          MIN(data_available) sidecar_data_available,{prev_expr} previous_date,{gap_expr} gap_trading_days
        FROM site_holder_history GROUP BY ins_code,date,id_scheme,shareholder_id)
      SELECT {source_row_id} source_row_id,h.ins_code,h.date,h.id_scheme,h.shareholder_id,h.shares,
        COALESCE(d.natural_key_rows,1) natural_key_rows,COALESCE(x.xref_rows,0) xref_rows,
        COALESCE(x.xref_targets,0) xref_targets,x.canonical_scheme,x.canonical_id,x.xref_status,
        COALESCE(p.price_rows,0) price_rows,COALESCE(p.positive_price_count,0) positive_price_count,p.close_price,
        COALESCE(s.sidecar_rows,0) sidecar_rows,s.shares_change,s.sidecar_change_type,s.change_calculation_status,
        s.corporate_action,s.corporate_action_ratio,s.anomaly_flags,s.sidecar_data_available,
        s.previous_date,s.gap_trading_days
      FROM source.shareholder_holdings h
      LEFT JOIN duplicate_keys d ON d.ins_code=h.ins_code AND d.date=h.date
        AND d.id_scheme=h.id_scheme AND d.shareholder_id=h.shareholder_id
      LEFT JOIN xrefs x ON x.ins_code=h.ins_code AND x.source_scheme=h.id_scheme AND x.source_id=h.shareholder_id
      LEFT JOIN prices p ON p.ins_code=h.ins_code AND p.date=h.date
      LEFT JOIN sidecar_rows s ON s.ins_code=h.ins_code AND s.date=h.date
        AND s.id_scheme=h.id_scheme AND s.shareholder_id=h.shareholder_id
      WHERE (? IS NULL OR h.date<=?)
      ORDER BY h.date,h.ins_code,h.id_scheme,h.shareholder_id,source_row_id
    """
    return sql,(as_of_date,as_of_date)

def build_feature_store(*,source_db_path,sidecar_path,output_db_path,sector_registry_path=None,
                        as_of_date=None,code_version="unversioned"):
    """Append a reproducible feature run; never mutate source or Sidecar."""
    source=Path(source_db_path).expanduser().resolve()
    sidecar=Path(sidecar_path).expanduser().resolve()
    output=Path(output_db_path).expanduser().resolve()
    if output in {source,sidecar}: raise FeatureStoreContractError("output must be separate from source and Sidecar")
    cutoff=_parse_date(as_of_date) if as_of_date else None
    if as_of_date and cutoff is None: raise ValueError("as_of_date must be YYYY-MM-DD or YYYYMMDD")
    cutoff_text=cutoff.isoformat() if cutoff else None
    sectors=_load_sector_registry(sector_registry_path)
    market=_open_market_stores(str(source),str(sidecar))
    marker=market.execute("SELECT value FROM site_meta WHERE key='last_refresh'").fetchone()["value"]
    ver=market.execute("SELECT value FROM site_meta WHERE key='sidecar_version'").fetchone()
    fp=market.execute("SELECT value FROM site_meta WHERE key='db_fingerprint'").fetchone()
    sidecar_version=str(ver["value"]) if ver and ver["value"] else "unknown"
    fingerprint=str(fp["value"]) if fp and fp["value"] else f"{source.stat().st_size}:{int(source.stat().st_mtime)}"
    output.parent.mkdir(parents=True,exist_ok=True)
    store=sqlite3.connect(output,timeout=60); store.row_factory=sqlite3.Row
    store.execute("PRAGMA journal_mode=WAL"); store.execute("PRAGMA synchronous=NORMAL")
    _create_store_schema(store)
    run_id=str(uuid.uuid4())
    store.execute("""INSERT INTO feature_runs
      (run_id,feature_set_id,feature_set_version,status,started_at,as_of_date,source_fingerprint,
       sidecar_refresh_marker,sidecar_version,code_version,metrics_json)
      VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
      (run_id,FEATURE_SET_ID,FEATURE_SET_VERSION,"building",_utc_now(),cutoff_text,
       fingerprint,str(marker),sidecar_version,code_version,"{}"))
    store.commit()
    counts=Counter(); date_counts=defaultdict(int); first_seen={}
    sql,params=_build_query(market,cutoff_text); cursor=market.execute(sql,params)
    pos_sql="""INSERT INTO position_observations
      (run_id,investor_key,as_of_date,ins_code,source_row_id,source_id_scheme,source_shareholder_id,
       shares,close_price,market_value,price_status,sector_code,sector_name,identity_status,
       identity_confidence,shares_change,shares_change_status,change_type,previous_date,gap_trading_days)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""
    audit_sql="""INSERT INTO source_observation_audit
      (run_id,source_row_id,observation_date,ins_code,raw_id_scheme,raw_shareholder_id,raw_shares,
       investor_key,identity_status,xref_status,disposition,reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)"""
    snap_sql="""INSERT INTO feature_snapshots
      (run_id,investor_key,id_scheme,shareholder_id,as_of_date,feature_set_id,feature_set_version,
       visible_assets_value,value_coverage_ratio,position_count,priced_position_count,company_count,
       sector_count,mean_position_value,median_position_value,observed_dates_count,first_observed_date,
       last_observed_date,observation_span_calendar_days,positions_increased_count,positions_decreased_count,
       shares_change_observation_count,shares_change_coverage_ratio,identity_confidence_mean,
       identity_confidence_min,sector_coverage_ratio,feature_payload_json)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""

    def flush_date(date_text,rows):
        candidates=defaultdict(list); audits=[]
        for row in rows:
            counts["input_rows"]+=1
            row_id=str(row["source_row_id"]) if row["source_row_id"] is not None else None
            scheme=str(row["id_scheme"] or ""); ins=str(row["ins_code"] or "")
            raw_shares=_number(row["shares"])
            if int(row["natural_key_rows"] or 0)!=1:
                counts["duplicate_natural_key_rows"]+=1
                audits.append((run_id,row_id,date_text,ins,scheme,row["shareholder_id"],raw_shares,
                               None,None,row["xref_status"],"excluded","duplicate_natural_key")); continue
            key,canonical_scheme,confidence,identity_status=_identity(row)
            if key is None:
                counts["unresolved_identity_rows"]+=1
                audits.append((run_id,row_id,date_text,ins,scheme,row["shareholder_id"],raw_shares,
                               None,identity_status,row["xref_status"],"excluded",identity_status)); continue
            shares=_number(row["shares"])
            if shares is None or shares<=0:
                counts["invalid_shares_rows"]+=1
                audits.append((run_id,row_id,date_text,ins,scheme,row["shareholder_id"],raw_shares,
                               key,identity_status,row["xref_status"],"excluded","missing_or_nonpositive_shares")); continue
            close,price_status=_price(row); value=shares*close if close is not None else None
            if value is not None and not math.isfinite(value): value=None; price_status="invalid_market_value"
            if value is None:
                counts["unpriced_positions"]+=1
                if price_status=="ambiguous_same_date_price": counts["ambiguous_price_positions"]+=1
            delta,change_status=_share_change(row); sector=sectors.get(ins,{})
            candidates[key].append({
              "investor_key":key,"id_scheme":canonical_scheme,"shareholder_id":int(key.split(":",1)[1]),
              "ins_code":ins,"source_row_id":row_id,"source_id_scheme":scheme,
              "source_shareholder_id":int(row["shareholder_id"]),"shares":shares,"close_price":close,
              "market_value":value,"price_status":price_status,"sector_code":sector.get("sector_code"),
              "sector_name":sector.get("sector_name"),"identity_status":identity_status,
              "identity_confidence":confidence,"shares_change":delta,"shares_change_status":change_status,
              "change_type":str(row["sidecar_change_type"]) if row["sidecar_change_type"] is not None else None,
              "previous_date":str(row["previous_date"]) if row["previous_date"] is not None else None,
              "gap_trading_days":row["gap_trading_days"],"xref_status":row["xref_status"]})
        positions=[]; snapshots=[]
        for key,items in candidates.items():
            by_ins=defaultdict(list)
            for item in items: by_ins[item["ins_code"]].append(item)
            valid=[]
            for same_ins in by_ins.values():
                if len(same_ins)!=1:
                    counts["canonical_position_conflict_rows"]+=len(same_ins)
                    for item in same_ins:
                        audits.append((run_id,item["source_row_id"],date_text,item["ins_code"],
                          item["source_id_scheme"],item["source_shareholder_id"],item["shares"],key,
                          item["identity_status"],item["xref_status"],"excluded",
                          "multiple_source_identities_resolve_to_same_investor_instrument_date"))
                else: valid.append(same_ins[0])
            if not valid: continue
            valid.sort(key=lambda x:x["ins_code"])
            date_counts[key]+=1; first_seen.setdefault(key,date_text)
            values=[x["market_value"] for x in valid if x["market_value"] is not None]
            sectors_known={x["sector_code"] for x in valid if x["sector_code"]}
            n=len(valid); priced=len(values); changes=[x["shares_change"] for x in valid if x["shares_change"] is not None]
            inc=sum(x>0 for x in changes); dec=sum(x<0 for x in changes)
            ids=[x["identity_confidence"] for x in valid]
            sector_count=len(sectors_known) if sectors_known else None
            span=(date.fromisoformat(date_text)-date.fromisoformat(first_seen[key])).days
            total=sum(values) if values else None
            mean=statistics.fmean(values) if values else None
            median=statistics.median(values) if values else None
            value_cov=priced/n; change_cov=len(changes)/n
            sector_cov=sum(bool(x["sector_code"]) for x in valid)/n
            payload={"visible_assets_value":total,"value_semantics":"sum of valid same-date priced positions; may be partial",
              "value_coverage_ratio":value_cov,"position_count":n,"company_count":len({x["ins_code"] for x in valid}),
              "company_count_semantics":"distinct instrument codes; issuer variants are not merged",
              "sector_count":sector_count,"mean_position_value":mean,"median_position_value":median,
              "observed_dates_count":date_counts[key],"first_observed_date":first_seen[key],
              "last_observed_date":date_text,"observation_span_calendar_days":span,
              "positions_increased_count":inc,"positions_decreased_count":dec,
              "shares_change_observation_count":len(changes),"shares_change_coverage_ratio":change_cov,
              "identity_confidence_mean":statistics.fmean(ids),"identity_confidence_min":min(ids),
              "sector_coverage_ratio":sector_cov}
            id_scheme,raw_id=key.split(":",1)
            snapshots.append((run_id,key,id_scheme,int(raw_id),date_text,FEATURE_SET_ID,FEATURE_SET_VERSION,
              total,value_cov,n,priced,len({x["ins_code"] for x in valid}),sector_count,mean,median,
              date_counts[key],first_seen[key],date_text,span,inc,dec,len(changes),change_cov,
              statistics.fmean(ids),min(ids),sector_cov,json.dumps(payload,ensure_ascii=False,sort_keys=True)))
            for x in valid:
                positions.append((run_id,key,date_text,x["ins_code"],x["source_row_id"],x["source_id_scheme"],
                  x["source_shareholder_id"],x["shares"],x["close_price"],x["market_value"],x["price_status"],
                  x["sector_code"],x["sector_name"],x["identity_status"],x["identity_confidence"],
                  x["shares_change"],x["shares_change_status"],x["change_type"],x["previous_date"],x["gap_trading_days"]))
                audits.append((run_id,x["source_row_id"],date_text,x["ins_code"],x["source_id_scheme"],
                  x["source_shareholder_id"],x["shares"],key,x["identity_status"],x["xref_status"],"included",None))
                counts["eligible_positions"]+=1
            counts["feature_snapshots"]+=1
        store.executemany(audit_sql,audits); store.executemany(pos_sql,positions)
        store.executemany(snap_sql,snapshots); store.commit()
        counts["observation_dates_processed"]+=1

    try:
        current=None; rows=[]; last_date=None
        for row in cursor:
            parsed=_parse_date(row["date"])
            if parsed is None:
                if rows and current: flush_date(current,rows); rows=[]; current=None
                counts["input_rows"]+=1; counts["invalid_date_rows"]+=1
                store.execute(audit_sql,(run_id,str(row["source_row_id"]) if row["source_row_id"] is not None else None,
                  str(row["date"]) if row["date"] is not None else None,str(row["ins_code"] or ""),
                  str(row["id_scheme"] or ""),row["shareholder_id"],_number(row["shares"]),None,None,
                  row["xref_status"],"excluded","invalid_observation_date")); store.commit()
                continue
            if last_date and parsed<last_date: raise FeatureStoreContractError("source rows are not ordered by date")
            if current is not None and parsed.isoformat()!=current: flush_date(current,rows); rows=[]
            current=parsed.isoformat(); last_date=parsed; rows.append(row)
        if rows and current: flush_date(current,rows)
        metrics=dict(counts); metrics["investors_with_snapshots"]=len(date_counts)
        metrics["sector_registry_instruments"]=len(sectors)
        metrics["source_fingerprint"]=fingerprint; metrics["sidecar_refresh_marker"]=str(marker)
        store.execute("UPDATE feature_runs SET status='completed',completed_at=?,metrics_json=? WHERE run_id=?",
                      (_utc_now(),json.dumps(metrics,ensure_ascii=False,sort_keys=True),run_id))
        store.commit()
        return {"status":"completed","run_id":run_id,"feature_set_id":FEATURE_SET_ID,
          "feature_set_version":FEATURE_SET_VERSION,"output_database":str(output),"as_of_date":cutoff_text,
          "source_fingerprint":fingerprint,"sidecar_refresh_marker":str(marker),"metrics":metrics}
    except Exception as exc:
        store.rollback()
        store.execute("UPDATE feature_runs SET status='failed',completed_at=?,error_text=? WHERE run_id=?",
                      (_utc_now(),str(exc)[:4000],run_id)); store.commit()
        raise
    finally:
        cursor.close(); market.close(); store.close()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",required=True); parser.add_argument("--sidecar",required=True)
    parser.add_argument("--output",required=True); parser.add_argument("--sectors",default="data/instrument_sectors.json")
    parser.add_argument("--as-of-date",default=None)
    parser.add_argument("--code-version",default=os.getenv("INVESTOR_FEATURE_CODE_VERSION","unversioned"))
    args=parser.parse_args()
    try:
        result=build_feature_store(source_db_path=args.source,sidecar_path=args.sidecar,
          output_db_path=args.output,sector_registry_path=args.sectors,as_of_date=args.as_of_date,
          code_version=args.code_version)
    except Exception as exc:
        print(json.dumps({"status":"error","error":str(exc)},ensure_ascii=False,indent=2)); return 2
    print(json.dumps(result,ensure_ascii=False,indent=2)); return 0

if __name__=="__main__":
    raise SystemExit(main())
