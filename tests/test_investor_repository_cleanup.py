from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_investor_workbook_samples_are_not_committed():
    workbook_dir = ROOT / "docs" / "data" / "workbooks"
    assert not list(workbook_dir.rglob("*.xlsx")) if workbook_dir.exists() else True
    assert not (ROOT / "docs" / "investor-network.js").exists()
    assert not (ROOT / "docs" / "investor-network.css").exists()


def test_dashboard_uses_database_backed_investor_network_not_workbook_demo():
    page_html = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    dashboard_source = (ROOT / "frontend" / "dashboard.jsx").read_text(encoding="utf-8")
    page = page_html + "\\n" + dashboard_source
    for marker in (
        "tsetmc-affinity-test-data",
        "SELECTED_47",
        "buildSelected47",
        "docs/labs/investor-network-47",
        "investor-network-47-lab",
    ):
        assert marker not in page
    assert "investor-history" in page
    assert "PortfolioReconstructionPage" in page
    assert "/api/v1/investor-network" in page
    assert "source !== 'sqlite_sidecar'" in page
    assert "window.vis.Network" in page


def test_portfolio_runtime_consumes_upstream_stores_read_only():
    runtime = (ROOT / "portfolio_service" / "runtime.py").read_text(encoding="utf-8")
    assert "mode=ro" in runtime
    assert "PRAGMA query_only = ON" in runtime

    compose = (ROOT / "docker-compose.market.production.yml").read_text(encoding="utf-8")
    start = compose.index("  portfolio-api:")
    end = compose.index("\n  screener-api:", start)
    service = compose[start:end]
    assert ":/data/source/market.sqlite:ro" in service
    assert "market_sidecar:/var/lib/tloomberg" in service

    dockerfile = (ROOT / "Dockerfile.portfolio").read_text(encoding="utf-8")
    assert "COPY portfolio_service /app/portfolio_service" in dockerfile
    assert "COPY server.py sector_affinity.py /app/" in dockerfile
    assert "openpyxl" not in dockerfile


def test_pages_workflow_has_no_static_workbook_build_and_can_enable_pages():
    workflow = (ROOT / ".github" / "workflows" / "pages-investor-preview.yml").read_text(encoding="utf-8")
    for marker in (
        "tools/build_static_investor_demo.py",
        "tools/inspect_pages_workbooks.py",
        "tools/audit_manjiil_identity.py",
        "docs/investor-preview.html",
        "tsetmc-affinity-test-data",
    ):
        assert marker not in workflow
    assert "if: vars.PAGES_DEPLOY_ENABLED == 'true'" not in workflow
    deploy_start = workflow.index("\n  deploy:")
    deploy_section = workflow[deploy_start:]
    assert "needs: [build, quality-gate, security-gate]" in deploy_section
    assert "uses: actions/configure-pages@45bfe0192ca1faeb007ade9deae92b16b8254a0d" in deploy_section
    assert "uses: actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346" in deploy_section
