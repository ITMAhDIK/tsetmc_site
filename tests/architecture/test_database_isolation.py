"""Cross-service PostgreSQL database isolation tests.

The live test provisions multiple databases and runtime roles on one real
PostgreSQL cluster, then proves peer and PUBLIC roles cannot CONNECT.
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[2]


def _service_block(compose: str, name: str) -> str:
    lines = compose.splitlines()
    marker = f"  {name}:"
    assert marker in lines, f"missing production service {name}"
    start = lines.index(marker)
    end = next(
        (i for i in range(start + 1, len(lines))
         if lines[i].startswith("  ") and not lines[i].startswith("    ")
         and lines[i].endswith(":")),
        len(lines),
    )
    return "\n".join(lines[start:end])


def test_production_api_containers_receive_only_their_own_database_urls():
    compose = (ROOT / "docker-compose.saas.production.yml").read_text(encoding="utf-8")
    services = {
        "identity-api": {"IDENTITY_DATABASE_URL"},
        "identity-sms-worker": {"IDENTITY_DATABASE_URL"},
        "commerce-api": {"COMMERCE_DATABASE_URL"},
        "analytics-api": {"ANALYTICS_DATABASE_URL"},
        "analytics-retention-worker": {"ANALYTICS_DATABASE_URL"},
        "saas-api": {"SAAS_DATABASE_URL", "SAAS_BACKUP_DATABASE_URL"},
        "saas-sms-worker": {"SAAS_DATABASE_URL"},
        "crm-api": {"CRM_DATABASE_URL"},
        "notification-api": {"NOTIFICATION_DATABASE_URL"},
        "notification-worker": {"NOTIFICATION_DATABASE_URL"},
    }
    for service, expected in services.items():
        block = _service_block(compose, service)
        actual = {
            line.strip().split(":", 1)[0]
            for line in block.splitlines()
            if line.startswith("      ") and "_DATABASE_URL:" in line
        }
        assert actual == expected, f"{service} receives unexpected DB credentials: {actual}"


def test_production_migration_containers_revoke_public_and_peer_database_access():
    compose = (ROOT / "docker-compose.saas.production.yml").read_text(encoding="utf-8")
    mapping = {
        "identity-migrate": ("scripts/manage_identity_migrations.py", "IDENTITY_APP_DATABASE_ROLE"),
        "commerce-migrate": ("scripts/manage_commerce_migrations.py", "COMMERCE_APP_DATABASE_ROLE"),
        "analytics-migrate": ("scripts/manage_analytics_migrations.py", "ANALYTICS_APP_DATABASE_ROLE"),
        "saas-migrate": ("scripts/manage_saas_migrations.py", "SAAS_APP_DATABASE_ROLE"),
        "crm-migrate": ("scripts/manage_crm_migrations.py", "CRM_APP_DATABASE_ROLE"),
        "notification-migrate": ("scripts/manage_notification_migrations.py", "NOTIFICATION_APP_DATABASE_ROLE"),
    }
    for service, (script, own_role) in mapping.items():
        block = _service_block(compose, service)
        source = (ROOT / script).read_text(encoding="utf-8")
        assert "enforce_database_connect_isolation" in source, script
        assert "SERVICE_DATABASE_PEER_ROLES:" in block, service
        assert own_role in block, service
        assert "--grant-role" in block, service
    saas_migrate = _service_block(compose, "saas-migrate")
    assert "SAAS_BACKUP_DATABASE_ROLE:" in saas_migrate


def test_legacy_analytics_database_import_credentials_are_migration_only():
    compose = (ROOT / "docker-compose.saas.production.yml").read_text(encoding="utf-8")
    migrate = _service_block(compose, "analytics-migrate")
    assert "ANALYTICS_IMPORT_SOURCE_DATABASE_URL:" in migrate
    assert "ANALYTICS_IMPORT_TARGET_DATABASE_URL:" in migrate
    for service in ("analytics-api", "analytics-retention-worker"):
        block = _service_block(compose, service)
        assert "ANALYTICS_IMPORT_SOURCE_DATABASE_URL" not in block
        assert "ANALYTICS_IMPORT_TARGET_DATABASE_URL" not in block


@pytest.mark.skipif(
    not os.getenv("SAAS_TEST_DATABASE_URL"),
    reason="requires the disposable PostgreSQL superuser provided by CI",
)
def test_real_postgres_blocks_peer_and_public_database_connections():
    from scripts.database_isolation import enforce_database_connect_isolation

    admin_url = os.environ["SAAS_TEST_DATABASE_URL"]
    suffix = uuid.uuid4().hex[:10]
    db_a, db_b = f"isolation_a_{suffix}", f"isolation_b_{suffix}"
    role_a, role_b, outsider = (
        f"isolation_a_{suffix}", f"isolation_b_{suffix}", f"isolation_x_{suffix}"
    )
    password_a, password_b, password_x = (
        f"only-a-{suffix}", f"only-b-{suffix}", f"outsider-{suffix}"
    )
    created_roles: list[str] = []
    created_databases: list[str] = []

    with psycopg.connect(admin_url, autocommit=True) as admin:
        for role, password in ((role_a, password_a), (role_b, password_b), (outsider, password_x)):
            admin.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal(password)
                )
            )
            created_roles.append(role)
        for database in (db_a, db_b):
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            created_databases.append(database)
        # Seed explicit peer grants as well as PostgreSQL's default PUBLIC CONNECT.
        admin.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(db_a), sql.Identifier(role_b)
            )
        )
        admin.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(db_b), sql.Identifier(role_a)
            )
        )

    try:
        with psycopg.connect(make_conninfo(admin_url, dbname=db_a), autocommit=True) as conn_a:
            result_a = enforce_database_connect_isolation(
                conn_a, runtime_role=role_a, peer_roles=[role_b]
            )
            assert result_a["public_connect"] is False
            conn_a.execute("CREATE TABLE public.private_marker (value text)")
            conn_a.execute("INSERT INTO public.private_marker VALUES ('database-a-secret')")

        with psycopg.connect(make_conninfo(admin_url, dbname=db_b), autocommit=True) as conn_b:
            result_b = enforce_database_connect_isolation(
                conn_b, runtime_role=role_b, peer_roles=[role_a]
            )
            assert result_b["public_connect"] is False

        own_a = make_conninfo(admin_url, dbname=db_a, user=role_a, password=password_a)
        own_b = make_conninfo(admin_url, dbname=db_b, user=role_b, password=password_b)
        with psycopg.connect(own_a, connect_timeout=5) as conn:
            assert conn.execute("SELECT current_database()").fetchone()[0] == db_a
        with psycopg.connect(own_b, connect_timeout=5) as conn:
            assert conn.execute("SELECT current_database()").fetchone()[0] == db_b

        with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
            psycopg.connect(make_conninfo(admin_url, dbname=db_b, user=role_a, password=password_a), connect_timeout=3)
        with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
            psycopg.connect(make_conninfo(admin_url, dbname=db_a, user=role_b, password=password_b), connect_timeout=3)
        with pytest.raises(psycopg.OperationalError, match="permission denied for database"):
            psycopg.connect(make_conninfo(admin_url, dbname=db_a, user=outsider, password=password_x), connect_timeout=3)
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            for database in reversed(created_databases):
                admin.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database))
                )
            for role in reversed(created_roles):
                admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
