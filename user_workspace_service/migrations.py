"""Apply workspace PostgreSQL migrations with checksum and DB identity guards."""
from __future__ import annotations
import argparse,hashlib,os
from pathlib import Path
import psycopg

ROOT=Path(__file__).resolve().parent / "schema"

def main():
 p=argparse.ArgumentParser(); p.add_argument("--apply",action="store_true"); p.add_argument("--migration-database-url",default=os.getenv("WORKSPACE_MIGRATION_DATABASE_URL","")); p.add_argument("--expected-database-name",default=os.getenv("WORKSPACE_EXPECTED_DATABASE_NAME","")); args=p.parse_args()
 if not args.migration_database_url or not args.expected_database_name: raise SystemExit("Workspace migration URL and expected database name are required")
 with psycopg.connect(args.migration_database_url,autocommit=True) as conn:
  actual=conn.execute("SELECT current_database() AS name").fetchone()[0]
  if actual!=args.expected_database_name: raise SystemExit("Connected database does not match expected Workspace database")
  conn.execute("SELECT pg_advisory_lock(hashtextextended('tloomberg-user-workspace-migrations',0))")
  conn.execute("CREATE TABLE IF NOT EXISTS workspace_schema_migrations (name TEXT PRIMARY KEY, sha256 CHAR(64) NOT NULL, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())")
  for path in sorted(ROOT.glob("*.sql")):
   content=path.read_text(encoding="utf-8"); digest=hashlib.sha256(content.encode()).hexdigest()
   old=conn.execute("SELECT sha256 FROM workspace_schema_migrations WHERE name=%s",(path.name,)).fetchone()
   if old:
    if old[0].strip()!=digest: raise SystemExit(f"Migration checksum mismatch: {path.name}")
    continue
   print(("APPLY " if args.apply else "PENDING ")+path.name)
   if args.apply:
    with conn.transaction():
     conn.execute(content)
     conn.execute("INSERT INTO workspace_schema_migrations(name,sha256) VALUES(%s,%s)",(path.name,digest))
  conn.execute("SELECT pg_advisory_unlock(hashtextextended('tloomberg-user-workspace-migrations',0))")
if __name__=="__main__": main()
