#!/usr/bin/env python3
"""Apply checksum-protected User Workspace PostgreSQL migrations."""
from __future__ import annotations
import argparse, hashlib, os, re, sys
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[1]
MIGRATION_DIR = ROOT / "user_workspace_service" / "schema"
PATTERN = re.compile(r"^[0-9]{3}_[a-z0-9_]+\.sql$")


def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--apply", action="store_true")
    group.add_argument("--check", action="store_true")
    parser.add_argument("--grant-role")
    args = parser.parse_args()

    dsn = os.getenv("WORKSPACE_MIGRATION_DATABASE_URL", "").strip()
    expected_db = os.getenv("WORKSPACE_EXPECTED_DATABASE_NAME", "").strip()
    if not dsn or not expected_db:
        raise RuntimeError("Workspace migration URL and expected database name are required")

    params = conninfo_to_dict(dsn)
    hosts = [x.strip().lower() for x in params.get("host", "localhost").split(",") if x.strip()]
    if any(h not in {"localhost", "127.0.0.1", "::1"} for h in hosts) and params.get("sslmode", "prefer").lower() != "verify-full":
        raise RuntimeError("Remote Workspace migration connections require sslmode=verify-full")

    migrations = []
    for path in sorted(MIGRATION_DIR.glob("*.sql")):
        if not PATTERN.fullmatch(path.name):
            raise RuntimeError("Invalid Workspace migration filename: " + path.name)
        raw = path.read_bytes()
        migrations.append((path.stem, hashlib.sha256(raw).hexdigest(), raw.decode("utf-8")))
    if not migrations:
        raise RuntimeError("No Workspace migrations found")
    if args.grant_role and not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", args.grant_role):
        raise RuntimeError("Invalid Workspace runtime role")

    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row) as conn:
        if conn.execute("SELECT current_database() AS name").fetchone()["name"] != expected_db:
            raise RuntimeError("Connected database does not match WORKSPACE_EXPECTED_DATABASE_NAME")
        conn.execute("SELECT pg_advisory_lock(20261208, 21)")
        try:
            exists = conn.execute(
                "SELECT to_regclass('public.workspace_schema_migrations') IS NOT NULL AS ok"
            ).fetchone()["ok"]
            if not exists and args.check:
                print(f"{len(migrations)} Workspace migration(s) pending")
                return 1
            if not exists:
                objects = conn.execute(
                    """SELECT count(*) AS n FROM pg_class c
                       JOIN pg_namespace n ON n.oid=c.relnamespace
                       WHERE n.nspname='public' AND c.relkind IN ('r','p','v','m','S','f')"""
                ).fetchone()["n"]
                if objects:
                    raise RuntimeError("Workspace schema contains untracked objects; review before adoption")
                conn.execute(
                    """CREATE TABLE workspace_schema_migrations (
                       version varchar(120) PRIMARY KEY,
                       sha256 char(64) NOT NULL,
                       applied_at timestamptz NOT NULL DEFAULT now())"""
                )

            recorded = {
                row["version"]: row["sha256"].strip()
                for row in conn.execute("SELECT version,sha256 FROM workspace_schema_migrations").fetchall()
            }
            expected_hashes = {version: digest for version, digest, _ in migrations}
            if set(recorded) - set(expected_hashes):
                raise RuntimeError("Unknown Workspace migration version")
            for version, digest in recorded.items():
                if expected_hashes[version] != digest:
                    raise RuntimeError("Workspace migration checksum mismatch: " + version)

            pending = [m for m in migrations if m[0] not in recorded]
            if args.check:
                if pending:
                    raise RuntimeError("Pending Workspace migrations: " + ", ".join(m[0] for m in pending))
                print(f"Workspace schema current ({len(recorded)} migrations)")
                return 0

            for version, digest, contents in pending:
                with conn.transaction():
                    conn.execute(contents, prepare=False)
                    conn.execute(
                        "INSERT INTO workspace_schema_migrations(version,sha256) VALUES(%s,%s)",
                        (version, digest),
                    )

            if args.grant_role:
                if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (args.grant_role,)).fetchone():
                    raise RuntimeError("Workspace runtime role must be pre-created")
                role = sql.Identifier(args.grant_role)
                conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
                for row in conn.execute(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename<>'workspace_schema_migrations'"
                ).fetchall():
                    conn.execute(sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON TABLE public.{} TO {}").format(sql.Identifier(row["tablename"]), role))
                for row in conn.execute(
                    "SELECT sequencename FROM pg_sequences WHERE schemaname='public'"
                ).fetchall():
                    conn.execute(sql.SQL("GRANT USAGE,SELECT ON SEQUENCE public.{} TO {}").format(sql.Identifier(row["sequencename"]), role))
            print(f"Applied {len(pending)} Workspace migration(s)")
        finally:
            conn.execute("SELECT pg_advisory_unlock(20261208, 21)")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Workspace migration failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
