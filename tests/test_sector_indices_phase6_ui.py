from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "docs" / "index.html"
CSS = ROOT / "docs" / "ui-refresh.css"

def test_sector_indices_tab_is_registered_in_existing_router():
    source=HTML.read_text(encoding="utf-8")
    assert "{ id: 'sector-indices', label: 'شاخص‌ها' }" in source
    assert "{page === 'sector-indices' && <SectorIndicesPage />}" in source
    assert "function SectorIndicesPage()" in source

def test_page_reads_phase5_api_without_demo_fallbacks():
    source=HTML.read_text(encoding="utf-8")
    for value in ("index_type=sector_cap_price","index_type=sector_equal_price","/history?","/constituents?"):
        assert value in source
    assert "هیچ داده نمونه یا ساختگی جایگزین API نمی‌شود" in source
    assert "sampleSectorIndices" not in source and "sectorIndexMockData" not in source

def test_four_sections_and_six_heatmap_periods_are_present():
    source=HTML.read_text(encoding="utf-8")
    for value in ("نمای کلی گروه‌ها","نقشه حرارتی گروه‌ها","رتبه‌بندی و چرخش گروه‌ها (RRG)","جزئیات"):
        assert value in source
    for value in ("daily","weekly","monthly","quarterly","six_month","yearly"):
        assert "value:'"+value+"'" in source
    assert "sector_cap_price" in source and "sector_equal_price" in source

def test_rrg_quadrants_and_analysis_disclaimer_are_explicit():
    source=HTML.read_text(encoding="utf-8")
    assert all(x in source for x in ("leading","weakening","lagging","improving"))
    assert "سیگنال قطعی خریدوفروش نیست" in source
    assert "سبد هم‌وزن گروه‌های دارای تاریخ مشترک" in source
    assert ".rrg-axis-x" in CSS.read_text(encoding="utf-8")


def test_isolated_instrument_samples_are_excluded_from_public_sector_views():
    source = HTML.read_text(encoding="utf-8")
    assert "includes('__sample_')" in source
    assert "این سری‌ها شاخص تجمیعی گروه نیستند" in source
