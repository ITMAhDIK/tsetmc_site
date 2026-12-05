"""Bounded, resumable Feature Store backfill orchestration.

Backfill completion means eligible sessions have been scanned and their current
computation jobs enqueued. Materialization completion is tracked by feature jobs.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from datetime import datetime, timedelta
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from analytics_service.feature_store.worker import COMPUTATION_VERSION

LOG = logging.getLogger("analytics.feature_store.backfill")
MAX_BACKFILL_DAYS = 90
MAX_BACKFILL_SESSIONS = 50000
DEFAULT_BATCH_SIZE = 100
MAX_BATCH_SIZE = 500


def validate_backfill_bounds(date_from: datetime, date_to: datetime, *, max_days: int = MAX_BACKFILL_DAYS) -> None:
    if date_from.tzinfo is None or date_from.utcoffset() is None:
        raise ValueError("backfill_date_from_must_be_timezone_aware")
    if date_to.tzinfo is None or date_to.utcoffset() is None:
        raise ValueError("backfill_date_to_must_be_timezone_aware")
    if date_to <= date_from:
        raise ValueError("backfill_date_range_invalid")
    if date_to - date_from > timedelta(days=max_days):
        raise ValueError("backfill_date_range_exceeds_limit")


def _validate_batch_size(batch_size: int) -> None:
    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError("backfill_batch_size_out_of_range")


def create_backfill(
    conn,
    date_from: datetime,
    date_to: datetime,
    *,
    dry_run: bool = True,
    requested_by: UUID | None = None,
    max_days: int = MAX_BACKFILL_DAYS,
    max_sessions: int = MAX_BACKFILL_SESSIONS,
):
    validate_backfill_bounds(date_from, date_to, max_days=max_days)
    if max_sessions < 1 or max_sessions > MAX_BACKFILL_SESSIONS:
        raise ValueError("backfill_session_limit_out_of_range")
    total = conn.execute(
        """SELECT count(*) AS n
           FROM analytics_sessions s
           JOIN analytics_reconstruction_checkpoints c
             ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
           JOIN analytics_consents co ON co.user_id=s.user_id AND co.product_analytics=TRUE
           WHERE s.started_at >= %s AND s.started_at < %s
             AND c.processed_generation > 0""",
        (date_from, date_to),
    ).fetchone()["n"]
    if int(total) > max_sessions:
        raise ValueError("backfill_session_count_exceeds_limit")
    with conn.transaction():
        row = conn.execute(
            """INSERT INTO analytics_feature_backfills
               (requested_by,date_from,date_to,dry_run,computation_version,total_sessions,status)
               VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
            (requested_by,date_from,date_to,dry_run,COMPUTATION_VERSION,int(total),
             "completed" if int(total) == 0 else "pending"),
        ).fetchone()
        conn.execute(
            """INSERT INTO analytics_feature_backfill_checkpoints(backfill_id)
               VALUES (%s)""",
            (row["id"],),
        )
    return row


def get_backfill(conn, backfill_id: UUID):
    row = conn.execute(
        """SELECT b.*,c.cursor_started_at,c.cursor_session_id,c.processed_count
           FROM analytics_feature_backfills b
           JOIN analytics_feature_backfill_checkpoints c ON c.backfill_id=b.id
           WHERE b.id=%s""",
        (backfill_id,),
    ).fetchone()
    if not row:
        raise LookupError("backfill_not_found")
    return row


