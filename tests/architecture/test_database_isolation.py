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
from psycopg.rows import dict_row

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
        "identity-migrate": ("scripts/manage_identity_migrations.py", "IDENTITY_APP_DATABASE_ROLE", {"COMMERCE_APP_DATABASE_ROLE", "ANALYTICS_APP_DATABASE_ROLE", "SAAS_APP_DATABASE_ROLE", "CRM_APP_DATABASE_ROLE", "NOTIFICATION_APP_DATABASE_ROLE"}, {"COMMERCE_EXPECTED_DATABASE_NAME", "ANALYTICS_EXPECTED_DATABASE_NAME", "SAAS_EXPECTED_DATABASE_NAME", "CRM_EXPECTED_DATABASE_NAME", "NOTIFICATION_EXPECTED_DATABASE_NAME"}),
        "commerce-migrate": ("scripts/manage_commerce_migrations.py", "COMMERCE_APP_DATABASE_ROLE", {"IDENTITY_APP_DATABASE_ROLE", "ANALYTICS_APP_DATABASE_ROLE", "SAAS_APP_DATABASE_ROLE", "CRM_APP_DATABASE_ROLE", "NOTIFICATION_APP_DATABASE_ROLE"}, {"IDENTITY_EXPECTED_DATABASE_NAME", "ANALYTICS_EXPECTED_DATABASE_NAME", "SAAS_EXPECTED_DATABASE_NAME", "CRM_EXPECTED_DATABASE_NAME", "NOTIFICATION_EXPECTED_DATABASE_NAME"}),
        "analytics-migrate": ("scripts/manage_analytics_migrations.py", "ANALYTICS_APP_DATABASE_ROLE", {"IDENTITY_APP_DATABASE_ROLE", "COMMERCE_APP_DATABASE_ROLE", "SAAS_APP_DATABASE_ROLE", "CRM_APP_DATABASE_ROLE", "NOTIFICATION_APP_DATABASE_ROLE"}, {"IDENTITY_EXPECTED_DATABASE_NAME", "COMMERCE_EXPECTED_DATABASE_NAME", "SAAS_EXPECTED_DATABASE_NAME", "CRM_EXPECTED_DATABASE_NAME", "NOTIFICATION_EXPECTED_DATABASE_NAME"}),
        "saas-migrate": ("scripts/manage_saas_migrations.py", "SAAS_APP_DATABASE_ROLE", {"IDENTITY_APP_DATABASE_ROLE", "COMMERCE_APP_DATABASE_ROLE", "ANALYTICS_APP_DATABASE_ROLE", "CRM_APP_DATABASE_ROLE", "NOTIFICATION_APP_DATABASE_ROLE"}, {"IDENTITY_EXPECTED_DATABASE_NAME", "COMMERCE_EXPECTED_DATABASE_NAME", "ANALYTICS_EXPECTED_DATABASE_NAME", "CRM_EXPECTED_DATABASE_NAME", "NOTIFICATION_EXPECTED_DATABASE_NAME"}),
        "crm-migrate": ("scripts/manage_crm_migrations.py", "CRM_APP_DATABASE_ROLE", {"IDENTITY_APP_DATABASE_ROLE", "COMMERCE_APP_DATABASE_ROLE", "ANALYTICS_APP_DATABASE_ROLE", "SAAS_APP_DATABASE_ROLE", "NOTIFICATION_APP_DATABASE_ROLE"}, {"IDENTITY_EXPECTED_DATABASE_NAME", "COMMERCE_EXPECTED_DATABASE_NAME", "ANALYTICS_EXPECTED_DATABASE_NAME", "SAAS_EXPECTED_DATABASE_NAME", "NOTIFICATION_EXPECTED_DATABASE_NAME"}),
        "notification-migrate": ("scripts/manage_notification_migrations.py", "NOTIFICATION_APP_DATABASE_ROLE", {"IDENTITY_APP_DATABASE_ROLE", "COMMERCE_APP_DATABASE_ROLE", "ANALYTICS_APP_DATABASE_ROLE", "SAAS_APP_DATABASE_ROLE", "CRM_APP_DATABASE_ROLE"}, {"IDENTITY_EXPECTED_DATABASE_NAME", "COMMERCE_EXPECTED_DATABASE_NAME", "ANALYTICS_EXPECTED_DATABASE_NAME", "SAAS_EXPECTED_DATABASE_NAME", "CRM_EXPECTED_DATABASE_NAME"}),
    }
    for service, (script, own_role, peer_roles, peer_databases) in mapping.items():
        block = _service_block(compose, service)
        source = (ROOT / script).read_text(encoding="utf-8")
        assert "enforce_database_connect_isolation" in source, script
        assert "peer_database_names=os.getenv(\"SERVICE_DATABASE_PEER_DATABASE_NAMES\"" in source, script
        assert "peer_roles=os.getenv(\"SERVICE_DATABASE_PEER_ROLES\"" in source, script
        assert "SERVICE_DATABASE_PEER_ROLES:" in block, service
        assert "SERVICE_DATABASE_PEER_DATABASE_NAMES:" in block, service
        assert own_role in block, service
        assert "--grant-role" in block, service
        for peer_role in peer_roles:
            assert peer_role in block, f"{service} is missing peer role {peer_role}"
        for peer_database in peer_databases:
            assert peer_database in block, f"{service} is missing peer database {peer_database}"
    saas_migrate = _service_block(compose, "saas-migrate")
    assert "SAAS_BACKUP_DATABASE_ROLE:" in saas_migrate


