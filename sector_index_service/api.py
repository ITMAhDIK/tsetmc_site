import os
from fastapi import FastAPI,HTTPException,Query
from .repositories.index_repository import IndexRepository
from .repositories.constituent_repository import ConstituentRepository
DB_PATH=os.getenv("SECTOR_INDEX_DB_PATH","/var/lib/tloomberg/sector-index/sector_index.sqlite")
app=FastAPI(title="Tloomberg Sector Index Service",version="1.0.0",description="Independent sector price and total-return indices.")
def _repos():
 try:return IndexRepository(DB_PATH,initialize=False,readonly=True),ConstituentRepository(DB_PATH,initialize=False,readonly=True)
 except (OSError,ValueError):raise HTTPException(503,"Sector index storage unavailable") from None
@app.get("/healthz")
def healthz():return {"status":"ok","service":"sector-index"}
@app.get("/readyz")
def readyz():
 try:
  repo,_=_repos();repo.definitions();return {"status":"ready","service":"sector-index"}
 except Exception:raise HTTPException(503,"Sector index repository unavailable") from None
@app.get("/api/v1/sector-indices")
def list_indices(group_code:str|None=None):
 repo,_=_repos()
 try:return {"indices":repo.definitions(group_code)}
 except Exception:raise HTTPException(503,"Sector index repository unavailable") from None
@app.get("/api/v1/sector-indices/{index_id}/history")
def index_history(index_id:str,start_date:str|None=None,end_date:str|None=None,limit:int=Query(5000,ge=1,le=20000)):
 repo,_=_repos()
 try:rows=repo.history(index_id,start_date,end_date)
 except Exception:raise HTTPException(503,"Sector index repository unavailable") from None
 if not rows:raise HTTPException(404,"Index history not found")
 return {"index_id":index_id,"history":rows[-limit:]}
@app.get("/api/v1/sector-indices/{index_id}/constituents")
def index_constituents(index_id:str,as_of:str|None=None):
 _,repo=_repos();group=index_id.split(":",1)[0] if ":" in index_id else index_id
 try:return {"index_id":index_id,"constituents":[c.__dict__ for c in repo.list(group,as_of)]}
 except Exception:raise HTTPException(503,"Sector index repository unavailable") from None
