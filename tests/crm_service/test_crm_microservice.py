from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone
from fastapi.testclient import TestClient
import pytest

ROOT=Path(__file__).resolve().parents[2]

def test_crm_is_an_independent_fastapi_service():
    from crm_service.api import app
    paths=set(app.openapi()["paths"])
    assert {
        "/health","/ready","/crm/customers","/crm/customers/{customer_id}",
        "/crm/customers/{customer_id}/interactions","/crm/followups",
        "/support/faq","/support/tickets","/support/tickets/{ticket_id}",
        "/support/manage/tickets","/support/manage/tickets/{ticket_id}/internal-notes",
        "/support/manage/faq",
    } <= paths

def test_crm_schema_is_independent_and_interactions_are_immutable():
    sql=(ROOT/"crm_service/schema/001_crm_core.sql").read_text()
    assert "CREATE TABLE IF NOT EXISTS crm_customers" in sql
    assert "REFERENCES users" not in sql
    assert "BEFORE UPDATE OR DELETE ON crm_interactions" in sql
    assert "crm_audit_log" in sql
    support_sql=(ROOT/"crm_service/schema/002_support_tickets.sql").read_text()
    assert "crm_support_tickets" in support_sql
    assert "crm_support_messages" in support_sql
    assert "BEFORE UPDATE OR DELETE ON crm_support_messages" in support_sql
    assert "REFERENCES users" not in support_sql
    audit_sql=(ROOT/"crm_service/schema/003_crm_audit_immutable.sql").read_text()
    assert "BEFORE UPDATE OR DELETE ON crm_audit_log" in audit_sql

def test_identity_adapter_does_not_query_identity_database():
    source=(ROOT/"crm_service/identity.py").read_text()
    assert "/internal/introspect" in source
    assert "/internal/users/" in source and "/authorization" in source
    assert "IDENTITY_SERVICE_TOKEN" in source
    assert "INSERT INTO crm_customers" in source
    assert "Depends(get_conn)" in source
    assert "SELECT " not in source

def test_crm_projection_requires_service_token(monkeypatch):
    from crm_service.api import _projection_auth
    monkeypatch.setenv("CRM_PROJECTION_TOKEN","a"*40)
    with pytest.raises(Exception):
        _projection_auth(None)

def test_crm_runtime_refuses_shared_database_names(monkeypatch):
    from crm_service.db import validate_production_configuration
    monkeypatch.setenv("APP_ENV","production")
    monkeypatch.setenv("CRM_DATABASE_URL","postgresql://x:y@localhost/db?sslmode=verify-full")
    monkeypatch.setenv("CRM_EXPECTED_DATABASE_NAME","tloomberg_saas")
    monkeypatch.setenv("SAAS_EXPECTED_DATABASE_NAME","tloomberg_saas")
    monkeypatch.setenv("CRM_PROJECTION_TOKEN","x"*40)
    monkeypatch.setenv("IDENTITY_SERVICE_URL","http://identity:8000")
    monkeypatch.setenv("IDENTITY_SERVICE_TOKEN","y"*40)
    monkeypatch.setenv("CRM_TRUSTED_HOSTS","crm.example.com")
    monkeypatch.setenv("CRM_ALLOWED_ORIGINS","https://crm.example.com")
    with pytest.raises(RuntimeError,match="dedicated"):
        validate_production_configuration()

def test_migration_import_is_dry_run_first_and_source_read_only():
    source=(ROOT/"scripts/migrate_legacy_crm.py").read_text()
    assert "required=True" in source
    assert "SET TRANSACTION READ ONLY" in source
    assert "ON CONFLICT(id) DO NOTHING" in source

def test_caddy_and_compose_route_crm_to_its_own_service():
    caddy=(ROOT/"Caddyfile.saas").read_text()
    compose=(ROOT/"docker-compose.saas.production.yml").read_text()
    assert "@crm path /api/v1/crm /api/v1/crm/* /api/v1/support /api/v1/support/*" in caddy
    assert "reverse_proxy crm-api:8000" in caddy
    assert "  crm-api:" in compose and "CRM_DATABASE_URL:" in compose
    assert "CRM_EXPECTED_DATABASE_NAME:" in compose

def test_crm_migration_preserves_customer_uuid_and_uses_read_only_source():
    source=(ROOT/"scripts/migrate_legacy_crm.py").read_text()
    assert "SET TRANSACTION READ ONLY" in source
    assert "user_id" in source and "customer_id" in source
    assert "ON CONFLICT(id) DO NOTHING" in source


def test_support_import_is_dry_run_first_and_keeps_source_read_only():
    source=(ROOT/"scripts/migrate_legacy_support.py").read_text()
    assert "required=True" in source
    assert "SET TRANSACTION READ ONLY" in source
    assert "ON CONFLICT(id) DO NOTHING" in source
    assert "_verify_rows" in source


def test_saas_no_longer_mounts_support_crm_or_analytics_routers():
    auth=(ROOT/"saas_core/auth/api.py").read_text()
    assert "from saas_core.support.api" not in auth
    assert "from saas_core.analytics.api" not in auth
    assert "from saas_core.crm.api" not in auth
    assert "from saas_core.wallet.api" not in auth
    assert "from saas_core.payments.api" not in auth


def test_commerce_owns_wallet_and_financial_admin_routes():
    from commerce_service.api import app as commerce_app
    from saas_core.auth.api import app as saas_app
    commerce_paths=set(commerce_app.openapi()["paths"])
    saas_paths=set(saas_app.openapi()["paths"])
    assert {"/wallet","/wallet/ledger","/wallet/withdrawals",
            "/admin/plans","/admin/withdrawals","/admin/referrals"} <= commerce_paths
    assert "/wallet" not in saas_paths
    assert "/admin/plans" not in saas_paths
    assert "/admin/withdrawals" not in saas_paths