def test_no_production_runtime_service_starts_until_all_six_database_isolation_migrations_complete():
    compose = (ROOT / "docker-compose.saas.production.yml").read_text(encoding="utf-8")
    migrations = (
        "identity-migrate", "commerce-migrate", "analytics-migrate",
        "saas-migrate", "crm-migrate", "notification-migrate",
    )
    runtimes = (
        "identity-api", "identity-sms-worker", "commerce-api", "analytics-api",
        "analytics-retention-worker", "saas-api", "crm-api",
        "notification-api", "notification-worker",
    )
    for service in runtimes:
        block = _service_block(compose, service)
        # The OTP worker is a single-database Identity workload. Identity's
        # migration applies the ACLs to its database; it must not depend on
        # unrelated microservice migrations or weaken the other runtime gates.
        required_migrations = (
            ("identity-migrate",) if service == "identity-sms-worker" else migrations
        )
        for migration in required_migrations:
            assert f"      {migration}:" in block, (
                f"{service} can start before {migration} hardens its database ACL"
            )
            assert "condition: service_completed_successfully" in block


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
def test_real_postgres_blocks_peer_runtime_and_migration_database_connections():
    from scripts.database_isolation import DatabaseIsolationError, enforce_database_connect_isolation

    admin_url = os.environ["SAAS_TEST_DATABASE_URL"]
    suffix = uuid.uuid4().hex[:8]
    services = ("identity", "commerce", "analytics", "saas", "crm", "notification")
    databases = {service: f"iso_{service}_{suffix}" for service in services}
    runtime_roles = {service: f"iso_app_{service}_{suffix}" for service in services}
    migration_roles = {service: f"iso_mig_{service}_{suffix}" for service in services}
    runtime_passwords = {service: f"app-{service}-{suffix}" for service in services}
    migration_passwords = {service: f"mig-{service}-{suffix}" for service in services}
    outsider = f"iso_outsider_{suffix}"
    outsider_password = f"outsider-{suffix}"
    created_roles: list[str] = []
    created_databases: list[str] = []

    with psycopg.connect(admin_url, autocommit=True) as admin:
        for service in services:
            for role, password in (
                (runtime_roles[service], runtime_passwords[service]),
                (migration_roles[service], migration_passwords[service]),
            ):
                admin.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(password)
                    )
                )
                created_roles.append(role)
        admin.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(outsider), sql.Literal(outsider_password)
            )
        )
        created_roles.append(outsider)

        for service in services:
            database = databases[service]
            admin.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(database), sql.Identifier(migration_roles[service])
                )
            )
            created_databases.append(database)

        # Seed explicit peer grants as well as PostgreSQL's default PUBLIC CONNECT.
        for owner in services:
            for peer in services:
                if peer == owner:
                    continue
                for role in (runtime_roles[peer], migration_roles[peer]):
                    admin.execute(
                        sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                            sql.Identifier(databases[owner]), sql.Identifier(role)
                        )
                    )

    try:
        # A cluster superuser must never be accepted as a service migration owner.
        with psycopg.connect(make_conninfo(admin_url, dbname=databases["identity"]), autocommit=True, row_factory=dict_row) as admin:
            with pytest.raises(DatabaseIsolationError, match="non-privileged owner"):
                enforce_database_connect_isolation(
                    admin,
                    runtime_role=runtime_roles["identity"],
                    peer_roles=[runtime_roles["commerce"]],
                    peer_database_names=[databases["commerce"]],
                )

        for owner in services:
            peer_runtime_roles = [
                runtime_roles[peer] for peer in services if peer != owner
            ]
            peer_database_names = [
                databases[peer] for peer in services if peer != owner
            ]
            migration_dsn = make_conninfo(
                admin_url,
                dbname=databases[owner],
                user=migration_roles[owner],
                password=migration_passwords[owner],
            )
            with psycopg.connect(migration_dsn, autocommit=True, row_factory=dict_row) as conn:
                result = enforce_database_connect_isolation(
                    conn,
                    runtime_role=runtime_roles[owner],
                    peer_roles=peer_runtime_roles,
                    peer_database_names=peer_database_names,
                )
                assert result["public_connect"] is False
                assert result["migration_owner"] == migration_roles[owner]
                conn.execute("CREATE TABLE public.private_marker (value text)")
                conn.execute(
                    "INSERT INTO public.private_marker VALUES (%s)",
                    (f"{owner}-secret",),
                )

        # Each service runtime and migration owner can connect to its own database.
        for service in services:
            for role, password in (
                (runtime_roles[service], runtime_passwords[service]),
                (migration_roles[service], migration_passwords[service]),
            ):
                dsn = make_conninfo(
                    admin_url, dbname=databases[service], user=role, password=password
                )
                with psycopg.connect(dsn, connect_timeout=5) as conn:
                    assert conn.execute("SELECT current_database()").fetchone()[0] == databases[service]

        # No runtime or migration role can open a session to any peer database.
        for service in services:
            for peer in services:
                if peer == service:
                    continue
                for role, password in (
                    (runtime_roles[service], runtime_passwords[service]),
                    (migration_roles[service], migration_passwords[service]),
                ):
                    dsn = make_conninfo(
                        admin_url, dbname=databases[peer], user=role, password=password
                    )
                    with pytest.raises(
                        psycopg.OperationalError, match="permission denied for database"
                    ):
                        psycopg.connect(dsn, connect_timeout=3)

        for service in services:
            outsider_dsn = make_conninfo(
                admin_url,
                dbname=databases[service],
                user=outsider,
                password=outsider_password,
            )
            with pytest.raises(
                psycopg.OperationalError, match="permission denied for database"
            ):
                psycopg.connect(outsider_dsn, connect_timeout=3)
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            for database in reversed(created_databases):
                admin.execute(
                    sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                        sql.Identifier(database)
                    )
                )
            for role in reversed(created_roles):
                admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
