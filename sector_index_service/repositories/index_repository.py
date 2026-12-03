import sqlite3
from contextlib import contextmanager
from pathlib import Path
SCHEMA="""
CREATE TABLE IF NOT EXISTS index_definitions(index_id TEXT PRIMARY KEY,group_code TEXT NOT NULL,variant TEXT NOT NULL,base_value REAL NOT NULL,base_date TEXT,rebalance_frequency TEXT NOT NULL,methodology_version TEXT NOT NULL,active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS index_daily_values(index_id TEXT NOT NULL,date TEXT NOT NULL,value REAL NOT NULL,daily_return REAL,divisor REAL,aggregate_market_value REAL,constituent_count INTEGER NOT NULL,quality_status TEXT NOT NULL,PRIMARY KEY(index_id,date),FOREIGN KEY(index_id) REFERENCES index_definitions(index_id));
CREATE TABLE IF NOT EXISTS calculation_runs(run_id TEXT PRIMARY KEY,started_at TEXT NOT NULL,completed_at TEXT,status TEXT NOT NULL,range_start TEXT,range_end TEXT,input_fingerprint TEXT,error_summary TEXT);
"""
class IndexRepository:
 def __init__(self,path,*,initialize=True,readonly=False):
  self.path=str(path);self.readonly=readonly
  if initialize:
   Path(self.path).parent.mkdir(parents=True,exist_ok=True)
   with self.connect() as c:c.executescript(SCHEMA)
 @contextmanager
 def connect(self):
  if self.readonly:
   uri=Path(self.path).resolve().as_uri()+"?mode=ro";c=sqlite3.connect(uri,uri=True,timeout=10);c.execute("PRAGMA query_only=ON")
  else:c=sqlite3.connect(self.path,timeout=10)
  c.row_factory=sqlite3.Row;c.execute("PRAGMA foreign_keys=ON");c.execute("PRAGMA busy_timeout=10000")
  try:
   yield c
   if not self.readonly:c.commit()
  except Exception:
   if not self.readonly:c.rollback()
   raise
  finally:c.close()
 def save_definition(self,d):
  if self.readonly:raise PermissionError("index repository is read-only")
  with self.connect() as c:c.execute("""INSERT INTO index_definitions VALUES(?,?,?,?,?,?,?,1) ON CONFLICT(index_id) DO UPDATE SET group_code=excluded.group_code,variant=excluded.variant,base_value=excluded.base_value,base_date=excluded.base_date,rebalance_frequency=excluded.rebalance_frequency,methodology_version=excluded.methodology_version,active=1""",(d.index_id,d.group_code,d.variant.value,d.base_value,d.base_date,d.rebalance_frequency,d.methodology_version))
 def save_values(self,values):
  if self.readonly:raise PermissionError("index repository is read-only")
  rows=[(v.index_id,v.date,v.value,v.daily_return,v.divisor,v.aggregate_market_value,v.constituent_count,v.quality_status) for v in values]
  if not rows:return 0
  with self.connect() as c:c.executemany("""INSERT INTO index_daily_values VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(index_id,date) DO UPDATE SET value=excluded.value,daily_return=excluded.daily_return,divisor=excluded.divisor,aggregate_market_value=excluded.aggregate_market_value,constituent_count=excluded.constituent_count,quality_status=excluded.quality_status""",rows)
  return len(rows)
 def history(self,index_id,start_date=None,end_date=None):
  clauses=["index_id=?"];args=[index_id]
  if start_date:clauses.append("date>=?");args.append(start_date)
  if end_date:clauses.append("date<=?");args.append(end_date)
  with self.connect() as c:return [dict(r) for r in c.execute("SELECT * FROM index_daily_values WHERE "+" AND ".join(clauses)+" ORDER BY date",args)]
 def definitions(self,group_code=None):
  sql="SELECT * FROM index_definitions WHERE active=1";args=[]
  if group_code:sql+=" AND group_code=?";args.append(group_code)
  with self.connect() as c:return [dict(r) for r in c.execute(sql+" ORDER BY group_code,variant",args)]
 def start_run(self,run_id,started_at,start=None,end=None,fingerprint=None):
  if self.readonly:raise PermissionError("index repository is read-only")
  with self.connect() as c:c.execute("INSERT INTO calculation_runs(run_id,started_at,status,range_start,range_end,input_fingerprint) VALUES(?,?,'running',?,?,?)",(run_id,started_at,start,end,fingerprint))
 def finish_run(self,run_id,completed_at,status,error=None):
  if self.readonly:raise PermissionError("index repository is read-only")
  if status not in {"success","failed"}:raise ValueError("invalid run status")
  with self.connect() as c:c.execute("UPDATE calculation_runs SET completed_at=?,status=?,error_summary=? WHERE run_id=?",(completed_at,status,error,run_id))
