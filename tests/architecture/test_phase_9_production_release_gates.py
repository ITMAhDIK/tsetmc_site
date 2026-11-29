"""Production release-gate invariants for the Phase 9 microservice deployment."""
from __future__ import annotations

import json
import re
from pathlib import Path

from scripts.saas_production_preflight import REQUIRED_GATES

ROOT = Path(__file__).resolve().parents[2]
MIGRATION_SERVICES = (
    "identity-migrate",
    "commerce-migrate",
    "analytics-migrate",
    "saas-migrate",
    "crm-migrate",
    "notification-migrate",
)


def _service_block(compose: str, service: str) -> str:
    lines = compose.splitlines()
    marker = f"  {service}:"
    assert marker in lines, f"production Compose is missing {service}"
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
    return "\n".join(lines[start:end])


def test_every_service_migration_is_blocked_until_release_evidence_gate_succeeds():
    compose = (ROOT / "docker-compose.saas.production.yml").read_text(encoding="utf-8")
    gate = _service_block(compose, "saas-release-gate")
    assert "scripts/saas_production_preflight.py" in gate
    assert "SAAS_RELEASE_EVIDENCE_FILE" in gate

    for service in MIGRATION_SERVICES:
        block = _service_block(compose, service)
        assert "saas-release-gate:" in block, (
            f"{service} must depend on the release evidence gate"
        )
        assert "condition: service_completed_successfully" in block, (
            f"{service} must wait for a successful release gate"
        )


def test_checked_in_release_evidence_template_is_blocked_and_covers_every_gate():
    template = json.loads(
        (ROOT / "docs/saas/PRODUCTION_RELEASE_EVIDENCE_TEMPLATE.json").read_text(
            encoding="utf-8"
        )
    )
    assert template["version"] == 1
    gates = template["gates"]
    assert set(gates) == set(REQUIRED_GATES)

    for name, item in gates.items():
        assert item["status"] == "blocked", name
        assert item["owner"] is None, name
        assert item["evidence_ref"] is None, name
        assert item["verified_at"] is None, name
        assert item["expires_at"] is None, name


def test_waf_and_distributed_rate_limiting_are_separate_release_gates():
    assert "web_application_firewall_and_origin_lockdown" in REQUIRED_GATES
    assert "distributed_rate_limit_redis_acl_and_replica_tests" in REQUIRED_GATES
    assert (
        "web_application_firewall_and_origin_lockdown"
        != "distributed_rate_limit_redis_acl_and_replica_tests"
    )


def test_phase9_docs_do_not_equate_ci_or_application_rate_limits_with_production_waf():
    docs = (ROOT / "docs/saas/PHASE_9_PRODUCTION_READINESS.md").read_text(
        encoding="utf-8"
    ).lower()
    assert "not a waf" in docs or "not a web application firewall" in docs
    assert "ci" in docs and "production" in docs
    assert "independent penetration test" in docs
    assert "on-call owner" in docs
    assert "jurisdiction-specific" in docs



def test_remote_migration_entrypoints_and_compose_services_enforce_the_same_evidence_file():
    compose = (ROOT / "docker-compose.saas.production.yml").read_text(encoding="utf-8")
    migration_scripts = {
        "identity-migrate": "scripts/manage_identity_migrations.py",
        "commerce-migrate": "scripts/manage_commerce_migrations.py",
        "analytics-migrate": "scripts/manage_analytics_migrations.py",
        "saas-migrate": "scripts/manage_saas_migrations.py",
        "crm-migrate": "scripts/manage_crm_migrations.py",
        "notification-migrate": "scripts/manage_notification_migrations.py",
    }
    for service, script in migration_scripts.items():
        block = _service_block(compose, service)
        source = (ROOT / script).read_text(encoding="utf-8")
        assert "enforce_remote_migration_release_gate" in source, script
        # Even docker compose run --no-deps must inherit production mode and
        # invoke the guarded entrypoint; the Compose dependency is not the only
        # control preventing migration execution.
        assert "APP_ENV: production" in block, service
        assert "SAAS_RELEASE_EVIDENCE_FILE: /run/secrets/saas_release_evidence.json" in block
        assert "source: ${SAAS_RELEASE_EVIDENCE_FILE:?" in block
        assert "target: /run/secrets/saas_release_evidence.json" in block
        assert "read_only: true" in block
        assert "create_host_path: false" in block


def test_each_production_api_and_public_edge_is_transitively_blocked_by_release_gate():
    compose = (ROOT / "docker-compose.saas.production.yml").read_text(encoding="utf-8")
    api_migrations = {
        "identity-api": "identity-migrate",
        "commerce-api": "commerce-migrate",
        "analytics-api": "analytics-migrate",
        "saas-api": "saas-migrate",
        "crm-api": "crm-migrate",
        "notification-api": "notification-migrate",
    }
    for api, migration in api_migrations.items():
        block = _service_block(compose, api)
        assert f"{migration}:" in block, api
        assert "condition: service_completed_successfully" in block, api

    edge = _service_block(compose, "saas-edge")
    for api in api_migrations:
        assert f"{api}:" in edge, f"public edge must wait for {api}"
    assert edge.count("condition: service_healthy") >= len(api_migrations)



def test_every_production_compose_service_has_a_dependency_path_to_the_release_gate():
    compose = (ROOT / "docker-compose.saas.production.yml").read_text(encoding="utf-8")
    services_section = compose.split("services:", 1)[1].split("\nvolumes:", 1)[0]
    services = re.findall(r"^  ([a-z0-9_-]+):$", services_section, flags=re.MULTILINE)

    def dependencies(service: str) -> set[str]:
        block = _service_block(compose, service)
        result: set[str] = set()
        in_dependencies = False
        for line in block.splitlines():
            if line == "    depends_on:":
                in_dependencies = True
                continue
            if in_dependencies and line.startswith("    ") and not line.startswith("      "):
                break
            if in_dependencies and line.startswith("      ") and line.endswith(":"):
                result.add(line.strip()[:-1])
        return result

    def reaches_gate(service: str, seen: set[str] | None = None) -> bool:
        if service == "saas-release-gate":
            return True
        visited = seen or set()
        if service in visited:
            return False
        visited.add(service)
        return any(
            dependency == "saas-release-gate" or reaches_gate(dependency, set(visited))
            for dependency in dependencies(service)
        )

    assert "saas-release-gate" in services
    assert len(services) >= 15
    for service in services:
        if service == "saas-release-gate":
            continue
        assert reaches_gate(service), (
            f"production service {service} can start without a successful release gate"
        )
