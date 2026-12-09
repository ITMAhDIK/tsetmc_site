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
