from pathlib import Path
import re
import tomllib

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def read_workflow(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def test_every_main_pages_release_requires_build_quality_and_security_gates():
    pages = read_workflow("pages-investor-preview.yml")

    assert "  push:\n    branches:\n      - main" in pages
    assert "  pull_request:\n    branches:\n      - main" in pages
    assert "paths:" not in pages
    assert "uses: ./.github/workflows/python-tests.yml" in pages
    assert "uses: ./.github/workflows/security.yml" in pages
    assert "needs: [build, quality-gate, security-gate]" in pages

    for gate in ("quality-gate:", "security-gate:"):
        section = pages.split(gate, 1)[1].split("\n  ", 1)[0]
        assert "github.ref == 'refs/heads/main'" in section

    deploy = pages.split("\n  deploy:", 1)[1]
    assert "github.ref == 'refs/heads/main'" in deploy
    assert "needs: [build, quality-gate, security-gate]" in deploy


def test_reusable_quality_and_security_workflows_cover_main_release_events():
    python_tests = read_workflow("python-tests.yml")
    security = read_workflow("security.yml")

    assert "  workflow_call:" in python_tests
    assert "  workflow_call:" in security
    assert "Run complete test suite (including PostgreSQL integration tests)" in python_tests
    assert "test_portfolio_investor_tab_ui.py" not in python_tests  # pytest discovery includes it automatically
    assert "test_release_gate_contract.py" not in python_tests  # pytest discovery includes it automatically

    # Main pushes are tested through the Pages reusable-workflow gate, avoiding
    # a second independent full-suite/security run for the same release commit.
    for workflow in (python_tests, security):
        push = workflow.split("  push:", 1)[1].split("\n  ", 1)[0]
        assert "      - main" not in push


def test_secret_scan_checks_full_git_history_and_verifies_the_scanner_release():
    security = read_workflow("security.yml")

    assert "name: Full-history and all-branches secret scan" in security
    assert "fetch-depth: 0" in security
    assert "gitleaks git --redact" in security
    assert "gitleaks_8.30.1_checksums.txt" in security
    assert "sha256sum --check" in security
    assert "gitleaks-redacted.json" in security
    assert "retention-days: 30" in security


def test_all_service_images_are_scanned_for_high_and_critical_vulnerabilities_and_sbom():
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
    assert "--severity HIGH,CRITICAL" in scan_step
    assert "--exit-code 1" in scan_step
    assert "--format cyclonedx" in scan_step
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
    for allowlist in allowlists:
        assert allowlist["targetRules"] == ["generic-api-key"]
        assert allowlist["condition"] == "AND"
        assert allowlist["regexTarget"] == "line"
        assert len(allowlist["paths"]) == 1
        assert len(allowlist["regexes"]) == 1
        actual_paths.update(allowlist["paths"])
    assert actual_paths == expected_paths