def run_backfill_batch(conn, backfill_id: UUID, *, batch_size: int = DEFAULT_BATCH_SIZE):
    _validate_batch_size(batch_size)
    with conn.transaction():
        backfill = conn.execute(
            "SELECT * FROM analytics_feature_backfills WHERE id=%s FOR UPDATE",
            (backfill_id,),
        ).fetchone()
        if not backfill:
            raise LookupError("backfill_not_found")
        if backfill["status"] in {"completed", "cancelled"}:
            return get_backfill(conn, backfill_id)
        if backfill["computation_version"] != COMPUTATION_VERSION:
            conn.execute(
                """UPDATE analytics_feature_backfills SET status='failed',
                   last_error_code='unsupported_computation_version',updated_at=now()
                   WHERE id=%s""",
                (backfill_id,),
            )
            return get_backfill(conn, backfill_id)
        checkpoint = conn.execute(
            "SELECT * FROM analytics_feature_backfill_checkpoints WHERE backfill_id=%s FOR UPDATE",
            (backfill_id,),
        ).fetchone()
        remaining = max(0, int(backfill["total_sessions"] or 0) - int(backfill["processed_sessions"]))
        if remaining == 0:
            conn.execute(
                "UPDATE analytics_feature_backfills SET status='completed',updated_at=now() WHERE id=%s",
                (backfill_id,),
            )
            return get_backfill(conn, backfill_id)
        limit = min(batch_size, remaining)
        rows = conn.execute(
            """SELECT s.id,c.processed_generation,
                      COALESCE(f.source_timeline_generation,0) AS friction_generation,
                      s.started_at
               FROM analytics_sessions s
               JOIN analytics_reconstruction_checkpoints c
                 ON c.user_id=s.user_id AND c.identity_session_id=s.identity_session_id
               JOIN analytics_consents co ON co.user_id=s.user_id AND co.product_analytics=TRUE
               LEFT JOIN analytics_friction_jobs f
                 ON f.analytics_session_id=s.id AND f.status='completed'
                AND f.source_timeline_generation=c.processed_generation
               JOIN analytics_feature_backfill_checkpoints bc ON bc.backfill_id=%s
               WHERE s.started_at >= %s AND s.started_at < %s
                 AND c.processed_generation > 0
                 AND (bc.cursor_started_at IS NULL
                      OR (s.started_at,s.id) > (bc.cursor_started_at,bc.cursor_session_id))
               ORDER BY s.started_at,s.id LIMIT %s""",
            (backfill_id,backfill["date_from"],backfill["date_to"],limit),
        ).fetchall()
        if not rows:
            conn.execute(
                """UPDATE analytics_feature_backfills
                   SET total_sessions=processed_sessions,status='completed',updated_at=now()
                   WHERE id=%s""",
                (backfill_id,),
            )
            return get_backfill(conn, backfill_id)
        if not backfill["dry_run"]:
            for row in rows:
                conn.execute(
                    """INSERT INTO analytics_feature_jobs
                       (analytics_session_id,source_timeline_generation,
                        source_friction_generation,computation_version,checkpoint)
                       VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                    (row["id"],row["processed_generation"],row["friction_generation"],
                     COMPUTATION_VERSION,Jsonb({"backfill_id":str(backfill_id)})),
                )
        last = rows[-1]
        processed = int(backfill["processed_sessions"]) + len(rows)
        conn.execute(
            """UPDATE analytics_feature_backfill_checkpoints
               SET cursor_started_at=%s,cursor_session_id=%s,
                   processed_count=processed_count+%s,updated_at=now()
               WHERE backfill_id=%s""",
            (last["started_at"],last["id"],len(rows),backfill_id),
        )
        conn.execute(
            """UPDATE analytics_feature_backfills SET processed_sessions=%s,
               status=CASE WHEN %s >= total_sessions THEN 'completed' ELSE 'running' END,
               updated_at=now() WHERE id=%s""",
            (processed,processed,backfill_id),
        )
    return get_backfill(conn, backfill_id)


def cancel_backfill(conn, backfill_id: UUID):
    with conn.transaction():
        row = conn.execute(
            """UPDATE analytics_feature_backfills SET status='cancelled',updated_at=now()
               WHERE id=%s AND (
                   status IN ('pending','running') OR
                   (status='completed' AND EXISTS (
                       SELECT 1 FROM analytics_feature_jobs j
                       WHERE j.checkpoint->>'backfill_id'=%s
                         AND j.status IN ('pending','running')
                   ))
               ) RETURNING id""",
            (backfill_id,str(backfill_id)),
        ).fetchone()
        if row:
            conn.execute(
                """UPDATE analytics_feature_jobs SET status='cancelled',
                   lease_owner=NULL,lease_expires_at=NULL,last_error_code='backfill_cancelled',
                   updated_at=now()
                   WHERE checkpoint->>'backfill_id'=%s AND status IN ('pending','running')""",
                (str(backfill_id),),
            )
    return get_backfill(conn, backfill_id)


def resume_backfill(conn, backfill_id: UUID):
    with conn.transaction():
        row = conn.execute(
            """UPDATE analytics_feature_backfills SET status='pending',last_error_code=NULL,updated_at=now()
               WHERE id=%s AND status IN ('failed','running') RETURNING id""",
            (backfill_id,),
        ).fetchone()
        if not row:
            raise ValueError("backfill_not_resumable")
        conn.execute(
            """UPDATE analytics_feature_jobs SET status='pending',attempts=0,
               available_at=now(),lease_owner=NULL,lease_expires_at=NULL,last_error_code=NULL,updated_at=now()
               WHERE checkpoint->>'backfill_id'=%s AND status='failed'""",
            (str(backfill_id),),
        )
    return get_backfill(conn, backfill_id)


def run_backfill(conn, backfill_id: UUID, *, batch_size: int = DEFAULT_BATCH_SIZE):
    while True:
        state = run_backfill_batch(conn, backfill_id, batch_size=batch_size)
        if state["status"] in {"completed", "cancelled", "failed"}:
            return state


def _parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z","+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise argparse.ArgumentTypeError("timestamp must include timezone")
    return parsed


def main():
    parser = argparse.ArgumentParser(description="Bounded Analytics Feature Store backfill")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--from", dest="date_from", type=_parse_datetime)
    group.add_argument("--resume", type=UUID)
    group.add_argument("--cancel", type=UUID)
    group.add_argument("--status", type=UUID)
    parser.add_argument("--to", dest="date_to", type=_parse_datetime)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    args = parser.parse_args()
    dsn = os.getenv("ANALYTICS_DATABASE_URL","").strip()
    if not dsn:
        raise SystemExit("ANALYTICS_DATABASE_URL is required")
    with psycopg.connect(dsn,autocommit=True,row_factory=dict_row,connect_timeout=5) as conn:
        expected = os.getenv("ANALYTICS_EXPECTED_DATABASE_NAME","").strip()
        if os.getenv("APP_ENV","development").lower() == "production" and not expected:
            raise SystemExit("ANALYTICS_EXPECTED_DATABASE_NAME is required in production")
        actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
        if expected and actual != expected:
            raise SystemExit("refusing to run against an unexpected Analytics database")
        if args.date_from is not None:
            if args.date_to is None:
                parser.error("--to is required with --from")
            state = create_backfill(
                conn,args.date_from,args.date_to,dry_run=args.dry_run,
                requested_by=UUID(os.environ["ANALYTICS_FEATURE_BACKFILL_REQUESTED_BY"])
                if os.getenv("ANALYTICS_FEATURE_BACKFILL_REQUESTED_BY") else None,
            )
            state = run_backfill(conn,state["id"],batch_size=args.batch_size)
        elif args.resume:
            resume_backfill(conn,args.resume)
            state = run_backfill(conn,args.resume,batch_size=args.batch_size)
        elif args.cancel:
            state = cancel_backfill(conn,args.cancel)
        else:
            state = get_backfill(conn,args.status)
        print(json.dumps(state,default=str,sort_keys=True))


if __name__ == "__main__":
    main()
