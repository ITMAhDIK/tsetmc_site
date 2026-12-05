"""Standalone worker for asynchronous Analytics journey reconstruction."""
from __future__ import annotations
import logging
import os
import socket
import time
import psycopg
from psycopg.rows import dict_row
from analytics_service.timeline import run_once


def main():
    logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"))
    dsn=os.getenv("ANALYTICS_DATABASE_URL","").strip()
    expected=os.getenv("ANALYTICS_EXPECTED_DATABASE_NAME","").strip()
    if not dsn or not expected:
        raise RuntimeError("Analytics database URL and expected database name are required")
    interval=int(os.getenv("ANALYTICS_RECONSTRUCTION_POLL_SECONDS","3"))
    if not 1<=interval<=60:
        raise RuntimeError("ANALYTICS_RECONSTRUCTION_POLL_SECONDS must be between 1 and 60")
    worker_id=f"{socket.gethostname()}:{os.getpid()}"
    while True:
        try:
            with psycopg.connect(dsn,row_factory=dict_row,connect_timeout=5) as conn:
                actual=conn.execute("SELECT current_database() AS name").fetchone()["name"]
                if actual!=expected:
                    raise RuntimeError("timeline worker connected to an unexpected database")
                worked=run_once(conn,worker_id)
                if not worked:
                    time.sleep(interval)
        except Exception:
            logging.getLogger("tloomberg.analytics.timeline").exception("worker_iteration_failed")
            time.sleep(interval)


if __name__=="__main__":
    main()
