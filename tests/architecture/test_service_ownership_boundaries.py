from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def routes(app) -> set[str]:
    return set(app.openapi()["paths"])


def under(paths: set[str], prefix: str) -> set[str]:
    return {path for path in paths if path == prefix or path.startswith(prefix + "/")}


def test_business_route_families_have_exactly_one_microservice_owner():
    from saas_core.auth.api import app as saas_app
    from commerce_service.api import app as commerce_app
    from crm_service.api import app as crm_app
    from analytics_service.api import app as analytics_app

    apps = {
        "saas": routes(saas_app),
        "commerce": routes(commerce_app),
        "crm": routes(crm_app),
        "analytics": routes(analytics_app),
    }
    ownership = {
        "/wallet": "commerce",
        "/payments": "commerce",
        "/crm": "crm",
        "/support": "crm",
        "/analytics": "analytics",
    }
    for prefix, owner in ownership.items():
        actual_owners = {
            service for service, service_routes in apps.items()
            if under(service_routes, prefix)
        }
        assert actual_owners == {owner}, (
            f"{prefix} must be owned only by {owner}; found {sorted(actual_owners)}"
        )


def test_saas_identity_projection_never_writes_identity_or_commerce_owned_state():
    repository = read("saas_core/auth/repository.py")
    identity_client = read("saas_core/auth/identity_client.py")
    auth_api = read("saas_core/auth/api.py")
    assert "INSERT INTO wallet_accounts" not in repository
    assert "INSERT INTO wallet_ledger_entries" not in repository
    assert "INSERT INTO wallet_accounts" not in identity_client
    assert "DELETE FROM user_roles" not in identity_client
    assert "INSERT INTO user_roles" not in identity_client
    assert "wallet/preferences" not in auth_api


def test_saas_superadmin_directory_and_rbac_are_owned_by_identity():
    saas_admin = read("saas_core/admin/api.py")
    saas_admin_service = read("saas_core/admin/service.py")
    identity_api = read("identity_service/api.py")
    assert "admin_users(" in saas_admin
    assert "admin_user_detail(" in saas_admin
    assert "admin_roles(" in saas_admin
    assert "admin_audit_logs(" in saas_admin
    auth_api = read("saas_core/auth/api.py")
    for operation in ("identity_mfa_status", "identity_mfa_setup",
                      "identity_mfa_confirm", "identity_mfa_verify"):
        assert operation in auth_api
    assert "change_user_status" not in saas_admin
    assert "change_user_role" not in saas_admin
    assert "def list_users(" not in saas_admin_service
    assert "def list_roles(" not in saas_admin_service
    assert "def change_user_status(" not in saas_admin_service
    assert "def change_user_role(" not in saas_admin_service
    assert '@app.get("/internal/admin/users"' in identity_api
    assert '@app.get("/internal/admin/roles"' in identity_api
    assert '@app.get("/internal/admin/audit-logs"' in identity_api
    assert "_superadmin_principal(conn" in identity_api


def test_saas_never_uses_legacy_subscription_tables_as_a_fallback():
    authorization = read("saas_core/auth/authorization.py")
    account_api = read("saas_core/account/api.py")
    account_service = read("saas_core/account/service.py")
    assert "FROM subscriptions" not in authorization
    assert "subscription_history(conn" not in account_api
    assert "feature_access(conn" not in account_api
    assert "def subscription_history(" not in account_service
    assert "def feature_access(" not in account_service
    assert "if not commerce_enabled():" in account_api


