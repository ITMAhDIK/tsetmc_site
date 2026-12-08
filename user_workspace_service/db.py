"""Dedicated User Workspace PostgreSQL pool; never shares Market databases."""
from __future__ import annotations
import os
from contextlib import asynccontextmanager
import psycopg
from fastapi import HTTPException
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout
_POOL: ConnectionPool | None = None

def _bounds():
    try:
        low=int(os.getenv("WORKSPACE_DB_POOL_MIN","1")); high=int(os.getenv("WORKSPACE_DB_POOL_MAX","8")); timeout=float(os.getenv("WORKSPACE_DB_POOL_TIMEOUT_SECONDS","5"))
    except ValueError as exc: raise RuntimeError("Workspace pool settings must be numeric") from exc
    if low<1 or high<low or high>50 or not 0.1<=timeout<=60: raise RuntimeError("Invalid Workspace pool bounds")
    return low,high,timeout

@asynccontextmanager
async def lifespan_pool(_app):
    global _POOL
    dsn=os.getenv("WORKSPACE_DATABASE_URL","").strip()
    prod=os.getenv("APP_ENV","development").strip().lower() in {"prod","production"}
    if not dsn:
        if prod: raise RuntimeError("WORKSPACE_DATABASE_URL is required in production")
        yield; return
    if prod:
        from psycopg.conninfo import conninfo_to_dict
        if conninfo_to_dict(dsn).get("sslmode","prefer").lower()!="verify-full": raise RuntimeError("Workspace PostgreSQL requires sslmode=verify-full")
    low,high,timeout=_bounds()
    pool=ConnectionPool(conninfo=dsn,min_size=low,max_size=high,timeout=timeout,kwargs={"row_factory":dict_row,"connect_timeout":5},open=False,name="tloomberg-workspace")
    try:
        pool.open(wait=True,timeout=5)
        with pool.connection(timeout=timeout) as conn:
            actual=conn.execute("SELECT current_database() AS name").fetchone()["name"]
        expected=os.getenv("WORKSPACE_EXPECTED_DATABASE_NAME","").strip()
        if expected and actual!=expected: raise RuntimeError("Unexpected Workspace database")
        _POOL=pool; yield
    finally:
        _POOL=None; pool.close()

def get_conn():
    dsn=os.getenv("WORKSPACE_DATABASE_URL","").strip()
    if not dsn: raise HTTPException(503,detail="Workspace database is not configured")
    try:
        if _POOL is not None:
            _low,_high,timeout=_bounds()
            with _POOL.connection(timeout=timeout) as conn: yield conn
            return
        if os.getenv("APP_ENV","development").strip().lower() in {"prod","production"}: raise HTTPException(503,detail="Workspace connection pool is not ready")
        with psycopg.connect(dsn,row_factory=dict_row,connect_timeout=5) as conn: yield conn
    except (psycopg.OperationalError,PoolTimeout): raise HTTPException(503,detail="Workspace database unavailable") from None
