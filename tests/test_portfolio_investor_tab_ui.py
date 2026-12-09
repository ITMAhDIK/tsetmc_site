from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def portfolio_component() -> str:
    source = (ROOT / "frontend" / "dashboard.jsx").read_text(encoding="utf-8")
    start = source.index("function PortfolioReconstructionPage")
    end = source.index("\n    // --- 8. Page 5:", start)
    return source[start:end]


def test_portfolio_investor_search_uses_the_requested_copy_and_keeps_default_sort():
    component = portfolio_component()

    assert 'label htmlFor="portfolio-investor-search">جستجوی سرمایه‌گذار</label>' in component
    assert 'placeholder="شناسه شرکت یا سرمایه گذار"' in component
    assert "encodeURIComponent(invQuery)" in component
    assert "&sort_by=linked" in component
    assert "sort_by=${" not in component
    assert "portfolio-investor-sort" not in component
    assert "ترتیب نمایش نتایج" not in component


def test_opened_investor_id_is_copied_into_both_selection_and_search():
    component = portfolio_component()
    app_source = (ROOT / "frontend" / "dashboard.jsx").read_text(encoding="utf-8")

    assert "setSelectedId(initialInvestor);" in component
    assert "setInvQuery(initialInvestor);" in component
    assert "}, [initialInvestor]);" in component
    assert "const openInvestor = (id) => navigateTo('portfolio',{portfolioInvestor:id});" in app_source
    assert "initialInvestor={portfolioInvestor}" in app_source


def test_removed_portfolio_controls_and_dashboard_diagnostics_stay_removed():
    component = portfolio_component()
    removed_markers = (
        "ورود مستقیم شناسهٔ منبع",
        "portfolio-direct-id",
        "اعمال شناسه",
        "شروع از روی یک شرکت",
        "portfolio-lookup-panel",
        "دسته‌بندی تجمیعی داشبورد",
        "dashboard_sector_categories.json",
        "تعداد موقعیت ارزش‌گذاری‌شده:",
        "وزن امتیاز: ۵۰٪ تخصیص فعلی",
        "some_valued_positions_are_not_mapped_to_official_groups",
        "no_eligible_net_change_evidence_in_rotation_window",
        "conflicting_cisin_aliases_excluded",
    )
    for marker in removed_markers:
        assert marker not in component


def test_identity_evidence_is_the_last_portfolio_panel_and_date_filter_remains():
    component = portfolio_component()

    identity = component.index("{portfolio.identity_evidence && (")
    uncertain = component.index("{portfolio.uncertain_candidates.length > 0 && (")
    assert identity > uncertain
    assert component.rstrip().endswith(");\n    }")
    assert 'id="portfolio-as-of-date"' in component
    assert "portfolio-history-panel" in component
    assert "portfolio-sector-affinity" in component
    assert "portfolio-table-panel" in component



def test_investor_history_tab_reuses_live_portfolio_history_and_affinity_apis():
    source = (ROOT / "frontend" / "dashboard.jsx").read_text(encoding="utf-8")
    component = portfolio_component()
    history_start = source.index("function InvestorHistoryPage")
    history_end = source.index(
        "// Investor Network: built from the live read-only SQLite Sidecar API.",
        history_start,
    )
    history_page = source[history_start:history_end]

    assert "<PortfolioReconstructionPage" in history_page
    assert "historyView" in history_page
    assert "Data remains intentionally empty" not in source
    assert "آمادهٔ اتصال به سرور" not in source
    assert "apiFetch(`/api/v1/portfolios/investors?" in component
    assert "apiFetch(`/api/v1/portfolios/${encodeURIComponent(selectedId)}${qs}`)" in component
    assert "/history?${params.toString()}" in component
    assert "portfolio.sector_affinity" in component
    assert "historyView = false" in component
    assert "تاریخچه و گرایش سرمایه‌گذار" in component
    assert "{page === 'investor-history' && <InvestorHistoryPage currency={currency}" in source


def test_investor_follow_button_uses_existing_workspace_entity_routes():
    source = (ROOT / "frontend" / "dashboard.jsx").read_text(encoding="utf-8")
    workspace_api = (ROOT / "user_workspace_service" / "api.py").read_text(encoding="utf-8")
    caddy = (ROOT / "Caddyfile.market").read_text(encoding="utf-8")

    assert "apiFetch('/api/v1/workspace/entities?entity_type=investor')" in source
    assert "apiFetch('/api/v1/workspace/entities',{method:'POST'" in source
    assert "method:'DELETE'" in source
    assert '@app.get("/api/v1/workspace/entities")' in workspace_api
    assert '@app.post("/api/v1/workspace/entities",status_code=201)' in workspace_api
    assert '@app.delete("/api/v1/workspace/entities/{entity_id}")' in workspace_api
    assert "@workspace path /api/v1/workspace /api/v1/workspace/*" in caddy
    assert "reverse_proxy workspace-api:8000" in caddy
