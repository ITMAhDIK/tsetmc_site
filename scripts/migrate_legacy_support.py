#!/usr/bin/env python3
"""Import legacy SaaS Support data into CRM (dry-run by default).

The source database is forced read-only. The importer preserves ticket, message
and FAQ UUIDs, ticket numbers, ordering and timestamps. It never deletes source
rows and supports safe idempotent replay.
"""
from __future__ import annotations

import argparse
import os
import sys

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row


def connect(url_env: str, name_env: str):
    dsn = os.getenv(url_env, "").strip()
    expected = os.getenv(name_env, "").strip()
    if not dsn or not expected:
        raise RuntimeError(f"{url_env} and {name_env} are required")
    params = conninfo_to_dict(dsn)
    hosts = [h.strip().lower() for h in params.get("host", "localhost").split(",") if h.strip()]
    if any(h not in {"localhost", "127.0.0.1", "::1"} for h in hosts):
        if params.get("sslmode", "prefer").lower() != "verify-full":
            raise RuntimeError(f"{url_env} must use sslmode=verify-full for remote databases")
    conn = psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5)
    actual = conn.execute("SELECT current_database() AS name").fetchone()["name"]
    if actual != expected:
        conn.close()
        raise RuntimeError(f"Refusing {url_env}: connected database {actual!r} differs from expected name")
    # End the identity-check transaction so the subsequent source transaction
    # can be marked READ ONLY before its first data statement.
    conn.commit()
    return conn


def _read_source(conn):
    with conn.transaction():
        conn.execute("SET TRANSACTION READ ONLY")
        tickets = conn.execute(
            """SELECT id,ticket_number,user_id,assigned_to,subject,category,priority,status,
                      created_at,updated_at
               FROM tickets ORDER BY ticket_number"""
        ).fetchall()
        messages = conn.execute(
            """SELECT id,ticket_id,sender_user_id,body,is_internal_note,created_at
               FROM ticket_messages ORDER BY ticket_id,created_at,id"""
        ).fetchall()
        faqs = conn.execute(
            """SELECT id,slug,question,answer,sort_order,published,updated_at
               FROM faq_articles ORDER BY id"""
        ).fetchall()
    return {"tickets": tickets, "messages": messages, "faqs": faqs}


def _verify_rows(conn, table: str, key: str, rows: list[dict], columns: tuple[str, ...]):
    for row in rows:
        found = conn.execute(
            f"SELECT {','.join(columns)} FROM {table} WHERE {key}=%s",
            (row[key],),
        ).fetchone()
        if found is None:
            raise RuntimeError(f"Migration verification failed: missing {table} row {row[key]}")
        if any(found[column] != row[column] for column in columns):
            raise RuntimeError(f"Migration verification failed: conflicting {table} row {row[key]}")


def run(*, apply: bool) -> int:
    source = connect("SUPPORT_IMPORT_SOURCE_DATABASE_URL", "SUPPORT_IMPORT_SOURCE_DATABASE_NAME")
    target = connect("SUPPORT_IMPORT_TARGET_DATABASE_URL", "SUPPORT_IMPORT_TARGET_DATABASE_NAME")
    try:
        if source.info.dbname == target.info.dbname or os.getenv("SUPPORT_IMPORT_SOURCE_DATABASE_URL") == os.getenv("SUPPORT_IMPORT_TARGET_DATABASE_URL"):
            raise RuntimeError("Support source and CRM target must be different databases")
        rows = _read_source(source)
        source.commit()
        print("Legacy SaaS -> CRM Support inventory (source read-only):")
        for table, values in rows.items():
            print(f"  {table}: {len(values)}")
        if not apply:
            print("DRY RUN ONLY: no target rows were written.")
            return 0

        with target.transaction():
            for row in rows["tickets"]:
                target.execute(
                    """INSERT INTO crm_support_tickets
                       (id,ticket_number,user_id,assigned_to,subject,category,priority,status,created_at,updated_at)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT(id) DO NOTHING""",
                    tuple(row[k] for k in ("id","ticket_number","user_id","assigned_to","subject",
                                            "category","priority","status","created_at","updated_at")),
                )
            for row in rows["messages"]:
                target.execute(
                    """INSERT INTO crm_support_messages
                       (id,ticket_id,sender_user_id,body,is_internal_note,created_at)
                       VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING""",
                    tuple(row[k] for k in ("id","ticket_id","sender_user_id","body",
                                            "is_internal_note","created_at")),
                )
            for row in rows["faqs"]:
                target.execute(
                    """INSERT INTO crm_support_faq_articles
                       (id,slug,question,answer,sort_order,published,updated_at)
                       VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING""",
                    tuple(row[k] for k in ("id","slug","question","answer","sort_order","published","updated_at")),
                )
            _verify_rows(target, "crm_support_tickets", "id", rows["tickets"],
                         ("id","ticket_number","user_id","assigned_to","subject","category","priority","status","created_at","updated_at"))
            _verify_rows(target, "crm_support_messages", "id", rows["messages"],
                         ("id","ticket_id","sender_user_id","body","is_internal_note","created_at"))
            _verify_rows(target, "crm_support_faq_articles", "id", rows["faqs"],
                         ("id","slug","question","answer","sort_order","published","updated_at"))
            target.execute(
                """SELECT setval(
                     pg_get_serial_sequence('crm_support_tickets','ticket_number'),
                     COALESCE((SELECT MAX(ticket_number) FROM crm_support_tickets),1),
                     EXISTS(SELECT 1 FROM crm_support_tickets)
                   )"""
            )
        print("APPLIED: all source Support rows were verified in CRM; source was not modified.")
        return 0
    finally:
        source.close()
        target.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    try:
        return run(apply=bool(args.apply))
    except (RuntimeError, psycopg.Error) as exc:
        print(f"Support migration failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
