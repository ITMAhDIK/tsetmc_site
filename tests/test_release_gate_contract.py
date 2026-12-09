from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def read_workflow(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def workflow_section(workflow: str, name: str) -> str:
    lines = workflow.splitlines()
    start = next(i for i, line in enumerate(lines) if line == f"  {name}:")
    end = next(
        (
            i for i in range(start + 1, len(lines))
            if lines[i].startswith("  ") and not lines[i].startswith("    ")
        ),
        len(lines),
    )
    return "\n".join(lines[start + 1:end])


def test_every_main_pages_release_requires_build_quality_and_security_gates():
    pages = read_workflow("pages-investor-preview.yml")

    assert "      - main" in workflow_section(pages, "push")
    assert "      - main" in workflow_section(pages, "pull_request")
    assert "paths:" not in pages
    assert "uses: ./.github/workflows/python-tests.yml" in pages
    assert "uses: ./.github/workflows/security.yml" in pages
    assert "needs: [build, quality-gate, security-gate]" in pages

    for gate in ("quality-gate", "security-gate"):
        section = workflow_section(pages, gate)
        assert "github.event_name == 'pull_request' && github.base_ref == 'main'" in section
        assert "github.event_name == 'push' && github.ref == 'refs/heads/main'" in section
        assert "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'" in section

    deploy = workflow_section(pages, "deploy")
    assert "github.ref == 'refs/heads/main'" in deploy
    assert "github.event_name == 'pull_request'" not in deploy
    assert "needs: [build, quality-gate, security-gate]" in deploy


def test_reusable_quality_and_security_workflows_cover_main_release_events():
    python_tests = read_workflow("python-tests.yml")
    security = read_workflow("security.yml")

    for workflow in (python_tests, security):
        assert "  workflow_call:" in workflow
        push = workflow_section(workflow, "push")
        assert "refactor/architecture-stabilization-phase0" in push
        assert "      - main" not in push

    assert "Run complete test suite (including PostgreSQL integration tests)" in python_tests


def test_secret_scan_checks_full_git_history_and_verifies_the_scanner_release():
    security = read_workflow("security.yml")

    assert "name: Full-history and all-branches secret scan" in security
    assert "fetch-depth: 0" in security
    assert 'gitleaks git --config "$GITHUB_WORKSPACE/.gitleaks.toml" --redact' in security
    assert "gitleaks_${version}_checksums.txt" in security
    assert "sha256sum --check" in security
    assert "gitleaks-redacted.json" in security
    assert "retention-days: 30" in security


def test_gitleaks_allowlist_only_exempts_verified_synthetic_test_fixtures():
    config = tomllib.loads((ROOT / ".gitleaks.toml").read_text(encoding="utf-8"))

    assert config["extend"]["useDefault"] is True
    allowlists = config["allowlists"]
    assert len(allowlists) == 6
    expected_paths = {
        r"^tests/commerce/test_commerce_service\.py$",
        r"^tests/saas/test_mfa\.py$",
        r"^tests/saas/test_postgres_integration_phase9\.py$",
        r"^tests/saas/test_payment_domain\.py$",
        r"^tests/saas/test_superadmin_phase8_postgres\.py$",
        r"^\.github/workflows/security\.yml$",
    }
    actual_paths = set()
    for index, allowlist in enumerate(allowlists):
        assert allowlist["targetRules"] == ["generic-api-key"]
        assert allowlist["condition"] == "AND"
        assert allowlist["regexTarget"] == ("match" if index == 0 else "line")
        assert len(allowlist["paths"]) == 1
        assert len(allowlist["regexes"]) == 1
        actual_paths.update(allowlist["paths"])
    assert actual_paths == expected_paths
    assert allowlists[0]["paths"] == [r"^tests/commerce/test_commerce_service\.py$"]
    assert allowlists[0]["regexes"] == [r"(?i)(?:Idempotency-Key|idempotency_key)"]


def test_all_service_images_are_scanned_for_critical_and_fixable_high_vulnerabilities_and_sbom():
    security = read_workflow("security.yml")
    scan_step = security.split(
        "      - name: Scan every production service image and generate CycloneDX SBOMs",
        1,
    )[1].split("      - name: Retain SBOMs and vulnerability reports", 1)[0]

    images = set(re.findall(r"^\s+(tloomberg-[a-z-]+:ci)$", scan_step, flags=re.MULTILINE))
    expected = {
        "tloomberg-saas-api:ci",
        "tloomberg-identity:ci",
        "tloomberg-commerce:ci",
        "tloomberg-market-api:ci",
        "tloomberg-market-data:ci",
        "tloomberg-ownership:ci",
        "tloomberg-portfolio:ci",
        "tloomberg-screener:ci",
        "tloomberg-crm:ci",
        "tloomberg-notification:ci",
        "tloomberg-workspace:ci",
        "tloomberg-saas-edge:ci",
    }
    assert images == expected
    assert "version: v0.77.0" in security
    assert "--severity CRITICAL" in scan_step
    assert "--severity HIGH --ignore-unfixed" in scan_step
    assert "--exit-code 1" in scan_step
    assert "--format cyclonedx" in scan_step
    assert "retention-days: 30" in security


def test_python_runtime_images_apply_available_debian_security_updates():
    dockerfiles = (
        "Dockerfile.identity",
        "Dockerfile.commerce",
        "Dockerfile.market",
        "Dockerfile.market-data",
        "Dockerfile.ownership",
        "Dockerfile.portfolio",
        "Dockerfile.screener",
        "Dockerfile.crm",
        "Dockerfile.notification",
        "Dockerfile.workspace",
    )
    for filename in dockerfiles:
        dockerfile = (ROOT / filename).read_text(encoding="utf-8")
        assert "apt-get update" in dockerfile
        assert "apt-get upgrade -y --no-install-recommends" in dockerfile


def test_saas_backup_image_uses_checksum_verified_upstream_rclone_not_distro_rclone():
    dockerfile = (ROOT / "Dockerfile.saas").read_text(encoding="utf-8")

    assert "RCLONE_VERSION=1.76.0" in dockerfile
    assert "SHA256SUMS" in dockerfile
    assert "sha256sum --check" in dockerfile
    assert "rclone-v" in dockerfile and "linux-amd64.zip" in dockerfile
    assert "apt-get upgrade -y --no-install-recommends" in dockerfile
    assert "util-linux rclone" not in dockerfile


def test_saas_edge_builds_caddy_with_patched_x_net_and_updates_alpine_packages():
    dockerfile = (ROOT / "Dockerfile.saas-edge").read_text(encoding="utf-8")

    assert "caddy:2.11.9-builder" in dockerfile
    assert "xcaddy build v2.11.9" in dockerfile
    assert "golang.org/x/net@v0.62.0" in dockerfile
    assert "caddy:2.11.9-alpine" in dockerfile
    assert "apk upgrade --no-cache" in dockerfile


def test_release_gate_security_policy_documents_blocking_and_report_only_findings():
    policy = (ROOT / "docs" / "security" / "RELEASE_GATE.md").read_text(encoding="utf-8")

    assert "All Critical vulnerabilities block deployment" in policy
    assert "High vulnerabilities with an available fix block deployment" in policy
    assert "High vulnerabilities without an upstream fix remain visible" in policy
    assert "CycloneDX" in policy
    assert "Gitleaks" in policy
    assert "GitHub Pages" in policy
