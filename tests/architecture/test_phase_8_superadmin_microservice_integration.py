"""Cross-service contract tests for the Phase 8 Super Admin console.

These tests prevent the browser-facing admin experience from reintroducing
monolith ownership: each domain route must be served by its canonical service,
and the SaaS API may only compose SaaS-owned operations.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _paths(app) -> set[str]:
    return set(app.openapi()["paths"])


def test_phase8_admin_domains_are_mounted_only_on_their_canonical_services():
    from saas_core.auth.api import app as saas_app
    from identity_service.api import app as identity_app
    from commerce_service.api import app as commerce_app
    from crm_service.api import app as crm_app
    from analytics_service.api import app as analytics_app

    saas = _paths(saas_app)
    identity = _paths(identity_app)
    commerce = _paths(commerce_app)
    crm = _paths(crm_app)
    analytics = _paths(analytics_app)

    # SaaS is the browser BFF for account administration and SaaS operations.
    assert {
        "/admin/dashboard",
        "/admin/users",
        "/admin/users/{user_id}",
        "/admin/users/{user_id}/status",
        "/admin/roles",
        "/admin/users/{user_id}/roles/{role_code}",
        "/admin/audit-logs",
        "/admin/backups",
    } <= saas

    # Identity remains authoritative for credentials, roles, MFA and identity audit.
    assert {
        "/internal/admin/users",
        "/internal/admin/roles",
        "/internal/admin/audit-logs",
    } <= identity

    # Financial administration belongs exclusively to Commerce.
    commerce_admin = {
        "/admin/plans",
        "/admin/subscriptions",
        "/admin/payments/orders",
        "/admin/withdrawals",
        "/admin/referrals",
        "/admin/commerce-audit-logs",
    }
    assert commerce_admin <= commerce
    assert not (commerce_admin & saas)

    # Support operations and FAQ management belong exclusively to CRM.
    crm_admin = {
        "/support/manage/tickets",
        "/support/manage/faq",
    }
    assert crm_admin <= crm
    assert not (crm_admin & saas)

    # Product analytics and privacy administration belong exclusively to Analytics.
    analytics_admin = {
        "/analytics/admin/overview",
        "/analytics/admin/pages",
        "/analytics/admin/heatmap",
        "/analytics/admin/funnel",
        "/analytics/admin/retention",
        "/analytics/admin/paths",
    }
    assert analytics_admin <= analytics
    assert not (analytics_admin & saas)


def test_phase8_edge_routes_superadmin_domain_paths_to_their_owners():
    caddy = (ROOT / "Caddyfile.saas").read_text(encoding="utf-8")

    required_routes = (
        "@identity path /api/v1/auth /api/v1/auth/*",
        "reverse_proxy identity-api:8000",
        "@commerce_admin path",
        "reverse_proxy commerce-api:8000",
        "@crm path /api/v1/crm /api/v1/crm/* /api/v1/support /api/v1/support/*",
        "reverse_proxy crm-api:8000",
        "@analytics path /api/v1/analytics /api/v1/analytics/*",
        "reverse_proxy analytics-api:8000",
    )
    for route in required_routes:
        assert route in caddy, f"Missing canonical Super Admin edge route: {route}"

    # The SaaS BFF route remains available, but financial/support/analytics
    # route families must be intercepted by their owning service first.
    assert "reverse_proxy saas-api:8000" in caddy


def test_phase8_runtime_compose_keeps_each_admin_domain_on_its_own_database():
    compose = (ROOT / "docker-compose.saas.production.yml").read_text(encoding="utf-8")

    expected = {
        "identity-api": "IDENTITY_DATABASE_URL",
        "commerce-api": "COMMERCE_DATABASE_URL",
        "crm-api": "CRM_DATABASE_URL",
        "analytics-api": "ANALYTICS_DATABASE_URL",
        "saas-api": "SAAS_DATABASE_URL",
    }
    lines = compose.splitlines()
    for service, database_variable in expected.items():
        marker = f"  {service}:"
        assert marker in lines, f"Missing production service {service}"
        start = lines.index(marker)
        end = next(
            (
                index for index in range(start + 1, len(lines))
                if lines[index].startswith("  ")
                and not lines[index].startswith("    ")
                and lines[index].endswith(":")
            ),
            len(lines),
        )
        section = "\n".join(lines[start:end])
        assert f"{database_variable}:" in section, (
            f"{service} must use its own database connection"
        )


def test_phase8_saas_admin_module_does_not_own_financial_crm_or_analytics_writes():
    source = (ROOT / "saas_core" / "admin" / "api.py").read_text(encoding="utf-8")
    service = (ROOT / "saas_core" / "admin" / "service.py").read_text(encoding="utf-8")

    # SaaS may call authoritative owners but must never implement their mutations.
    forbidden = (
        "INSERT INTO wallet_ledger_entries",
        "UPDATE wallet_accounts",
        "INSERT INTO payment_orders",
        "UPDATE subscriptions",
        "INSERT INTO tickets",
        "INSERT INTO analytics_events",
    )
    combined = source + "\n" + service
    for statement in forbidden:
        assert statement not in combined, (
            f"SaaS Super Admin must delegate domain mutation: {statement}"
        )