def test_runtime_saas_role_cannot_write_legacy_service_owned_tables():
    runner = read("scripts/manage_saas_migrations.py")
    assert "LEGACY_SERVICE_OWNED_TABLES" in runner
    assert '"wallet_accounts"' in runner
    assert '"wallet_ledger_entries"' in runner
    assert '"payment_reconciliation_notes"' in runner
    for table in ("auth_identities", "sessions", "roles", "permissions", "role_permissions",
                  "user_roles", "user_admin_mfa", "legal_acceptances", "notification_outbox",
                  "notification_outbox_audit"):
        assert f'"{table}"' in runner
    assert '"tickets"' in runner and '"ticket_messages"' in runner
    assert '"crm_interactions"' in runner and '"crm_followups"' in runner
    assert '"analytics_events"' in runner and '"analytics_consents"' in runner
    assert "REVOKE INSERT,UPDATE,DELETE,TRUNCATE ON TABLE public.{} FROM {}" in runner
    assert "GRANT SELECT ON TABLE public.{} TO {}" in runner
    assert 'saas_notification_outbox_kavenegar_localid_seq' in runner
    assert "REVOKE ALL ON SEQUENCE public.{} FROM {}" in runner
    assert "REVOKE INSERT,UPDATE,DELETE,TRUNCATE ON TABLES FROM {}" in runner


def test_edge_and_compose_keep_business_services_separate():
    caddy = read("Caddyfile.saas")
    compose = read("docker-compose.saas.production.yml")
    assert "@commerce path" in caddy and "reverse_proxy commerce-api:8000" in caddy
    assert "@crm path /api/v1/crm /api/v1/crm/* /api/v1/support /api/v1/support/*" in caddy
    assert "reverse_proxy crm-api:8000" in caddy
    assert "@analytics path /api/v1/analytics /api/v1/analytics/*" in caddy
    assert "reverse_proxy analytics-api:8000" in caddy
    for service, database_url, expected_name in (
        ("commerce-api", "COMMERCE_DATABASE_URL", "COMMERCE_EXPECTED_DATABASE_NAME"),
        ("crm-api", "CRM_DATABASE_URL", "CRM_EXPECTED_DATABASE_NAME"),
        ("analytics-api", "ANALYTICS_DATABASE_URL", "ANALYTICS_EXPECTED_DATABASE_NAME"),
    ):
        assert f"  {service}:" in compose
        lines = compose.splitlines()
        start = next(i for i, line in enumerate(lines) if line == f"  {service}:")
        end = next(
            (i for i in range(start + 1, len(lines))
             if lines[i].startswith("  ") and not lines[i].startswith("    ")
             and lines[i].endswith(":")),
            len(lines),
        )
        section = "\n".join(lines[start + 1:end])
        assert f"{database_url}:" in section
        assert f"{expected_name}:" in section


def test_saas_documentation_states_the_canonical_service_owners():
    readme = read("saas_core/README.md")
    product = read("saas_core/PRODUCT_ARCHITECTURE.md")
    for content in (readme, product):
        assert "Commerce Service" in content
        assert "CRM Service" in content
        assert "Analytics Service" in content
        assert "Identity Service" in content
        assert "only" in content.lower()
    assert "saas_core.domain.product_analytics" not in product
    assert "SaaS PostgreSQL database and owns support" not in readme


def test_production_deploys_exactly_one_identity_owned_otp_sms_worker():
    compose = read("docker-compose.saas.production.yml")
    assert "  identity-sms-worker:" in compose
    assert "- scripts/identity_sms_worker.py" in compose
    assert "  saas-sms-worker:" not in compose
    assert "scripts/saas_sms_worker.py" not in compose

    lines = compose.splitlines()
    start = next(i for i, line in enumerate(lines) if line == "  identity-sms-worker:")
    end = next(
        (i for i in range(start + 1, len(lines))
         if lines[i].startswith("  ") and not lines[i].startswith("    ")
         and lines[i].endswith(":")),
        len(lines),
    )
    identity_worker = "\\n".join(lines[start:end])
    assert "identity-migrate:" in identity_worker
    assert "IDENTITY_DATABASE_URL:" in identity_worker
    assert "IDENTITY_OUTBOX_FERNET_KEY:" in identity_worker
    assert "commerce-migrate:" not in identity_worker
    assert "analytics-migrate:" not in identity_worker
    assert "saas-migrate:" not in identity_worker
    assert "crm-migrate:" not in identity_worker
    assert "notification-migrate:" not in identity_worker
